# G7：直播情节。一场直播里发生过的事写进既有经历表，每条都带证据。
#
# 三件事在这里被钉住：走既有 episodes 表、每条都先落证据、同一件事只写一次。
# 用真实数据库与真实 EpisodeStore 驱动，不用替身。

from __future__ import annotations

from pathlib import Path

import pytest

from sora.application.live_story import MAX_EVENTS_PER_CYCLE, LiveStory
from sora.cognition.episode import EpisodeStore
from sora.cognition.store import CognitionStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest.fixture()
async def rig(tmp_path: Path):
    db = await create_engine(tmp_path / "live.db")
    await apply_migrations(db)
    yield EpisodeStore(db), CognitionStore(db)
    await dispose_engine(db)


def _story(rig, *, enabled: bool = True) -> LiveStory:
    episodes, cognition = rig
    return LiveStory(episodes, cognition, enabled=enabled)


async def test_disabled_writes_nothing(rig) -> None:
    story = _story(rig, enabled=False)
    result = await story.note_segment(
        cycle=0, segment_id="open", title="开场", goal="打招呼", now="t0"
    )
    assert result is None
    assert story.counters["written"] == 0
    episodes, _ = rig
    assert await episodes.list_open(limit=10) == []


async def test_a_segment_becomes_an_episode_with_evidence(rig) -> None:
    story = _story(rig)
    episode = await story.note_segment(
        cycle=0, segment_id="open", title="开场", goal="打招呼，说清今天要做什么", now="t0"
    )
    assert episode is not None
    assert "第 1 轮" in episode["title"]
    assert "开场" in episode["title"]
    # create_episode_on 把 summary 参数写进 subjective_summary（见它的 INSERT）。
    assert episode["subjective_summary"] == "打招呼，说清今天要做什么"
    episodes, _ = rig
    open_rows = await episodes.list_open(limit=10)
    assert any(row["episode_id"] == episode["episode_id"] for row in open_rows)


async def test_the_same_segment_is_written_once(rig) -> None:
    story = _story(rig)
    first = await story.note_segment(
        cycle=0, segment_id="open", title="开场", goal="打招呼", now="t0"
    )
    second = await story.note_segment(
        cycle=0, segment_id="open", title="开场", goal="打招呼", now="t1"
    )
    assert first is not None
    assert second is None, "同一轮同一段只写一次"
    assert story.counters["skipped"] == 1
    episodes, _ = rig
    assert len(await episodes.list_open(limit=10)) == 1


async def test_the_next_cycle_is_a_new_episode(rig) -> None:
    story = _story(rig)
    first = await story.note_segment(
        cycle=0, segment_id="open", title="开场", goal="打招呼", now="t0"
    )
    second = await story.note_segment(
        cycle=1, segment_id="open", title="开场", goal="打招呼", now="t1"
    )
    assert first is not None and second is not None
    assert "第 1 轮" in first["title"]
    assert "第 2 轮" in second["title"]


async def test_an_event_is_written_with_its_kind(rig) -> None:
    story = _story(rig)
    episode = await story.note_event(
        cycle=0, kind="raid", detail="第一次收到 raid", now="t0"
    )
    assert episode is not None
    assert "第一次收到 raid" in episode["title"]
    assert episode["subjective_summary"] == "raid"  # 正文记的是事件种类


async def test_events_in_one_cycle_are_capped(rig) -> None:
    story = _story(rig)
    written = 0
    for index in range(MAX_EVENTS_PER_CYCLE + 3):
        result = await story.note_event(
            cycle=0, kind="raid", detail=f"第 {index} 次事件", now="t0"
        )
        if result is not None:
            written += 1
    assert written == MAX_EVENTS_PER_CYCLE
    assert story.counters["skipped"] == 3


async def test_every_episode_carries_evidence(rig) -> None:
    """没有证据的经历是编出来的：写入前必须先落一条证据。"""

    from sqlalchemy import text

    story = _story(rig)
    episode = await story.note_segment(
        cycle=0, segment_id="open", title="开场", goal="打招呼", now="t0"
    )
    assert episode is not None
    episodes, cognition = rig
    # 证据行真的存在，并且来源标着 live-story。
    async with cognition._engine.connect() as conn:  # noqa: SLF001 - 断言读原始行
        row = (
            await conn.execute(
                text("SELECT source, kind FROM evidence_events WHERE source = 'live-story'")
            )
        ).mappings().first()
    assert row is not None
    assert row["kind"] == "live_event"
    # 经历与证据之间有一条链接。
    async with cognition._engine.connect() as conn:  # noqa: SLF001
        links = (
            await conn.execute(
                text("SELECT COUNT(*) FROM episode_evidence WHERE episode_id = :id"),
                {"id": episode["episode_id"]},
            )
        ).scalar_one()
    assert links == 1


async def test_a_failed_write_leaves_no_episode(rig) -> None:
    """证据写不进去时不该留下一条无主的经历。"""

    episodes, _cognition = rig

    class _BrokenCognition:
        async def append_evidence(self, **_kwargs):  # noqa: ANN003
            raise RuntimeError("evidence down")

    story = LiveStory(episodes, _BrokenCognition(), enabled=True)
    result = await story.note_segment(
        cycle=0, segment_id="open", title="开场", goal="打招呼", now="t0"
    )
    assert result is None
    assert story.counters["failed"] == 1
    assert await episodes.list_open(limit=10) == []


def test_status_reports_the_counters(rig) -> None:
    story = _story(rig)
    assert story.status() == {
        "enabled": True,
        "counters": {"written": 0, "skipped": 0, "failed": 0},
    }
