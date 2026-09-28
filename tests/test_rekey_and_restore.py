"""11.6 rekey and 11.9 archived-restore: rotation and capacity recovery.

Rekey re-wraps the SAME VMK under a new password — objects and the derived
database DEK are untouched (spec section 9: rotation re-wraps, never
re-encrypts). Archived reflections restore to active with their audit trail
intact (归档/压缩/清理后可恢复且不破坏追溯).
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.cognition.reflection import ReflectionStore, RetentionStore
from sora.cognition.store import CognitionStore
from sora.config import resolve_paths
from sora.continuity import Vault, VaultLockedError, VaultUnlockError
from sora.store import apply_migrations, create_engine, dispose_engine

PASSPHRASE_V1 = "-".join(["first", "passphrase"])
PASSPHRASE_V2 = "-".join(["second", "passphrase"])


# --- 11.6 rekey ---


@pytest.fixture
def app_paths(tmp_path: Path):
    return resolve_paths(data_dir=tmp_path / "data").ensure()


@pytest.mark.asyncio
async def test_rekey_rewraps_same_vmk(app_paths: Path) -> None:
    vault = Vault(app_paths.vault_path)
    vault.create_privacy(PASSPHRASE_V1)
    meta_v1_bytes = app_paths.vault_path.read_bytes()
    vmk_before = vault.vmk  # unlocked at creation
    assert vault._meta.key_version == 1  # noqa: SLF001 - rotation test

    new_meta = vault.rekey_password(new_password=PASSPHRASE_V2)
    assert new_meta.key_version == 2
    assert new_meta.mode == "privacy"
    # Meta was rewritten (bumped version), the VMK is unchanged in memory.
    assert app_paths.vault_path.read_bytes() != meta_v1_bytes
    assert vault.vmk == vmk_before

    # Old password no longer opens; the new one does (fresh process view).
    fresh = Vault(app_paths.vault_path)
    with pytest.raises(VaultUnlockError):
        fresh.unlock(PASSPHRASE_V1)
    fresh.unlock(PASSPHRASE_V2)
    assert fresh.vmk == vmk_before  # same VMK, new wrap


@pytest.mark.asyncio
async def test_rekey_sealed_vault_fails_closed(app_paths: Path) -> None:
    vault = Vault(app_paths.vault_path)
    vault.create_privacy(PASSPHRASE_V1)
    vault.lock()
    with pytest.raises(VaultLockedError):
        vault.rekey_password(new_password=PASSPHRASE_V2)
    # Meta untouched on the failed attempt.
    assert vault.mode == "privacy"


# --- 11.9 archived restore ---


@pytest_asyncio.fixture
async def reflection_env(tmp_path: Path):
    engine = await create_engine(tmp_path / "reflections.db")
    await apply_migrations(engine)
    store = ReflectionStore(engine)
    retention = RetentionStore(engine)
    cognition = CognitionStore(engine)
    yield store, retention, cognition, engine
    await dispose_engine(engine)


async def _seed_reflections(store: ReflectionStore, cognition: CognitionStore, count: int) -> None:
    for index in range(count):
        evidence_id = await cognition.append_evidence(
            content=f"seed evidence {index}", source="test"
        )
        await store.add_reflection(
            kind="preference",
            text_content=f"反思 {index}",
            evidence=[f"evidence:{evidence_id}"],
        )


@pytest.mark.asyncio
async def test_archived_reflection_restores_to_active(reflection_env) -> None:
    store, retention, cognition, engine = reflection_env
    await _seed_reflections(store, cognition, 3)
    from sqlalchemy import text

    async with engine.begin() as conn:
        # Archive one reflection the way capacity retention does.
        await conn.execute(
            text(
                "UPDATE reflections SET status = 'archived' "
                "WHERE reflection_id = ("
                "  SELECT reflection_id FROM reflections ORDER BY created_at LIMIT 1)"
            )
        )
    archived = await retention.archived()
    assert len(archived) == 1
    target = archived[0]["reflection_id"]

    restored = await retention.restore_archived(reflection_id=target)
    assert restored == {"reflection_id": target, "status": "active"}
    # It is visible among active reflections again; audit trail intact.
    active = await store.list_active(limit=10)
    assert any(r["reflection_id"] == target for r in active)


@pytest.mark.asyncio
async def test_restore_rejects_unknown_or_active_ids(reflection_env) -> None:
    store, retention, cognition, _engine = reflection_env
    await _seed_reflections(store, cognition, 1)
    assert await retention.restore_archived(reflection_id="missing") is None
    active = await store.list_active(limit=1)
    # An active (never-archived) reflection is not a restore target.
    assert await retention.restore_archived(reflection_id=active[0]["reflection_id"]) is None
