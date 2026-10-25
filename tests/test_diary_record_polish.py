"""记录页的两个补丁：说清截断、把魔法字符串变成常量（P-210）。

P-209 写了记录页，但留了两处：**截断没有任何说明**、**`"record"` 是散在两边的字面量**。

- 截断：记录最多 8 行。一天做了 10 件时，前 8 件之后必须写「（还有 2 件没写进来。）」——
  总数来自 store（P-187/P-188 的规矩），**不是数切片**；
- 常量：Core 的 `DIARY_SOURCE_RECORD` 与壳的 `DIARY_SOURCE_RECORD` 必须**是同一个词**，
  否则记录页会静默地变回「她写的」。
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from sora.application.diary import DIARY_SOURCE_RECORD, DiaryStore, DiaryWriter
from sora.presence.life_day import LifeDayStore
from sora.store import apply_migrations, create_engine, dispose_engine

ROOT = Path(__file__).resolve().parents[1]


async def _setup(tmp_path):
    engine = await create_engine(tmp_path / "diary.db")
    await apply_migrations(engine)
    day = LifeDayStore(engine)
    await day.ensure_schema()
    store = DiaryStore(engine)
    await store.ensure_schema()
    now = datetime(2026, 10, 26, 20, 0, tzinfo=UTC)
    return DiaryWriter(store, None, life_day=day), day, now, engine


async def test_a_long_day_says_how_many_rows_did_not_fit(tmp_path) -> None:
    writer, day, now, engine = await _setup(tmp_path)
    for index in range(10):
        await day.append(
            kind="step_completed", summary=f"第 {index} 件事", origin="user", at=now
        )
    entry = await writer.maybe_write(now)
    assert entry is not None
    assert entry["content"].count("·") == 8, "the page shows at most eight rows"
    assert "还有 2 件没写进来" in entry["content"], (
        "a record that silently stops is the same lie as an empty diary"
    )
    await dispose_engine(engine)


async def test_a_short_day_has_no_such_line(tmp_path) -> None:
    writer, day, now, engine = await _setup(tmp_path)
    await day.append(kind="step_completed", summary="只有一件", origin="user", at=now)
    entry = await writer.maybe_write(now)
    assert entry is not None
    assert "没写进来" not in entry["content"]
    await dispose_engine(engine)


def test_the_two_sides_agree_on_the_word() -> None:
    store = (ROOT / "shell" / "src" / "composables" / "useCompanion.ts").read_text(
        encoding="utf-8"
    )
    assert 'export const DIARY_SOURCE_RECORD = "record";' in store
    assert DIARY_SOURCE_RECORD == "record"
    card = (ROOT / "shell" / "src" / "components" / "DiaryCard.vue").read_text(
        encoding="utf-8"
    )
    # P-211: the card reads the stored KIND now; the free-text source is no longer
    # the contract (a record page can carry any profile id in source).
    assert "today.source_kind === DIARY_KIND_RECORD" in card
    assert 'today.source === \'record\'' not in card, (
        "the literal must not survive in the card -- a typo there is invisible"
    )