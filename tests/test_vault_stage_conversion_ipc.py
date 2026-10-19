"""`vault.stage_conversion` over IPC: the entrance the conversion was missing.

Rounds 57-59 built the capability (stage -> apply at boot) and verified it on real
boots and real turns, but a user still could not trigger it. This adds the command
and covers the entrance.

There is deliberately no "convert now": measured 2026-10-18, an engine that merely
EXISTS (no connection checked out, the ordinary state of a running Core) lets the
file swap succeed and then can never open the database again, because create_engine
decides plaintext-vs-encrypted when it is built. So the command only stages.

Built on the REAL CoreContext, mirroring tests/test_vault_rekey_ipc.py -- an earlier
version of this file used a hand-rolled stub and failed on auth because the stub had
no `token`, which is exactly the sort of fake that hides a wiring bug.
"""

from __future__ import annotations

import json
import pathlib
import uuid

import pytest
from starlette.testclient import TestClient

from sora.ipc.server import CoreContext, create_ipc_app
from sora.scratch import pin_scratch_root
from sora.store.backup import PENDING_CONVERSION_FILE, stage_conversion

TOKEN = "stage-conversion-test-token"


@pytest.fixture
def app_paths(tmp_path: pathlib.Path):
    """A real plaintext database, because staging refuses when there is none.

    An earlier version of this fixture created only the directories, so
    stage_conversion bailed out with "no database to convert" and the test then saw
    the WRONG refusal -- it was asserting the confirmation path while exercising the
    missing-database path. Build the database so the precondition matches the claim.
    """
    pin_scratch_root()
    from sora.config import resolve_paths
    from sora.store import apply_migrations, create_engine, dispose_engine

    paths = resolve_paths(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    paths.root.mkdir(parents=True, exist_ok=True)
    paths.backups.mkdir(parents=True, exist_ok=True)

    import asyncio

    async def _build() -> None:
        engine = await create_engine(paths.db_path)
        await apply_migrations(engine)
        await dispose_engine(engine)

    asyncio.run(_build())
    assert paths.db_path.exists(), "precondition: a database exists to convert"
    return paths


def _ctx(paths) -> CoreContext:
    async def health() -> bool:
        return True

    # A real vault over a real path: VAULT_STATUS refuses with "unavailable" when
    # the context has no vault_service, which is how an earlier version of the
    # staged-state test failed -- it was reading an error payload, not a status.
    from sora.application.vault_service import VaultService
    from sora.continuity.vault import Vault

    service = VaultService(Vault(paths.vault_path))
    # The SAME call the boot path makes (`preflight_store` -> `startup_unlock`).
    # Without it every context here would report a convenience vault as "sealed",
    # which is not a state production ever serves: the whole point of convenience
    # mode is that startup unlocks it via DPAPI. An earlier version of this helper
    # skipped it, and the difference mattered once `conversion_supported` started
    # asking the LIVE state instead of the mode name (a convenience vault that did
    # not unlock is one DPAPI may not be able to open next time).
    import asyncio

    asyncio.run(service.startup_unlock())

    return CoreContext(
        token=TOKEN,
        data_dir=str(paths.root),
        health_fn=health,
        paths=paths,
        vault_service=service,
        backup_fns={
            "stage_conversion": lambda confirm: stage_conversion(
                paths, confirm_plaintext_expiry=confirm
            ),
        },
    )


def _client(paths) -> TestClient:
    return TestClient(create_ipc_app(_ctx(paths)))


def _call(client: TestClient, type_: str, payload: dict | None = None) -> dict:
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {
                "v": 1,
                "id": str(uuid.uuid4()),
                "revision": 0,
                "type": "auth",
                "payload": {"token": TOKEN},
            }
        )
        assert ws.receive_json()["type"] == "hello.ack"
        mid = str(uuid.uuid4())
        ws.send_json(
            {"v": 1, "id": mid, "revision": 0, "type": type_, "payload": payload or {}}
        )
        while True:
            frame = ws.receive_json()
            if frame.get("reply_to") == mid:
                return json.loads(json.dumps(frame))


def test_the_command_is_registered() -> None:
    """A CommandType with no handler is a command the shell can send and nothing answers."""
    from sora.ipc.handlers.continuity import HANDLERS
    from sora.protocol import CommandType

    assert CommandType.VAULT_STAGE_CONVERSION in HANDLERS
    assert HANDLERS[CommandType.VAULT_STAGE_CONVERSION].__name__ == "vault_stage_conversion"


