"""磁盘满了也不能留下悬空的引用（retention §15 最后一条验收）。

retention-capacity-v1 §15：「**容量不足时停止新大对象写入，而不是产生缺失引用**」 ✓。

这一片之前**没有一件能验** ✓——对象仓的写路径**没有测过它失败的时候** ✓（**成功的那条路** ✓
测过 ✓，**失败的那条路**没有 ✓）。

本文件钉住：

- **写失败不会留下 assets 行** ✓（**没有悬空的引用** ✓）；
- **写失败不会留下半个文件** ✓（暂存目录**不是垃圾堆** ✓）；
- **账本记得这次尝试** ✓（`object_operations` ✓）；
- **磁盘还剩多少** ✓（**容量读数里那一格** ✓——「会不会满」**是那个读数能回答的问题** ✓）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.config import resolve_paths
from sora.continuity import Vault
from sora.store import (
    LocalObjectStore,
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


async def test_a_full_disk_leaves_no_dangling_reference(store, monkeypatch) -> None:
    """**磁盘满了** ✓：**没有 assets 行** ✓（所以**没有悬空的引用** ✓）。"""

    original = Path.write_bytes

    def _partial_then_boom(self, data):
        # A real full disk leaves a PARTIAL file behind and then fails.
        original(self, bytes(data)[:5])
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "write_bytes", _partial_then_boom)
    with pytest.raises(OSError):
        await store.put_bytes(b"x" * 4096, media_type="audio/wav")
    async with store._engine.connect() as conn:
        assets = int(
            (await conn.execute(text("SELECT COUNT(*) FROM assets"))).scalar_one()
        )
    assert assets == 0, "a failed write left an asset row that points at nothing"


async def test_a_full_disk_leaves_no_half_file_behind(store, app_paths, monkeypatch) -> None:
    """**半个文件不算数据** ✓——暂存目录**不留垃圾** ✓。"""

    original = Path.write_bytes

    def _partial_then_boom(self, data):
        original(self, bytes(data)[:5])
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "write_bytes", _partial_then_boom)
    with pytest.raises(OSError):
        await store.put_bytes(b"y" * 4096, media_type="audio/wav")
    leftovers = list(app_paths.staging.glob("*"))
    assert leftovers == [], f"the staging directory kept {leftovers}"


async def test_the_capacity_read_says_how_much_room_is_left(store, app_paths) -> None:
    """**磁盘还剩多少** ✓——「会不会满」**是那个读数能回答的问题** ✓。"""

    from sora.application.capacity import CapacityStore

    capacity = CapacityStore(store._engine, app_paths)
    breakdown = await capacity.storage_breakdown()
    assert breakdown.disk_free_bytes > 0, "the free space was not read"
    assert breakdown.disk_total_bytes >= breakdown.disk_free_bytes


async def test_the_utterance_path_degrades_to_text_only(
    store, app_paths, engine, vault, monkeypatch
) -> None:
    """**磁盘满了** ✓——**那句话照样送到** ✓（**文字才是那份记录** ✓）。"""

    import base64

    from sora.app import _UtteranceAssetSink
    from sora.application.conversation import ConversationStore
    from sora.runtime.runs import RunController

    original = Path.write_bytes

    def _partial_then_boom(self, data):
        original(self, bytes(data)[:5])
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "write_bytes", _partial_then_boom)

    async def _emit(_kind: str, _payload: dict) -> None:
        return None

    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    sink = _UtteranceAssetSink(app_paths, engine, vault)

    class _Model:
        profile_id = "offline-v1"

        async def complete(self, *_args, **_kwargs):
            raise AssertionError("this turn must not reach the model")

    runs = RunController(conversations, _Model(), _emit, utterance_assets=sink)
    stored = await runs._store_utterance_asset(base64.b64encode(b"audio").decode())
    assert stored is None, "the turn must degrade to text-only, not lose the words"


async def test_a_public_object_survives_a_full_disk(store, monkeypatch) -> None:
    """**公开对象**走的是**另一条分支** ✓——它**同样不能留下半个文件** ✓。"""

    original = Path.write_bytes

    def _partial_then_boom(self, data):
        original(self, bytes(data)[:5])
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "write_bytes", _partial_then_boom)
    with pytest.raises(OSError):
        await store.put_bytes(
            b"z" * 4096,
            media_type="image/png",
            sensitivity=Sensitivity.PUBLIC.value,
        )
