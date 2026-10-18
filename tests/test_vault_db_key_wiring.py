"""11.6: VaultService <-> database page-key wiring.

The SQLCipher page key is derived from the vault VMK (distinct HKDF info
domain from the object DEK) and handed to ``sora.store.db`` through a
resolver. While the vault is unlocked the resolver yields the same key the
vault would derive; once the vault seals, the resolver yields None — a new
engine connection fails closed on an encrypted file instead of silently
reading. In plaintext mode (no vault / no SORA_DB_KEY) engines stay plaintext.

Test keys are assembled at runtime; no credential-shaped literals in source.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.vault_service import VaultService
from sora.config import resolve_paths
from sora.continuity import Vault
from sora.store import (
    EncryptedDatabaseWithoutKeyError,
    apply_migrations,
    create_engine,
    dispose_engine,
)
from sora.store.db import _db_key, set_db_key_resolver
from sora.store.sqlcipher_driver import driver_available

pytestmark = pytest.mark.asyncio

PASSPHRASE = "-".join(["wire", "vault", "db"]) + "-2026"


@pytest.fixture
def app_paths(tmp_path: Path):
    return resolve_paths(data_dir=tmp_path / "data").ensure()


@pytest.fixture
def privacy_vault(app_paths: Path) -> Vault:
    vault = Vault(app_paths.vault_path)
    vault.create_privacy(PASSPHRASE)
    # Creation leaves the vault UNLOCKED; services normally see it sealed.
    vault.lock()
    return vault


@pytest.fixture
def service(privacy_vault: Vault) -> VaultService:
    return VaultService(privacy_vault)


async def test_resolver_tracks_vault_lifecycle(service: VaultService) -> None:
    # Sealed: no page key.
    assert _db_key() is None
    await service.unlock(password=PASSPHRASE)
    derived = _db_key()
    assert derived is not None
    # Same value the vault itself derives (HKDF over the VMK, hex-encoded).
    assert derived == privacy_vault_for(service).database_dek.hex()
    await service.lock(reason="manual")
    assert _db_key() is None


def privacy_vault_for(service: VaultService) -> Vault:
    return service._vault  # noqa: SLF001 - wiring test asserts the derivation


async def test_resolver_survives_repeated_open_close(service: VaultService) -> None:
    await service.unlock(password=PASSPHRASE)
    first = _db_key()
    await service.lock(reason="idle_timeout")
    await service.unlock(password=PASSPHRASE)
    assert _db_key() == first


@pytest.mark.asyncio
async def test_engine_opens_encrypted_after_unlock(
    app_paths: Path, service: VaultService
) -> None:
    if not driver_available():
        pytest.skip("sqlcipher3 driver not installed")
    await service.unlock(password=PASSPHRASE)
    eng = await create_engine(app_paths.db_path)
    try:
        await apply_migrations(eng)
    finally:
        await dispose_engine(eng)
    # The db file must not be plaintext on disk.
    from sora.store.sqlcipher_driver import header_is_plaintext_sqlite

    assert not header_is_plaintext_sqlite(app_paths.db_path)


@pytest.mark.asyncio
async def test_sealed_vault_blocks_new_engine_on_encrypted_file(
    app_paths: Path, service: VaultService
) -> None:
    if not driver_available():
        pytest.skip("sqlcipher3 driver not installed")
    await service.unlock(password=PASSPHRASE)
    eng = await create_engine(app_paths.db_path)
    await apply_migrations(eng)
    await dispose_engine(eng)
    # Lock: the resolver now yields None; the file is encrypted, so a fresh
    # engine must fail closed rather than treat it as plaintext.
    #
    # The failure now lands in create_engine itself, as a NAMED condition
    # (EncryptedDatabaseWithoutKeyError), instead of surfacing later as a codec
    # error during migrations. The intent is unchanged -- fail closed, never read
    # an encrypted file as plaintext -- and failing earlier with an explanation is
    # strictly better than a 26-line "file is not a database" traceback.
    await service.lock(reason="lock_screen")
    with pytest.raises(EncryptedDatabaseWithoutKeyError):
        await create_engine(app_paths.db_path)


@pytest_asyncio.fixture
async def _cleanup_resolver():
    yield
    set_db_key_resolver(None)
