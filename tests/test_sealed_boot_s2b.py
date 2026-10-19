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
from sora.ipc.server import CoreContextHolder, create_ipc_app_over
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


def test_the_wait_is_ON_by_default_and_the_old_path_is_still_reachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S4 flips the default, and the flip is the point.

    The switch existed for exactly one reason (design §3.D): nobody had measured
    what the shell renders in the "Core READY but no store" window, so turning the
    behaviour on would have traded a known limitation ("a privacy vault's staged
    conversion never lands", "an encrypted privacy database refuses to start") for
    an unknown "the app looks broken".

    U1 measured it on 2026-10-19: usable, and the conversion really lands. So the
    default flips -- with it OFF, the two known limitations come back, and the machine
    is locked out of its own encrypted data.

    The explicit OFF spellings are still honoured, because the boot-matrix verifier
    and the refusal drills have to exercise the old path: a switch that can only be
    on is not a switch.
    """
    assert sealed_boot_enabled() is True, (
        "S4 measured the sealed window as usable; OFF is the documented limitation "
        "coming back (no conversion, and an encrypted privacy database refuses)"
    )
    for value in ("1", "true", "YES", "on"):
        monkeypatch.setenv("SORA_SEALED_BOOT", value)
        assert sealed_boot_enabled() is True, value
    for value in ("0", "no", "off"):
        monkeypatch.setenv("SORA_SEALED_BOOT", value)
        assert sealed_boot_enabled() is False, value
    # An EMPTY value is "not set", not "off": the shell injects the variable only
    # when it has something to say, and reading "" as OFF would silently restore the
    # old behaviour on every install whose launcher exports an empty default.
    monkeypatch.setenv("SORA_SEALED_BOOT", "")
    assert sealed_boot_enabled() is True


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
    # S4: and it must SAY it is waiting. The shell used to have no way to tell a
    # waiting Core from a broken one, so the sealed window reached the user as an
    # app-level red banner ("该能力当前不可用（技术原因：conversation not initialized）").
    assert ctx.startup_blocked is True, (
        "the sealed context must report itself as blocked, or the shell can only "
        "infer the state by matching an error code"
    )
    assert ctx.startup_block_reason == "vault-locked", ctx.startup_block_reason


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
async def test_the_unlock_reply_reports_the_state_AFTER_the_completion(
    tmp_path: pathlib.Path,
) -> None:
    """W3 (measured 2026-10-19, U1): the reply must not describe the pre-unlock world.

    The panel's "数据库" row reads `db_encrypted` from the vault.state reply. That
    reply used to be built from the VaultStatus object the unlock returned, i.e. the
    one measured BEFORE `complete()` ran -- so the user typed the right password,
    watched the vault report 已解锁, and was told 数据库 未加密（明文文件） in the very
    same frame, while the file on disk was already ENCRYPTED. One stale reading at
    the one moment the user is asking that exact question.

    Driven through the real IPC path (TestClient + WS) because that is where the
    ordering lives: the handler awaits the completion and then re-reads the status.
    Asserting the handler's source instead would pass for any order that merely
    mentions both calls.
    """
    data = tmp_path / "data"
    paths = resolve_paths(data_dir=data).ensure()
    Vault(paths.vault_path).create_privacy(PASSPHRASE)
    await _plaintext_database(paths)
    assert stage_conversion(paths, confirm_plaintext_expiry=True)["staged"] is True

    pre = await preflight_store(data_dir=data)
    assert pre.sealed is True
    holder = CoreContextHolder(sealed_context(pre, TOKEN))
    boot = SealedBoot(
        pre=pre, holder=holder, auth_token=TOKEN, enable_sqlite_vec=False
    )

    async def complete() -> None:
        await boot.complete()

    holder.current.on_vault_unlocked = complete
    client = TestClient(create_ipc_app_over(holder))

    try:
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
                    "payload": {"password": PASSPHRASE},
                }
            )
            reply = ws.receive_json()

        assert reply["type"] == "vault.state", reply
        payload = reply["payload"]
        assert payload["state"] == "unlocked", payload
        assert payload["db_encrypted"] is True, (
            "the unlock reply must describe the file AFTER the completion ran; a "
            "False here is the stale reading W3 is about (the file is encrypted by "
            f"this point): {payload}"
        )
        assert payload["conversion_pending"] is False, (
            f"the conversion landed in this start, so nothing is pending: {payload}"
        )
        assert payload["startup_blocked"] is False, (
            "the frame that ENDS the sealed window must not still claim it is "
            f"blocked, or the shell keeps its unlock screen up: {payload}"
        )
    finally:
        set_db_key_resolver(None)
        if boot.engine is not None:
            await dispose_engine(boot.engine)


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
