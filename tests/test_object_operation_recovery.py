# 对象仓的启动收尾：没走到元数据提交的落仓要被标成失败，没人认领的字节要删掉，
# 有资产行认领的字节要留下。没有这一步，那些字节既不会被回收（GC 只按资产行找），
# 也不会出现在任何读数里。

from __future__ import annotations

from pathlib import Path

import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.app import _UtteranceAssetSink
from sora.config import resolve_paths
from sora.continuity.vault import Vault
from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.objects import LocalObjectStore, ObjectOpState, object_path_for


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "recover.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def store(engine: AsyncEngine, tmp_path: Path) -> LocalObjectStore:
    paths = resolve_paths(tmp_path / "data").ensure()
    vault = Vault(paths.vault_path)
    vault.create_privacy("test-pass")
    return LocalObjectStore(paths, engine, vault)


async def _plant_operation(engine: AsyncEngine, key: str, state: str) -> str:
    operation_id = f"op-{state}"
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO object_operations
                    (operation_id, object_key, operation_type, state, attempt, last_error)
                VALUES (:id, :key, 'put', :state, 1, NULL)
                """
            ),
            {"id": operation_id, "key": key, "state": state},
        )
    return operation_id


async def _state(engine: AsyncEngine, operation_id: str) -> str:
    async with engine.connect() as conn:
        return str(
            await conn.scalar(
                text("SELECT state FROM object_operations WHERE operation_id = :id"),
                {"id": operation_id},
            )
        )


async def test_orphan_bytes_are_removed_and_the_operation_marked_failed(
    engine: AsyncEngine, store: LocalObjectStore
) -> None:
    """字节就位而元数据没提交：那是一份没人认领的字节，要删掉并记成失败。"""

    ref = await store.put_bytes(
        b"orphan-bytes", media_type="image/png", owner_type="message", owner_id="m"
    )
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM asset_references"))
        await conn.execute(text("DELETE FROM assets"))
    operation_id = await _plant_operation(
        engine, ref.object_key, ObjectOpState.OBJECT_COMMITTED.value
    )
    path = object_path_for(store._paths.objects, ref.object_key)
    assert path.exists()

    removed = await store.recover_stale_operations()

    assert removed == [ref.object_key]
    assert not path.exists(), "没有资产行认领的字节必须删掉"
    assert await _state(engine, operation_id) == ObjectOpState.FAILED.value


async def test_bytes_claimed_by_an_asset_row_are_kept(
    engine: AsyncEngine, store: LocalObjectStore
) -> None:
    """有资产行认领的字节不能删：那会变成一条指向空文件的引用。"""

    ref = await store.put_bytes(
        b"claimed-bytes", media_type="image/png", owner_type="message", owner_id="m"
    )
    operation_id = await _plant_operation(
        engine, ref.object_key, ObjectOpState.OBJECT_COMMITTED.value
    )
    path = object_path_for(store._paths.objects, ref.object_key)

    removed = await store.recover_stale_operations()

    assert removed == []
    assert path.exists()
    assert await _state(engine, operation_id) == ObjectOpState.FAILED.value


async def test_a_staged_operation_is_marked_failed_without_touching_bytes(
    engine: AsyncEngine, store: LocalObjectStore
) -> None:
    """字节还没落到对象目录的操作：只把状态收掉。"""

    ref = await store.put_bytes(
        b"staged-bytes", media_type="image/png", owner_type="message", owner_id="m"
    )
    operation_id = await _plant_operation(engine, ref.object_key, ObjectOpState.STAGED.value)
    path = object_path_for(store._paths.objects, ref.object_key)

    removed = await store.recover_stale_operations()

    assert removed == []
    assert path.exists()
    assert await _state(engine, operation_id) == ObjectOpState.FAILED.value


async def test_the_startup_maintenance_runs_both_halves(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    """启动收尾走的是同一条路：先修落仓，再回收没有引用的资产。"""

    paths = resolve_paths(tmp_path / "data").ensure()
    vault = Vault(paths.vault_path)
    vault.create_privacy("test-pass")
    sink = _UtteranceAssetSink(paths, engine, vault)

    stored = await sink.store(b"recover-me", media_type="image/png")
    assert stored is not None
    # 模拟「字节已就位、元数据没提交」：资产行不在了，字节还在。
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM asset_references"))
        await conn.execute(text("DELETE FROM assets"))
    operation_id = await _plant_operation(
        engine, str(stored["object_key"]), ObjectOpState.OBJECT_COMMITTED.value
    )

    result = await sink.maintain()

    assert result["recovered"] == 1
    assert await _state(engine, operation_id) == ObjectOpState.FAILED.value

def test_the_startup_path_calls_the_object_maintenance() -> None:
    """有方法却没人调等于没有：启动路径必须真的跑这一趟。"""

    source = Path(__file__).resolve().parents[1] / "core" / "src" / "sora" / "app.py"
    text = source.read_text(encoding="utf-8")
    assert "await utterance_sink.maintain()" in text
    assert "object store maintenance skipped" in text

async def test_a_leftover_staging_file_is_swept_at_startup(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    """启动时还留在暂存目录的半成品没有任何资产行认领：删掉，并计入读数。"""

    paths = resolve_paths(tmp_path / "data").ensure()
    vault = Vault(paths.vault_path)
    vault.create_privacy("test-pass")
    sink = _UtteranceAssetSink(paths, engine, vault)
    paths.staging.mkdir(parents=True, exist_ok=True)
    leftover = paths.staging / "crashed-mid-put.tmp"
    leftover.write_bytes(b"half-written" * 1024)
    keep = paths.staging / "not-a-temp.txt"
    keep.write_bytes(b"keep me")

    result = await sink.maintain()

    assert result["staging"] == 1
    assert not leftover.exists()
    assert keep.exists(), "只清 .tmp 半成品，别动别的文件"
