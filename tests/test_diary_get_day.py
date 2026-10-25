"""日记可以按天看（P-191）。

卡片一直只有两块：**今天** 与 **以前写的**（最近若干篇）。想再读**某一天**的人没有办法问——
只能等那篇还留在 recent 列表里。

这一片加一条真正的读命令：

- **Core**：`DiaryStore.entry_for(day)`（按 `YYYY-MM-DD` 读一天；未知的日期回 `None`，
  因为「那天她没写」是一个事实，不是一张空白页）；日期格式**在 store 里校验**，
  非法格式回 `diary_error`；
- **IPC**：`diary.get {day}` → `diary.state {entry}`；
- **壳**：日记卡上一个日期选择 + 「看那天」，答出来要么是那一篇、要么是「那天她没写」。
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from sora.application.diary import DiaryStore
from sora.protocol.messages import CommandType, Envelope
from sora.store import apply_migrations, create_engine, dispose_engine


async def _store(tmp_path):
    engine = await create_engine(tmp_path / "diary.db")
    await apply_migrations(engine)
    store = DiaryStore(engine)
    entry = await store.write_once(
        content="今天换完盆了。",
        stage="熟悉",
        mood="安稳",
        activity="换盆",
        anchors=["阳台"],
        source="test",
        now=datetime(2026, 10, 24, 20, 0, tzinfo=UTC),
    )
    assert entry is not None
    return store, entry, engine


async def test_a_day_can_be_read_by_its_date(tmp_path) -> None:
    store, entry, engine = await _store(tmp_path)
    found = await store.entry_for(entry["day"])
    assert found is not None
    assert found["content"] == "今天换完盆了。"
    assert await store.entry_for("1999-01-01") is None, (
        "a day she did not write answers None -- that is a fact, not a blank page"
    )
    await dispose_engine(engine)


async def test_a_malformed_date_is_refused_at_the_store(tmp_path) -> None:
    store, _entry, engine = await _store(tmp_path)
    with pytest.raises(ValueError):
        await store.entry_for("25/10/2026")
    await dispose_engine(engine)


async def test_the_command_is_declared_and_dispatched() -> None:
    from sora.ipc.handlers.diary import HANDLERS, diary_get

    assert CommandType.DIARY_GET.value == "diary.get"
    assert HANDLERS[CommandType.DIARY_GET] is diary_get


async def test_the_handler_answers_with_the_entry_or_none(tmp_path) -> None:
    from sora.ipc.handlers.diary import diary_get

    store, entry, engine = await _store(tmp_path)

    class _Ctx:
        diary = store

    hit = await diary_get(_Ctx(), Envelope(type="diary.get", payload={"day": entry["day"]}))
    assert hit.type == "diary.state"
    assert hit.payload["entry"]["content"] == "今天换完盆了。"
    miss = await diary_get(_Ctx(), Envelope(type="diary.get", payload={"day": "1999-01-01"}))
    assert miss.payload["entry"] is None
    bad = await diary_get(_Ctx(), Envelope(type="diary.get", payload={"day": "nope"}))
    assert bad.type == "error"
    assert bad.payload["code"] == "diary_error"
    await dispose_engine(engine)


def test_the_card_can_ask_for_a_day() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    card = (root / "shell" / "src" / "components" / "DiaryCard.vue").read_text(encoding="utf-8")
    assert '"diary.get"' in card
    assert 'data-testid="diary-get-day"' in card
    assert 'data-testid="diary-get-submit"' in card
    assert 'data-testid="diary-get-entry"' in card
    assert 'data-testid="diary-get-empty"' in card
    assert "那天她没写。" in card