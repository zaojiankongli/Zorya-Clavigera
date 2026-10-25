"""「这一页是记录，不是她写的」变成数据事实（P-211）。

P-209/P-210 用 `source = "record"` 表示记录页——**自由文本里的一个约定**：Core 写它、壳比它，
两边的字面量一旦不一致，记录页会静默地变回「她写的」。

这一片把它变成**列**：

- `diary_entries.source_kind`（`written` / `record`），带 **CHECK**，所以库里不可能有第三个值；
- 迁移 `0061` 从旧的 `source` **回填**（`source = "record"` → `record`，其余 → `written`）；
- `write_once` 收 `source_kind`（默认 `written`），记录页传 `record`；
- 读面（`today` / `recent` / `entry_for`）返回 `source_kind`，壳比的是它。
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from sora.application.diary import (
    DIARY_KIND_RECORD,
    DIARY_KIND_WRITTEN,
    DIARY_KINDS,
    DiaryStore,
    DiaryWriter,
)
from sora.presence.life_day import LifeDayStore
from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.db import DIARY_SOURCE_KIND_MIGRATION_ID


async def _store(tmp_path):
    engine = await create_engine(tmp_path / "diary.db")
    await apply_migrations(engine)
    store = DiaryStore(engine)
    await store.ensure_schema()
    return store, engine


async def test_the_kinds_are_exactly_two() -> None:
    assert DIARY_KINDS == (DIARY_KIND_WRITTEN, DIARY_KIND_RECORD)


async def test_a_written_page_is_written_by_default(tmp_path) -> None:
    store, engine = await _store(tmp_path)
    entry = await store.write_once(
        content="今天把阳台的薄荷换了盆。",
        stage="熟悉",
        mood="安稳",
        activity="换盆",
        anchors=["阳台"],
        source="offline-v1-test",
        now=datetime(2026, 10, 26, 20, 0, tzinfo=UTC),
    )
    assert entry is not None
    assert entry["source_kind"] == DIARY_KIND_WRITTEN
    await dispose_engine(engine)


async def test_the_schema_refuses_a_third_kind(tmp_path) -> None:
    store, engine = await _store(tmp_path)
    with pytest.raises(Exception) as caught:
        await store.write_once(
            content="不该存在的种类",
            stage="—",
            mood="—",
            activity="—",
            anchors=[],
            source="",
            source_kind="prose",
            now=datetime(2026, 10, 26, 20, 0, tzinfo=UTC),
        )
    assert "source_kind" in str(caught.value) or "CHECK" in str(caught.value)
    await dispose_engine(engine)


async def test_the_migration_labels_history_from_the_old_text(tmp_path) -> None:
    engine = await create_engine(tmp_path / "legacy.db")
    await apply_migrations(engine)
    store = DiaryStore(engine)
    await store.ensure_schema()
    async with engine.begin() as conn:
        for day, source in (("2026-10-20", "record"), ("2026-10-21", "offline-v1")):
            await conn.execute(
                text(
                    """
                    INSERT INTO diary_entries
                        (id, day, stage, mood, activity, anchors_json, content,
                         source, created_at)
                    VALUES (:id, :day, '—', '—', '—', '[]', '旧的', :source, :ts)
                    """
                ),
                {"id": day, "day": day, "source": source, "ts": day + "T20:00:00+00:00"},
            )
        await conn.execute(
            text("DELETE FROM schema_migrations WHERE id = :id"),
            {"id": DIARY_SOURCE_KIND_MIGRATION_ID},
        )
    applied = await apply_migrations(engine)
    assert DIARY_SOURCE_KIND_MIGRATION_ID in applied
    record = await store.entry_for("2026-10-20")
    written = await store.entry_for("2026-10-21")
    assert record is not None and record["source_kind"] == DIARY_KIND_RECORD
    assert written is not None and written["source_kind"] == DIARY_KIND_WRITTEN
    await dispose_engine(engine)


async def test_the_record_page_declares_its_kind(tmp_path) -> None:
    engine = await create_engine(tmp_path / "diary.db")
    await apply_migrations(engine)
    day = LifeDayStore(engine)
    await day.ensure_schema()
    store = DiaryStore(engine)
    await store.ensure_schema()
    now = datetime(2026, 10, 26, 20, 0, tzinfo=UTC)
    await day.append(kind="step_completed", summary="换盆", origin="user", at=now)
    entry = await DiaryWriter(store, None, life_day=day).maybe_write(now)
    assert entry is not None
    assert entry["source_kind"] == DIARY_KIND_RECORD
    await dispose_engine(engine)


def test_the_card_reads_the_kind_not_the_free_text() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    card = (root / "shell" / "src" / "components" / "DiaryCard.vue").read_text(encoding="utf-8")
    assert "today.source_kind === DIARY_KIND_RECORD" in card
    assert "today.source ===" not in card, (
        "comparing the free-text source is exactly the convention this slice replaced"
    )