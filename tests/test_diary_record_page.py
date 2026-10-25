"""没有模型时，日记写一页「记录」，而不是什么都不写（P-209）。

日记今天完全依赖模型：离线档 `available()` 为假 → `maybe_write()` 直接返回 None
→ **那一页永远不存在**，
而卡片只能显示「她还没写过日记」。读起来像「今天什么都没发生」，其实只是「今天没有模型」。

这一片在有当日行、但没有模型时写一页**记录**：

- 内容是**行本身的列表**（`今天记下的事：· …`），没有形容词、没有情绪词；
- `source` 写成字面量 `record`，于是每个读面都能告诉人「这一页是记录，不是她写的」；
- 已经有当日页时仍然不覆盖（`today()` 非空即返回），模型有了之后照旧走原来的路径。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sora.application.diary import DiaryStore, DiaryWriter
from sora.presence.life_day import LifeDayStore
from sora.store import apply_migrations, create_engine, dispose_engine


async def _setup(tmp_path):
    engine = await create_engine(tmp_path / "diary.db")
    await apply_migrations(engine)
    day = LifeDayStore(engine)
    await day.ensure_schema()
    store = DiaryStore(engine)
    await store.ensure_schema()
    now = datetime(2026, 10, 26, 20, 0, tzinfo=UTC)
    writer = DiaryWriter(store, None, life_day=day)
    return writer, store, day, now, engine


async def test_without_a_model_the_day_is_recorded(tmp_path) -> None:
    writer, store, day, now, engine = await _setup(tmp_path)
    await day.append(
        kind="step_completed", summary="把阳台的薄荷换盆了", origin="user", at=now
    )
    entry = await writer.maybe_write(now)
    assert entry is not None, "a day with rows must not vanish because no model is configured"
    # P-212: the kind is a column now; `source` stays empty for a record page.
    assert entry["source_kind"] == "record"
    assert entry["source"] == ""
    assert "换盆" in entry["content"]
    assert entry["content"].startswith("今天记下的事：")
    await dispose_engine(engine)


async def test_an_empty_day_still_has_no_page(tmp_path) -> None:
    writer, store, day, now, engine = await _setup(tmp_path)
    assert await writer.maybe_write(now) is None, (
        "a record of nothing is not a diary entry -- it is an empty page pretending"
    )
    await dispose_engine(engine)


async def test_a_record_is_never_overwritten(tmp_path) -> None:
    writer, store, day, now, engine = await _setup(tmp_path)
    await day.append(kind="step_completed", summary="第一件事", origin="user", at=now)
    first = await writer.maybe_write(now)
    assert first is not None
    assert await writer.maybe_write(now) is None, "one page per day, record or not"
    await dispose_engine(engine)


def test_the_card_says_it_is_a_record() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    card = (root / "shell" / "src" / "components" / "DiaryCard.vue").read_text(encoding="utf-8")
    assert 'data-testid="diary-record-note"' in card
    assert "这一页只是记录" in card
    assert "她今天做过的事" in card or "是她今天做过的事" in card