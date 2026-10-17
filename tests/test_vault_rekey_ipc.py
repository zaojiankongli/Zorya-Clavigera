"""`vault.rekey` over IPC: the entrance for the rotation that already existed.

`Vault.rekey_password` was implemented and tested in 11.6 (2026-09-27) but had
**no production caller** -- `vault-lock-20260927.md` §已知边界 recorded it as a
later increment ("换密钥/rekey ... 属后续增量"). These tests cover the entrance:
the service method and the IPC command, not the re-wrap itself (that is
`tests/test_rekey_and_restore.py`).
"""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest
from starlette.testclient import TestClient

from sora.application.vault_service import VaultService, VaultServiceError
from sora.config import resolve_paths
from sora.continuity import Vault, VaultUnlockError
from sora.ipc.server import CoreContext, create_ipc_app

PASSPHRASE_V1 = "-".join(["first", "passphrase"])
PASSPHRASE_V2 = "-".join(["second", "passphrase"])
TOKEN = "test-token"


@pytest.fixture
def app_paths(tmp_path: Path):
    return resolve_paths(data_dir=tmp_path / "data").ensure()


@pytest.fixture(autouse=True)
def _drop_db_key_resolver():
    """Unregister the process-global DB-key resolver after each test here.

    ``VaultService.__init__`` installs a resolver into ``sora.store.db`` -- a
    module-global, not per-instance state. Constructing one of these services
    therefore changes how *every later* ``create_engine`` behaves in the same
    process, and this file constructs several.

    Left installed, it broke an unrelated test in a full-suite run:
    ``test_wire_care_backup.py::test_migration_prepare_verify_retire_ws`` failed
    with ``TypeError: backup() argument 1 must be
    sqlcipher3.dbapi2.Connection, not sqlite3.Connection`` -- the leaked
    resolver made a plaintext engine look encryption-eligible. It passed
    standalone and failed only when this file ran first, which is exactly the
    shape of a leak rather than a real defect.

    ``set_db_key_resolver(None)`` is the documented way to unregister (see its
    docstring: "Passing None unregisters — used by tests").
    """
    from sora.store.db import set_db_key_resolver

    yield
    set_db_key_resolver(None)


def _ctx(vault: Vault) -> CoreContext:
    async def health() -> bool:
        return True

    return CoreContext(
        token=TOKEN,
        data_dir=str(vault.path.parent),
        health_fn=health,
        vault_service=VaultService(vault),
    )


def _call(client: TestClient, type_: str, payload: dict | None = None) -> dict:
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {
                "v": 1,
                "id": str(uuid4()),
                "revision": 0,
                "type": "auth",
                "payload": {"token": TOKEN},
            }
        )
        assert ws.receive_json()["type"] == "hello.ack"
        ws.send_json(
            {"v": 1, "id": str(uuid4()), "revision": 0, "type": type_, "payload": payload or {}}
        )
        return ws.receive_json()


def _privacy_vault(app_paths) -> Vault:
    vault = Vault(app_paths.vault_path)
    vault.create_privacy(PASSPHRASE_V1)  # leaves it unlocked
    return vault


# --- service level -----------------------------------------------------------


@pytest.mark.asyncio
async def test_rekey_moves_the_wrap_version_forward(app_paths: Path) -> None:
    vault = _privacy_vault(app_paths)
    vmk_before = vault.vmk

    result = await VaultService(vault).rekey(new_password=PASSPHRASE_V2)

    # The version is reported, not left for the caller to guess: this is what
    # distinguishes "re-wrapped" from "returned ok without doing anything".
    assert result.key_version == 2
    assert result.status.state == "unlocked"
    assert result.status.mode == "privacy"
    assert result.to_payload()["key_version"] == 2
    # Re-wrapping, never re-encrypting: the VMK is untouched.
    assert vault.vmk == vmk_before


@pytest.mark.asyncio
async def test_rekey_makes_the_old_password_stop_working(app_paths: Path) -> None:
    vault = _privacy_vault(app_paths)
    await VaultService(vault).rekey(new_password=PASSPHRASE_V2)

    fresh = Vault(app_paths.vault_path)
    with pytest.raises(VaultUnlockError):
        fresh.unlock(PASSPHRASE_V1)
    fresh.unlock(PASSPHRASE_V2)  # the new one opens


@pytest.mark.asyncio
async def test_rekey_refuses_a_missing_vault(app_paths: Path) -> None:
    """No vault means no VMK to re-wrap; say so instead of failing deep inside."""
    vault = Vault(app_paths.vault_path)
    with pytest.raises(VaultServiceError, match="vault not found"):
        await VaultService(vault).rekey(new_password=PASSPHRASE_V2)


@pytest.mark.asyncio
async def test_rekey_refuses_an_empty_password(app_paths: Path) -> None:
    """The vault owns password policy; the service must not contradict it.

    Asserts the observable contract (a refusal that rotates nothing), not which
    layer raises. An earlier version of this service also checked for an empty
    password, but deleting that check changed no behaviour and no test could
    detect it, because ``Vault.rekey_password`` already refuses and both paths
    surface identically — so the duplicate was removed rather than defended.
    """
    vault = _privacy_vault(app_paths)
    svc = VaultService(vault)

    with pytest.raises(VaultServiceError, match="new password required"):
        await svc.rekey(new_password="")

    # Fail-closed: the refusal must not have rotated anything.
    fresh = Vault(app_paths.vault_path)
    fresh.unlock(PASSPHRASE_V1)
    assert fresh.vmk == vault.vmk


