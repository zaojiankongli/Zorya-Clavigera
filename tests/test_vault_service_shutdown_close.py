"""The one VaultService per process must be CLOSED at shutdown (resolver hygiene).

WHY THIS EXISTS
---------------
`VaultService.__init__` registers a process-global page-key resolver
(`sora.store.db.set_db_key_resolver`) and `close()` unregisters it. Production never
called `close()`: the service is long-lived for the whole Core process, so with a
one-shot CLI the leak was invisible. But the resolver is module-global and outlives the
object; an in-process re-entry (tests today, an embedded Core later) then creates a
fresh database that silently opens ENCRYPTED because a stale resolver still hands out
a key from the previous vault -- measured 2026-10-17, and the reason `close()` exists
at all.

R8's "two VaultService instances" is already gone (the two construction sites are
mutually exclusive: one in the preflight when a vault file exists, one fallback in
`assemble_runtime` when it does not). This slice closes the remaining half: the single
instance is now released in `run_forever`'s shutdown, after the engine is disposed.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sora.application.vault_service import VaultService
from sora.config import resolve_paths
from sora.continuity import Vault
from sora.store.db import _db_key, set_db_key_resolver

REPO = Path(__file__).resolve().parents[1]
APP = REPO / "core" / "src" / "sora" / "app.py"


@pytest.mark.asyncio
async def test_close_releases_the_global_page_key_resolver(tmp_path: Path) -> None:
    paths = resolve_paths(data_dir=tmp_path / "data").ensure()
    Vault(paths.vault_path).create_convenience()
    service = VaultService(Vault(paths.vault_path))
    try:
        status = await service.startup_unlock()
        assert status.state == "unlocked", status
        assert _db_key() is not None, (
            "a convenience vault must hand out a page key while unlocked, or the "
            "case proves nothing"
        )
        service.close()
        assert _db_key() is None, (
            "close() must unregister the resolver; otherwise the next engine in this "
            "process opens a plaintext database as ciphertext"
        )
        # Idempotent: shutdown paths can be retried.
        service.close()
        assert _db_key() is None
    finally:
        service.close()
        set_db_key_resolver(None)


def test_run_forever_closes_the_vault_service_after_disposing_the_engine() -> None:
    source = APP.read_text(encoding="utf-8")
    runner = source.split("async def run_forever(", 1)[1]
    close_at = runner.index("_vault_service.close()")
    dispose_at = runner.index("await dispose_engine(engine)")
    assert dispose_at < close_at, (
        "the vault service must be closed AFTER the engine is disposed: closing the "
        "resolver while the store still exists would be a race against disposal"
    )
    # The sealed path never assembled a runtime; the holder's context still owns the
    # preflight service and must be closed too.
    assert 'getattr(holder.current, "vault_service", None)' in runner
    assert 'getattr(runtime.ctx, "vault_service", None)' in runner
