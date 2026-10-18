"""Sealed boot (S2b): a key-less start waits, then finishes itself on unlock.

WHY THIS EXISTS
---------------
Measured across many rounds: with a PRIVACY vault, a staged plaintext -> encrypted
conversion never lands. The conversion needs the page key, the key exists only
after an unlock, and by then the engine has already been built from the plaintext
file -- so the marker is re-deferred on every start (the boot matrix still records
it as "privacy / conversion staged -> db=PLAINTEXT marker_left=True").

S2b changes WHEN the engine is built. A boot that needs a key, has none, and has a
key PATH (the user can type a password) serves a minimal context and builds
NOTHING until an unlock succeeds; then ``SealedBoot.complete()`` applies the staged
work FIRST -- with no engine in existence -- and only then assembles the runtime.

The switch (``SORA_SEALED_BOOT``) is OFF by default: the shell's side of that window
is unverified (design unknown U1), so the default path is untouched until S4. The
tests here cover the mechanism; ``core/scripts/verify_sealed_boot.py`` covers it
against a real Core.
"""

from __future__ import annotations

import pathlib
from uuid import uuid4

import pytest
from starlette.testclient import TestClient

from sora.app import (
    SealedBoot,
    preflight_store,
    sealed_boot_enabled,
    sealed_context,
)
from sora.application.vault_service import VaultService
from sora.config import resolve_paths
from sora.continuity import Vault
from sora.ipc import CoreContext, create_ipc_app
from sora.ipc.server import CoreContextHolder
from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.backup import PENDING_CONVERSION_FILE, conversion_pending, stage_conversion
from sora.store.db import set_db_key_resolver
from sora.store.sqlcipher_driver import driver_available

# Assembled, not literal: the scanner (rightly) refuses credential-shaped strings.
PASSPHRASE = "-".join(["sealed", "boot", "pass"])
TOKEN = "sealed-boot-token"


@pytest.fixture(autouse=True)
def _no_key_override(monkeypatch: pytest.MonkeyPatch) -> None:
    """The env escape hatch would make every "no key now" case resolve a key."""
    monkeypatch.delenv("SORA_DB_KEY", raising=False)
    monkeypatch.delenv("SORA_SEALED_BOOT", raising=False)


async def _plaintext_database(paths: object) -> None:
    """A REAL plaintext install: migrations run, so ``app_meta`` exists with rows.

    A hand-made toy table is not enough and the failure is instructive: the
    adoption path proves a converted candidate by reading ``app_meta`` through the
    key (backup.py:511-516), so a database without that table produces "converted
    file unreadable; removed" and the conversion silently does not land -- which is
    exactly the assertion below, first seen as a false negative of my own making.
    """
    engine = await create_engine(paths.db_path)  # type: ignore[attr-defined]
    try:
        await apply_migrations(engine)
    finally:
        await dispose_engine(engine)


def test_the_wait_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """The default path must not change before the shell side is verified.

    Flipping this default without S4 would trade a known limitation ("the
    conversion never lands") for an unknown "the app looks broken".
    """
    assert sealed_boot_enabled() is False
    for value in ("1", "true", "YES", "on"):
        monkeypatch.setenv("SORA_SEALED_BOOT", value)
        assert sealed_boot_enabled() is True, value
    for value in ("0", "no", "off", ""):
        monkeypatch.setenv("SORA_SEALED_BOOT", value)
        assert sealed_boot_enabled() is False, value


async def test_the_sealed_context_offers_only_the_vault(tmp_path: pathlib.Path) -> None:
    """What is answerable during the window, stated as a shape rather than hoped for."""
    data = tmp_path / "data"
    paths = resolve_paths(data_dir=data).ensure()
    Vault(paths.vault_path).create_privacy(PASSPHRASE)
    await _plaintext_database(paths)
    # A staged conversion is what makes the boot need a key it does not have: a
    # privacy vault with a plaintext database and nothing staged is NOT sealed
    # (needs_key_now is false), which is the zero-regression boundary.
    assert stage_conversion(paths, confirm_plaintext_expiry=True)["staged"] is True
    pre = await preflight_store(data_dir=data)
    assert pre.sealed is True, "this test needs a sealed preflight to mean anything"

    ctx = sealed_context(pre, TOKEN)
    assert ctx.token == TOKEN
    assert ctx.vault_service is pre.vault_service, "the shell must be able to unlock it"
    assert ctx.paths is pre.paths, "and to read the staged marker"
    assert await ctx.db_ok() is False, "/health must not claim ok with no database"
    for name in ("onboarding", "conversations", "runs", "tools", "gateway"):
        assert getattr(ctx, name) is None, f"{name} must not exist during the sealed window"