def test_unconfirmed_staging_is_refused_with_a_distinct_code(app_paths) -> None:
    """The shell must be able to tell "needs a decision" from "it failed".

    A plain generic error would make the UI show a failure, and the user would never
    learn that a convenience-mode vault's key comes from the OS account -- i.e. that
    the converted file opens without a password they know.
    """
    client = _client(app_paths)

    reply = _call(client, "vault.stage_conversion", {})

    assert reply.get("type") == "error", reply
    payload = reply.get("payload") or {}
    assert payload.get("code") == "confirmation_required", (
        f"a distinct code is what lets the UI ask a question: {payload}"
    )
    assert "convenience" in str(payload.get("message", "")).lower()
    assert not (app_paths.backups / PENDING_CONVERSION_FILE).exists(), (
        "a refusal must not leave a marker that fires on every later start"
    )


def test_a_confirmed_stage_writes_the_marker_and_says_restart_required(app_paths) -> None:
    """It must never read as "done now": the conversion happens at the next start."""
    client = _client(app_paths)

    reply = _call(client, "vault.stage_conversion", {"confirm_plaintext_expiry": True})

    assert reply.get("type") == "vault.conversion", reply
    payload = reply.get("payload") or {}
    assert payload.get("staged") is True
    assert payload.get("restart_required") is True, (
        "the caller must be told this lands on the next start, not now"
    )
    assert (app_paths.backups / PENDING_CONVERSION_FILE).exists()


def test_the_status_reports_whether_a_conversion_is_staged(app_paths) -> None:
    """The panel must learn "already staged" from Core, not from its own memory.

    The shell kept its click in a component ref, which a refresh loses -- so the
    panel re-offered a conversion that was already queued, and the state line
    vanished on the very refresh a user is most likely to do. Reading the marker
    (the file the boot path consumes) makes the UI and the boot path agree.
    """
    client = _client(app_paths)

    before = _call(client, "vault.status", {})
    assert (before.get("payload") or {}).get("conversion_pending") is False

    _call(client, "vault.stage_conversion", {"confirm_plaintext_expiry": True})

    after = _call(client, "vault.status", {})
    payload = after.get("payload") or {}
    assert payload.get("conversion_pending") is True, (
        "a staged conversion must be visible through vault.status; a UI that "
        "cannot see it re-offers the action after every refresh"
    )
    assert (app_paths.backups / PENDING_CONVERSION_FILE).exists()


def test_the_status_says_whether_a_conversion_could_actually_run(
    app_paths, monkeypatch
) -> None:
    """Offering the button when the request provably cannot land is a false promise.

    The "unsupported" direction here is the install with NO VAULT at all: there is no
    key source in the process, so a staged conversion would defer on every start.

    (Before S3 this test also covered the privacy case; S3 measured that a privacy
    vault NOW converts -- the sealed boot waits for the password and finishes in the
    same start -- so that direction moved to
    `test_a_privacy_vault_now_counts_as_supported_BUT_says_it_will_ask`. Keeping the
    old expectation here would have made this test assert a limitation the product no
    longer has, which is how a suite starts defending a bug.)

    Both directions are asserted: a report that was hardcoded either way would pass
    a one-sided test while telling users something untrue.
    """
    monkeypatch.delenv("SORA_DB_KEY", raising=False)
    client = _client(app_paths)
    unsupported = (_call(client, "vault.status", {}).get("payload") or {})
    assert unsupported.get("conversion_supported") is False, (
        "without an explicit SORA_DB_KEY a staged conversion cannot run at startup; "
        f"the status must say so: {unsupported.get('conversion_supported')}"
    )

    monkeypatch.setenv("SORA_DB_KEY", "explicit-key-for-test")
    supported = (_call(client, "vault.status", {}).get("payload") or {})
    assert supported.get("conversion_supported") is True, (
        "with SORA_DB_KEY set the conversion can land, so the entrance is valid: "
        f"{supported.get('conversion_supported')}"
    )


