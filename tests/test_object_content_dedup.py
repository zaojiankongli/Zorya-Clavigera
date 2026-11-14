# 对象仓的内容去重：同内容二次落仓复用已有 asset 行（2026-11-07 复审）。
#
# 平台重推旧事件时，跨重启的进程内判重失效，put_bytes 每次都会 INSERT 一条
# 新 assets 行——对象字节按内容寻址不重复，但元数据行随重推次数累积，且
# 每行都带一条活跃 owner 引用。去重后：同内容 + 同媒体类型 + 同加密档位
# 的活跃资产只保留一行，重复落仓复用它的 asset_id，引用簿记照常登记。
#
# 断言全部走可观测行为（AssetRef 的 identity）：asset_id 是 assets 表主键、
# 每次新插入都用全新 uuid4，所以「二次落仓返回同一 asset_id」与「无新行」
# 等价，不需要裸 SQL 数行。

from __future__ import annotations

from pathlib import Path

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.config import resolve_paths
from sora.continuity.vault import Vault
from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.objects import LocalObjectStore


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "dedup.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def store(engine: AsyncEngine, tmp_path: Path) -> LocalObjectStore:
    paths = resolve_paths(tmp_path / "data").ensure()
    vault = Vault(paths.vault_path)
    vault.create_privacy("test-pass")
    return LocalObjectStore(paths, engine, vault)


async def test_same_content_reuses_the_existing_asset(
    engine: AsyncEngine, store: LocalObjectStore
) -> None:
    data = b"png-bytes-identical"
    first = await store.put_bytes(
        data, media_type="image/png", owner_type="message", owner_id="utterance"
    )
    second = await store.put_bytes(
        data, media_type="image/png", owner_type="message", owner_id="utterance"
    )
    assert second.asset_id == first.asset_id
    assert second.object_key == first.object_key


async def test_different_content_still_gets_its_own_asset(
    engine: AsyncEngine, store: LocalObjectStore
) -> None:
    first = await store.put_bytes(
        b"png-a", media_type="image/png", owner_type="message", owner_id="utterance"
    )
    second = await store.put_bytes(
        b"png-b", media_type="image/png", owner_type="message", owner_id="utterance"
    )
    assert first.asset_id != second.asset_id


async def test_same_content_different_media_type_is_a_different_asset(
    engine: AsyncEngine, store: LocalObjectStore
) -> None:
    data = b"identical-bytes"
    first = await store.put_bytes(
        data, media_type="image/png", owner_type="message", owner_id="utterance"
    )
    second = await store.put_bytes(
        data,
        media_type="application/octet-stream",
        owner_type="message",
        owner_id="utterance",
    )
    assert first.asset_id != second.asset_id, "媒体类型参与资产身份"
    assert second.media_type == "application/octet-stream"


async def test_deduped_reference_still_reads_back_byte_identical(
    engine: AsyncEngine, store: LocalObjectStore
) -> None:
    data = b"read-back-check"
    first = await store.put_bytes(
        data, media_type="image/png", owner_type="message", owner_id="utterance"
    )
    second = await store.put_bytes(
        data, media_type="image/png", owner_type="message", owner_id="utterance"
    )
    assert store.open_bytes(second.object_key) == data
    assert first.object_key == second.object_key


async def test_repeated_replays_converge_on_one_asset(
    engine: AsyncEngine, store: LocalObjectStore
) -> None:
    """重推四次（跨重启场景的形状）：全部收敛到同一个 asset_id。"""

    data = b"replay-target"
    refs = [
        await store.put_bytes(
            data, media_type="image/png", owner_type="message", owner_id="utterance"
        )
        for _ in range(4)
    ]
    assert len({ref.asset_id for ref in refs}) == 1
    assert len({ref.object_key for ref in refs}) == 1