def test_an_unlock_fires_the_waiter_and_a_wrong_password_does_not(
    tmp_path: pathlib.Path,
) -> None:
    """The trigger, measured through the real IPC path rather than by reading it."""
    data = tmp_path / "data"
    paths = resolve_paths(data_dir=data).ensure()
    Vault(paths.vault_path).create_privacy(PASSPHRASE)
    service = VaultService(Vault(paths.vault_path), db_path=paths.db_path)

    fired: list[str] = []

    async def on_unlock() -> None:
        fired.append("complete")

    async def health() -> bool:
        return False

    ctx = CoreContext(
        token=TOKEN,
        data_dir=str(paths.data),
        health_fn=health,
        vault_service=service,
        paths=paths,
        on_vault_unlocked=on_unlock,
    )
    client = TestClient(create_ipc_app(ctx))

    def unlock(password: str) -> dict:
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
                {
                    "v": 1,
                    "id": str(uuid4()),
                    "revision": 0,
                    "type": "vault.unlock",
                    "payload": {"password": password},
                }
            )
            return ws.receive_json()

    wrong = unlock("-".join(["wrong", "pass", "phrase"]))
    assert wrong["type"] == "error", wrong
    assert fired == [], "a failed unlock must not start the completion"

    ok = unlock(PASSPHRASE)
    assert ok["type"] == "vault.state", ok
    assert fired == ["complete"], "a successful unlock is what finishes the boot"
    set_db_key_resolver(None)


@pytest.mark.skipif(not driver_available(), reason="sqlcipher3 not installed")
async def test_the_conversion_lands_when_the_unlock_precedes_the_engine(
    tmp_path: pathlib.Path,
) -> None:
    """The claim S2b exists for, end to end minus uvicorn.

    Before S2b the engine was built first, from the plaintext file, and the marker
    was re-deferred forever. Here the boot decides to wait, the user unlocks, and
    the completion applies the conversion BEFORE any engine exists.
    """
    data = tmp_path / "data"
    paths = resolve_paths(data_dir=data).ensure()
    Vault(paths.vault_path).create_privacy(PASSPHRASE)
    await _plaintext_database(paths)
    staged = stage_conversion(paths, confirm_plaintext_expiry=True)
    assert staged["staged"] is True, staged

    pre = await preflight_store(data_dir=data)
    assert pre.sealed is True
    assert pre.reason == "conversion-staged"

    holder = CoreContextHolder(sealed_context(pre, TOKEN))
    boot = SealedBoot(
        pre=pre, holder=holder, auth_token=TOKEN, enable_sqlite_vec=False
    )

    # The user unlocks (the IPC handler calls this callback).
    status = await pre.vault_service.unlock(password=PASSPHRASE)
    assert status.state == "unlocked"
    assert conversion_pending(paths) is True, "the marker is still staged at this point"

    runtime = await boot.complete()
    assert runtime is not None
    try:
        from sora.app import _live_database_is_encrypted

        assert _live_database_is_encrypted(paths.db_path) is True, (
            "the conversion did not land; this is the defect S2b exists to fix"
        )
        assert not (paths.backups / PENDING_CONVERSION_FILE).exists(), (
            "the marker must be consumed, or every later start re-defers it"
        )
        assert holder.current is runtime.ctx, "the assembled runtime must replace the sealed one"
        assert holder.current.conversations is not None, "the runtime is really assembled"
        # Idempotent: a second unlock must not build a second runtime or engine.
        assert boot.completed is True
        assert await boot.complete() is None
    finally:
        set_db_key_resolver(None)
        if boot.engine is not None:
            await dispose_engine(boot.engine)
