# G7：直播情节的驱动。分段边界与显著事件在真实心跳形状下写进经历表。
# 用真实数据库、真实 EpisodeStore、真实观众池（默认单调时钟）与 FakeClock
# 驱动的节目单：节目单的墙钟与池的单调轴各走各的，驱动不许混用。

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import text

from sora.application.live_story import LiveStory
from sora.application.live_story_driver import LiveStoryDriver
from sora.application.programme import ProgrammeRunner
from sora.cognition.episode import EpisodeStore
from sora.cognition.store import CognitionStore
from sora.gateway.audience import AudiencePool
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "core" / "src" / "sora" / "app.py"


@pytest.fixture()
async def rig(tmp_path: Path):
    db = await create_engine(tmp_path / "story.db")
    await apply_migrations(db)
    clock = FakeClock(datetime(2026, 11, 16, 12, 0, tzinfo=UTC))
    programme = ProgrammeRunner(clock=clock)
    pool = AudiencePool()
    story = LiveStory(EpisodeStore(db), CognitionStore(db), enabled=True)
    driver = LiveStoryDriver(programme, pool, story)
    yield {
        "db": db,
        "clock": clock,
        "programme": programme,
        "pool": pool,
        "story": story,
        "driver": driver,
    }
    await dispose_engine(db)


def _raid(pool: AudiencePool, *, sender: str = "raider") -> None:
    pool.ingest(
        platform="twitch", room="s", sender=sender, text="带着一群人来了", event="raid"
    )


async def _episodes(rig) -> list[dict]:
    return await rig["story"]._episodes.list_open(limit=50)


async def test_entering_a_segment_writes_an_episode_with_evidence(rig) -> None:
    result = await rig["driver"].step(now=rig["clock"].now())
    assert result["written"] == ["segment"]
    rows = await _episodes(rig)
    assert len(rows) == 1
    assert "第 1 轮" in rows[0]["title"]
    async with rig["db"].connect() as conn:
        evidence = (
            await conn.execute(
                text("SELECT COUNT(*) FROM evidence_events WHERE source = 'live-story'")
            )
        ).scalar_one()
        links = (
            await conn.execute(text("SELECT COUNT(*) FROM episode_evidence"))
        ).scalar_one()
    assert evidence == 1
    assert links == 1


async def test_the_same_segment_in_the_same_cycle_is_written_once(rig) -> None:
    await rig["driver"].step(now=rig["clock"].now())
    rig["clock"].advance(minutes=1)
    again = await rig["driver"].step(now=rig["clock"].now())
    assert again["written"] == []
    assert len(await _episodes(rig)) == 1
    assert rig["story"].counters["skipped"] == 1


async def test_the_next_cycle_writes_a_new_episode(rig) -> None:
    await rig["driver"].step(now=rig["clock"].now())
    rig["clock"].advance(minutes=141)
    result = await rig["driver"].step(now=rig["clock"].now())
    assert result["written"] == ["segment"]
    rows = await _episodes(rig)
    assert len(rows) == 2
    assert any("第 2 轮" in row["title"] for row in rows)


async def test_a_raid_in_the_pool_becomes_an_episode(rig) -> None:
    _raid(rig["pool"])
    result = await rig["driver"].step(now=rig["clock"].now())
    assert result["written"] == ["segment", "raid"]
    rows = await _episodes(rig)
    raid_rows = [row for row in rows if "收到 raid" in row["title"]]
    assert len(raid_rows) == 1
    assert raid_rows[0]["subjective_summary"] == "raid"


async def test_the_same_raid_is_not_recorded_twice(rig) -> None:
    _raid(rig["pool"])
    await rig["driver"].step(now=rig["clock"].now())
    rig["clock"].advance(minutes=1)
    again = await rig["driver"].step(now=rig["clock"].now())
    assert again["written"] == []
    rows = await _episodes(rig)
    assert len([row for row in rows if "收到 raid" in row["title"]]) == 1


async def test_a_second_raid_in_the_same_cycle_is_one_episode(rig) -> None:
    _raid(rig["pool"], sender="raider-1")
    await rig["driver"].step(now=rig["clock"].now())
    _raid(rig["pool"], sender="raider-2")
    rig["clock"].advance(seconds=1)
    await rig["driver"].step(now=rig["clock"].now())
    rows = await _episodes(rig)
    assert len([row for row in rows if "收到 raid" in row["title"]]) == 1


async def test_a_non_notable_event_is_not_recorded(rig) -> None:
    rig["pool"].ingest(
        platform="twitch", room="s", sender="fan", text="订阅了", event="subscription"
    )
    result = await rig["driver"].step(now=rig["clock"].now())
    assert result["written"] == ["segment"]
    rows = await _episodes(rig)
    assert all("收到 raid" not in row["title"] for row in rows)


async def test_a_disabled_story_writes_nothing(tmp_path: Path) -> None:
    db = await create_engine(tmp_path / "off.db")
    await apply_migrations(db)
    clock = FakeClock(datetime(2026, 11, 16, 12, 0, tzinfo=UTC))
    pool = AudiencePool()
    story = LiveStory(EpisodeStore(db), CognitionStore(db), enabled=False)
    driver = LiveStoryDriver(ProgrammeRunner(clock=clock), pool, story)
    _raid(pool)
    result = await driver.step(now=clock.now())
    assert result["written"] == []
    assert await story._episodes.list_open(limit=10) == []
    await dispose_engine(db)


def test_the_producer_is_registered_with_its_dependency() -> None:
    source = APP.read_text(encoding="utf-8")
    assert 'producer_id="live_story"' in source, (
        "心跳经登记表解析生产者：漏登记 = 情节永远不写，而外面看不出来"
    )
    assert 'requires=("live_story_driver",)' in source
    assert "live_story_driver.step(now=now)" in source
    assert "LiveStoryDriver(programme, gateway.audience, live_story)" in source
