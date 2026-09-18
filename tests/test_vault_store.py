from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.config import resolve_paths
from sora.continuity import (
    UnsupportedPlatformError,
    Vault,
    VaultAlreadyExistsError,
    VaultLockedError,
    VaultState,
    VaultUnlockError,
)
from sora.store import (
    LocalObjectStore,
    ObjectStoreError,
    Sensitivity,
    apply_migrations,
    create_engine,
    dispose_engine,
)


@pytest.fixture
def app_paths(tmp_path: Path):
    return resolve_paths(data_dir=tmp_path / "data").ensure()


@pytest.fixture
def vault(app_paths):
    v = Vault(app_paths.vault_path)
    v.create_privacy("correct-horse-battery")
    return v


@pytest_asyncio.fixture
async def engine(app_paths):
    eng = await create_engine(app_paths.db_path)
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def store(app_paths, engine, vault):
    return LocalObjectStore(app_paths, engine, vault)


def test_paths_layout(app_paths) -> None:
    assert app_paths.data.name == "data"
    assert app_paths.objects.exists()
    assert app_paths.staging.exists()
    assert app_paths.backups.exists()
    assert app_paths.vault_path.parent == app_paths.data


def test_vault_privacy_roundtrip(app_paths) -> None:
    vault = Vault(app_paths.vault_path)
    vault.create_privacy("s3cret-pass")
    assert vault.state == VaultState.UNLOCKED
    dek = vault.object_dek
    import json

    meta = json.loads(app_paths.vault_path.read_text(encoding="utf-8"))
    assert meta["mode"] == "privacy"
    if meta.get("wrapped_vmk_dpapi"):
        # Dual wrap present on Windows; password still required to unlock.
        assert meta["wrapped_vmk_password"]
    vault.lock()
    assert vault.state == VaultState.SEALED
    with pytest.raises(VaultLockedError):
        _ = vault.object_dek
    with pytest.raises(VaultUnlockError):
        vault.unlock("wrong")
    vault.unlock("s3cret-pass")
    assert vault.object_dek == dek


def test_vault_convenience_windows_only(app_paths) -> None:
    import os

    vault = Vault(app_paths.vault_path)
    if os.name != "nt":
        with pytest.raises(UnsupportedPlatformError):
            vault.create_convenience()
        return
    vault.create_convenience()
    assert vault.state == VaultState.UNLOCKED
    vault.lock()
    vault.unlock()
    assert vault.state == VaultState.UNLOCKED
    with pytest.raises(VaultAlreadyExistsError):
        vault.create_privacy("nope")


async def test_migrations_idempotent(app_paths) -> None:
    eng = await create_engine(app_paths.db_path)
    try:
        first = await apply_migrations(eng)
        second = await apply_migrations(eng)
        assert first == [
            "0001_initial",
            "0002_assets",
            "0004_conversation",
            "0005_cognition",
            "0006_entity_attention",
            "0007_activity_agreements",
            "0008_embedding_outbox",
            "0009_appraisal_emotion",
            "0010_self_relationship",
            "0011_goals_decision",
            "0012_temporal_ritual",
            "0013_simulation",
            "0014_inner_life",
            "0015_shared_culture",
            "0016_world_learning",
            "0017_skill_growth",
            "0018_reflection_retention",
            "0019_care_identity",
        ]
        assert second == []
    finally:
        await dispose_engine(eng)


async def test_put_get_and_dedupe(store: LocalObjectStore) -> None:
    data = b"hello-sora-bytes"
    a1 = await store.put_bytes(data, media_type="application/octet-stream", owner_id="owner-a")
    a2 = await store.put_bytes(data, media_type="application/octet-stream", owner_id="owner-b")
    assert a1.object_key == a2.object_key
    assert a1.asset_id != a2.asset_id
    assert store.open_bytes(a1.object_key) == data


async def test_sensitive_object_not_plaintext_on_disk(store: LocalObjectStore, app_paths) -> None:
    secret = b"TOP-SECRET-PAYLOAD-XYZ"
    ref = await store.put_bytes(
        secret,
        media_type="text/plain",
        sensitivity=Sensitivity.SENSITIVE.value,
        owner_id="owner-s",
    )
    from sora.store.objects import object_path_for

    assert ref.object_key.startswith("sha256e:")
    path = object_path_for(app_paths.objects, ref.object_key)
    raw = path.read_bytes()
    assert secret not in raw
    assert raw.startswith(b"SORAOBJ1")
    assert store.open_bytes(ref.object_key) == secret


async def test_public_object_plaintext(store: LocalObjectStore, app_paths) -> None:
    data = b"public-bytes"
    ref = await store.put_bytes(
        data, media_type="text/plain", sensitivity=Sensitivity.PUBLIC.value, owner_id="o"
    )
    from sora.store.objects import object_path_for

    assert ref.object_key.startswith("sha256:")
    path = object_path_for(app_paths.objects, ref.object_key)
    assert path.read_bytes() == data
    assert store.open_bytes(ref.object_key) == data


async def test_same_bytes_public_then_sensitive_are_separate(store: LocalObjectStore) -> None:
    data = b"same-bytes-two-modes"
    pub = await store.put_bytes(
        data, media_type="text/plain", sensitivity=Sensitivity.PUBLIC.value, owner_id="pub"
    )
    sec = await store.put_bytes(
        data, media_type="text/plain", sensitivity=Sensitivity.SENSITIVE.value, owner_id="sec"
    )
    assert pub.object_key != sec.object_key
    assert store.open_bytes(pub.object_key) == data
    assert store.open_bytes(sec.object_key) == data


async def test_delete_ref_then_gc(store: LocalObjectStore) -> None:
    data = b"collect-me"
    ref = await store.put_bytes(data, media_type="application/octet-stream", owner_id="gc-owner")
    removed = await store.delete_reference(ref.asset_id, "test", "gc-owner")
    assert removed == 1
    collected = await store.try_collect_garbage()
    assert ref.object_key in collected
    with pytest.raises(ObjectStoreError):
        store.open_bytes(ref.object_key)


async def test_gc_keeps_shared_object_when_sibling_active(store: LocalObjectStore) -> None:
    data = b"shared-content-bytes"
    a1 = await store.put_bytes(
        data, media_type="application/octet-stream", owner_id="owner-a", purpose="a"
    )
    a2 = await store.put_bytes(
        data, media_type="application/octet-stream", owner_id="owner-b", purpose="b"
    )
    assert a1.object_key == a2.object_key
    await store.delete_reference(a1.asset_id, "test", "owner-a")
    collected = await store.try_collect_garbage()
    assert a1.object_key not in collected
    assert store.open_bytes(a2.object_key) == data
    await store.delete_reference(a2.asset_id, "test", "owner-b")
    collected = await store.try_collect_garbage()
    assert a2.object_key in collected


async def test_sealed_vault_blocks_put(store: LocalObjectStore, vault: Vault) -> None:
    vault.lock()
    with pytest.raises(ObjectStoreError):
        await store.put_bytes(b"x", media_type="text/plain", owner_id="z")