def test_a_convenience_vault_now_counts_as_supported(app_paths, monkeypatch) -> None:
    """The ordering fix made convenience vaults able to convert -- say so.

    Measured 2026-10-18 (handoff §6.178): with the vault built before the engine, a
    staged conversion lands with NO environment variable at all, which the seven-case
    boot matrix confirms. The report was left as `bool(SORA_DB_KEY)` at first, which
    would have hidden the entrance from exactly the installs the fix had just made
    work -- the feature working while the UI claimed it could not.

    Asserts the positive direction on a REAL convenience vault, so this cannot pass
    by the report being hardcoded true.
    """
    from sora.continuity.vault import Vault

    monkeypatch.delenv("SORA_DB_KEY", raising=False)
    # Create the vault BEFORE the context is built: the context constructs its
    # VaultService over the real vault path, so asking a client that was built while
    # the file did not exist would test the wrong thing.
    Vault(app_paths.vault_path).create_convenience()

    client = _client(app_paths)
    after = (_call(client, "vault.status", {}).get("payload") or {})
    mode = after.get("mode")
    assert mode == "convenience", f"precondition: expected a convenience vault, got {mode}"
    assert after.get("conversion_supported") is True, (
        "a convenience vault unlocks without a password at startup, so its staged "
        f"conversion lands -- the entrance must be offered: {after}"
    )


def test_a_privacy_vault_now_counts_as_supported_BUT_says_it_will_ask(
    app_paths, monkeypatch
) -> None:
    """S3: the other half of the flip, and the half that must not over-promise.

    It was FALSE until 2026-10-19, and it was TRUE-when-written: with no sealed boot,
    a privacy vault was sealed at startup, nothing could supply a page key, and the
    staged conversion re-deferred on every start (boot matrix "privacy / conversion
    staged -> db=PLAINTEXT marker_left=True").

    S2b changed the fact, so the report has to change with it. Leaving it FALSE after
    S2b would be the reverse of §6.180: the feature works while the UI says it cannot,
    and the entrance stays hidden from exactly the installs that now work.

    But "supported" is not the whole truth either -- unlike the convenience case, the
    key arrives only after the user types. So the payload carries BOTH answers, and
    this test asserts both: a report that collapsed them would either hide the button
    or offer it without warning that the next start stops at a password prompt.
    """
    from sora.continuity.vault import Vault

    monkeypatch.delenv("SORA_DB_KEY", raising=False)
    Vault(app_paths.vault_path).create_privacy(password="correct horse battery staple")

    client = _client(app_paths)
    after = (_call(client, "vault.status", {}).get("payload") or {})
    assert after.get("mode") == "privacy", f"precondition: {after.get('mode')}"
    assert after.get("conversion_supported") is True, (
        "with sealed boot the staged conversion lands in the same start the user "
        f"unlocks in, so the entrance is valid: {after}"
    )
    assert after.get("conversion_needs_unlock") is True, (
        "and it will ask for the password at the next start -- the panel must say "
        f"so, or the offer hides a prompt: {after}"
    )


def test_a_convenience_vault_that_did_NOT_unlock_is_reported_unsupported(
    app_paths, monkeypatch
) -> None:
    """§6.180's recorded optimism, closed by asking a fact instead of a mode name.

    `mode == "convenience"` asserts "DPAPI will open this next time", which is false
    after a Windows user change or a machine move -- `Vault.unlock` then raises
    "DPAPI unwrap failed (wrong user or corrupted blob)". Reporting `supported: True`
    there promises a conversion whose next start REFUSES to boot.

    This context has a convenience vault on disk and never unlocked it (no
    `startup_unlock`, which is what a fresh context in this file looks like), so the
    live state is "sealed": the honest answer is "cannot land".
    """
    from sora.application.vault_service import VaultService
    from sora.continuity.vault import Vault

    monkeypatch.delenv("SORA_DB_KEY", raising=False)
    Vault(app_paths.vault_path).create_convenience()

    # Deliberately NOT via _client(): that helper runs `startup_unlock()` like the
    # boot path does, and this test is about what the report says when the unlock
    # did NOT happen. Building the service and never unlocking it is the shape of a
    # convenience vault whose DPAPI blob this account cannot open.
    async def health() -> bool:
        return True

    ctx = CoreContext(
        token=TOKEN,
        data_dir=str(app_paths.root),
        health_fn=health,
        paths=app_paths,
        vault_service=VaultService(Vault(app_paths.vault_path)),
    )
    client = TestClient(create_ipc_app(ctx))
    after = (_call(client, "vault.status", {}).get("payload") or {})
    assert after.get("mode") == "convenience", f"precondition: {after.get('mode')}"
    assert after.get("state") != "unlocked", (
        f"precondition: this context never unlocked the vault, got {after.get('state')}"
    )
    assert after.get("conversion_supported") is False, (
        "a convenience vault that is NOT unlocked now may be one DPAPI cannot open "
        f"(another Windows user / another machine); do not promise the conversion: {after}"
    )
    assert after.get("conversion_needs_unlock") is False, (
        "and it must not claim an unlock would help -- convenience mode takes no "
        f"password at all: {after}"
    )