@pytest.mark.asyncio
async def test_rekey_on_a_sealed_vault_refuses_without_the_old_password(
    app_paths: Path,
) -> None:
    """A sealed vault cannot re-wrap -- the VMK is not in memory."""
    vault = _privacy_vault(app_paths)
    vault.lock()

    with pytest.raises(VaultServiceError):
        await VaultService(vault).rekey(new_password=PASSPHRASE_V2)


@pytest.mark.asyncio
async def test_rekey_can_unseal_with_the_current_password(app_paths: Path) -> None:
    """The confirm-before-rotate path: knowing the old password is the unlock."""
    vault = _privacy_vault(app_paths)
    vault.lock()

    result = await VaultService(vault).rekey(
        new_password=PASSPHRASE_V2, current_password=PASSPHRASE_V1
    )

    assert result.key_version == 2
    assert result.status.state == "unlocked"


@pytest.mark.asyncio
async def test_a_wrong_current_password_is_reported_as_an_unlock_failure(
    app_paths: Path,
) -> None:
    """Mislabelling this as a rekey failure would send the caller to the wrong fix."""
    vault = _privacy_vault(app_paths)
    vault.lock()

    with pytest.raises(VaultServiceError) as excinfo:
        await VaultService(vault).rekey(
            new_password=PASSPHRASE_V2, current_password="not-the-password"
        )
    assert "rekey" not in str(excinfo.value).lower()

    # And the vault still opens with the original password: nothing rotated.
    fresh = Vault(app_paths.vault_path)
    fresh.unlock(PASSPHRASE_V1)


# --- IPC level ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_vault_rekey_over_ipc_rotates_and_reports_the_version(
    app_paths: Path,
) -> None:
    vault = _privacy_vault(app_paths)
    client = TestClient(create_ipc_app(_ctx(vault)))

    with client:
        reply = _call(client, "vault.rekey", {"new_password": PASSPHRASE_V2})

    assert reply["type"] == "vault.state", reply
    assert reply["payload"]["key_version"] == 2
    assert reply["payload"]["state"] == "unlocked"

    fresh = Vault(app_paths.vault_path)
    with pytest.raises(VaultUnlockError):
        fresh.unlock(PASSPHRASE_V1)


@pytest.mark.asyncio
async def test_vault_rekey_over_ipc_rejects_a_missing_new_password(
    app_paths: Path,
) -> None:
    vault = _privacy_vault(app_paths)
    client = TestClient(create_ipc_app(_ctx(vault)))

    with client:
        reply = _call(client, "vault.rekey", {})

    assert reply["type"] == "error", reply
    assert reply["payload"]["code"] == "invalid_request"
    # Nothing rotated: the old password still works.
    fresh = Vault(app_paths.vault_path)
    fresh.unlock(PASSPHRASE_V1)


@pytest.mark.asyncio
async def test_the_ipc_guard_is_distinguishable_from_the_vault_guard(
    app_paths: Path,
) -> None:
    """The handler's empty-password check IS load-bearing, unlike the service's.

    ``invalid_request`` (a caller bug: the field is missing) is a different
    answer from ``vault_error`` (the vault refused), and a caller can act on the
    difference. This is why the check belongs at the wire boundary and not in
    the service, where it would be a duplicate of the vault's own rule.
    """
    vault = _privacy_vault(app_paths)
    client = TestClient(create_ipc_app(_ctx(vault)))

    with client:
        missing = _call(client, "vault.rekey", {})
        empty = _call(client, "vault.rekey", {"new_password": ""})

    assert missing["payload"]["code"] == "invalid_request"
    # An explicitly empty string is still falsy, so the same branch catches it.
    assert empty["payload"]["code"] == "invalid_request"


@pytest.mark.asyncio
async def test_vault_rekey_over_ipc_reports_a_missing_vault_as_vault_error(
    app_paths: Path,
) -> None:
    """A domain failure, not `internal_error`: the caller can act on the code."""
    client = TestClient(create_ipc_app(_ctx(Vault(app_paths.vault_path))))

    with client:
        reply = _call(client, "vault.rekey", {"new_password": PASSPHRASE_V2})

    assert reply["type"] == "error", reply
    assert reply["payload"]["code"] == "vault_error"


@pytest.mark.asyncio
async def test_rekey_does_not_leak_the_password_into_the_reply(app_paths: Path) -> None:
    """ADR-06: credentials never come back out through IPC."""
    vault = _privacy_vault(app_paths)
    client = TestClient(create_ipc_app(_ctx(vault)))

    with client:
        reply = _call(client, "vault.rekey", {"new_password": PASSPHRASE_V2})

    body = repr(reply)
    assert PASSPHRASE_V2 not in body
    assert PASSPHRASE_V1 not in body
