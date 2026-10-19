"""U6: does `startup_unlock()` depend on an engine existing? (audited 2026-10-19)

WHY THIS EXISTS
---------------
`privacy-vault-conversion-design-20261019.md` U6 recorded an open question from §6.178:
the preflight was moved to construct and auto-unlock the vault BEFORE the engine, and it
was never audited whether `startup_unlock()` secretly needs a database. If it did, the
sealed-boot ordering would be building on a false premise.

This test answers it with the two observable claims that matter:

1. **No engine required**: a convenience vault unlocks when NO database file exists at
   all, the page-key resolver starts handing out the DEK, and the database file is
   still absent afterwards (nothing was created as a side effect).
2. **Privacy stays sealed without one** too: no engine, no password -> `sealed`, no key.

The static assertion pins the implementation half: the function body mentions neither
`engine` nor `create_engine`, so a future edit that reaches for a store fails here
rather than only in a boot ordering nobody tests.
"""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from sora.application import vault_service as vault_service_module
from sora.application.vault_service import VaultService
from sora.config import resolve_paths
from sora.continuity import Vault
from sora.store.db import _db_key, set_db_key_resolver

PASSPHRASE = "-".join(["correct", "horse", "battery"])


@pytest.mark.asyncio
async def test_convenience_unlock_works_with_no_database_file(tmp_path: Path) -> None:
    paths = resolve_paths(data_dir=tmp_path / "data").ensure()
    Vault(paths.vault_path).create_convenience()
    service = VaultService(Vault(paths.vault_path), db_path=paths.db_path)
    try:
        assert not paths.db_path.exists(), "the fixture must start without a database"
        before = _db_key()
        status = await service.startup_unlock()
        assert status.state == "unlocked", status
        assert _db_key() is not None, (
            "an unlocked convenience vault must expose the page key with no engine"
        )
        assert not paths.db_path.exists(), (
            "startup_unlock must not create a database as a side effect"
        )
        # No file -> 'cannot tell', not a reassuring answer.
        assert status.db_encrypted is None
        assert before is None, "baseline: no resolver should be registered before this"
    finally:
        service.close()
        set_db_key_resolver(None)


@pytest.mark.asyncio
async def test_privacy_stays_sealed_with_no_database_file(tmp_path: Path) -> None:
    paths = resolve_paths(data_dir=tmp_path / "data").ensure()
    Vault(paths.vault_path).create_privacy(PASSPHRASE)
    service = VaultService(Vault(paths.vault_path), db_path=paths.db_path)
    try:
        status = await service.startup_unlock()
        assert status.state == "sealed", status
        assert _db_key() is None, "a sealed privacy vault must not expose a page key"
        assert not paths.db_path.exists()
    finally:
        service.close()
        set_db_key_resolver(None)


def test_startup_unlock_never_references_an_engine() -> None:
    body = inspect.getsource(vault_service_module.VaultService.startup_unlock)
    assert "create_engine" not in body
    assert "engine" not in body, (
        "the preflight unlocks before the engine exists; touching one here would break "
        "the sealed-boot ordering"
    )
