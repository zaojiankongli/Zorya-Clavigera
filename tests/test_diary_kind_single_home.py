"""「种类」只住在 `source_kind` 里（P-212）。

P-211 加了 `source_kind` 列，但记录页仍然把 `record` 写进 `source`——**同一个意思存在两处**：
改一处忘另一处，读面就会在两个字段上打架。

这一片把它收干净：**记录页的 `source` 为空**，`record` 只出现在 `source_kind` 里；
`DIARY_SOURCE_RECORD` 这个常量在 Core 与壳里都**删掉**（它现在没有读者）。
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import sora.application.diary as diary_module
from sora.application.diary import DIARY_KIND_RECORD, DIARY_KIND_WRITTEN, DiaryStore, DiaryWriter
from sora.presence.life_day import LifeDayStore
from sora.store import apply_migrations, create_engine, dispose_engine

ROOT = Path(__file__).resolve().parents[1]


async def _record_page(tmp_path):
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
    return entry, engine


async def test_a_record_keeps_the_kind_in_one_place(tmp_path) -> None:
    entry, engine = await _record_page(tmp_path)
    assert entry["source_kind"] == DIARY_KIND_RECORD
    assert entry["source"] == "", (
        "the kind must not be repeated in source -- two homes for one fact drift apart"
    )
    await dispose_engine(engine)


async def test_a_written_page_still_records_its_profile(tmp_path) -> None:
    engine = await create_engine(tmp_path / "diary.db")
    await apply_migrations(engine)
    store = DiaryStore(engine)
    await store.ensure_schema()
    entry = await store.write_once(
        content="她写的。",
        stage="—",
        mood="—",
        activity="—",
        anchors=[],
        source="offline-v1",
        now=datetime(2026, 10, 26, 20, 0, tzinfo=UTC),
    )
    assert entry is not None
    assert entry["source"] == "offline-v1"
    assert entry["source_kind"] == DIARY_KIND_WRITTEN
    await dispose_engine(engine)


def test_the_old_constant_is_gone_from_both_sides() -> None:
    assert not hasattr(diary_module, "DIARY_SOURCE_RECORD"), (
        "a constant nobody reads is a second place for the truth to live"
    )
    store = (ROOT / "shell" / "src" / "composables" / "useCompanion.ts").read_text(
        encoding="utf-8"
    )
    assert "DIARY_SOURCE_RECORD" not in store
    card = (ROOT / "shell" / "src" / "components" / "DiaryCard.vue").read_text(encoding="utf-8")
    assert "DIARY_SOURCE_RECORD" not in card


def test_no_runtime_code_compares_source_against_the_kind_word() -> None:
    """The point of P-211/P-212: `source` is not how you tell the two kinds apart.

    Migrations are the one legitimate exception: `0061` has to READ the old text to label
    history. Everything that runs after it must look at `source_kind`.
    """

    offenders: list[str] = []
    for path in list((ROOT / "core" / "src" / "sora").rglob("*.py")):
        in_migration = False
        for index, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if line.startswith("async def _apply_"):
                in_migration = True
            elif line.startswith(("async def ", "def ", "class ")):
                in_migration = False
            if in_migration:
                continue
            if "source = 'record'" in line or 'source == "record"' in line:
                offenders.append(f"{path.name}:{index}")
    assert not offenders, f"these still compare source against the kind: {offenders}"