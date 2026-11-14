# 主动回响生产者（市场调研 §3.5，Replika 形态）：
# 很久以前开始、至今没有聊完的话题变成主动消息候选。
# 全部用真实 store 写入 SQLite，无 mock。

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.application.life import InitiativeStore
from sora.application.life_loop import (
    MEMORY_ECHO_KIND,
    run_memory_echo_producer,
)
from sora.cognition.episode import EpisodeStore
from sora.cognition.store import CognitionStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def cog(engine: AsyncEngine):
    return CognitionStore(engine)


@pytest_asyncio.fixture
async def episodes(engine: AsyncEngine):
    return EpisodeStore(engine)


@pytest_asyncio.fixture
async def initiatives(engine: AsyncEngine):
    return InitiativeStore(engine)


async def _make_episode(
    cog: CognitionStore, episodes: EpisodeStore, *, title: str = "学吉他的计划"
) -> tuple[dict, str]:
    # 真实证据加真实经历；返回经历行与证据 id。
    evidence_id = await cog.append_evidence(
        content="想学吉他，先练爬格子", source="test"
    )
    episode = await episodes.create_episode(
        title=title, evidence_refs=[f"evidence:{evidence_id}"]
    )
    return episode, evidence_id


def _aged_now() -> datetime:
    # 经历刚刚创建，把生产者的 now 拨到 30 天后，经历就满足 14 天门槛。
    return datetime.now(UTC) + timedelta(days=30)


async def test_old_open_episode_proposes_candidate(
    cog: CognitionStore, episodes: EpisodeStore, initiatives: InitiativeStore
) -> None:
    episode, evidence_id = await _make_episode(cog, episodes)
    now = _aged_now()
    report = await run_memory_echo_producer(
        now=now, initiatives=initiatives, episodes=episodes
    )
    assert report.proposed == 1
    assert report.kinds == (MEMORY_ECHO_KIND,)
    candidate = report.candidates[0]
    assert candidate["kind"] == MEMORY_ECHO_KIND
    assert candidate["reason"] == f"很久没聊完的话题：{episode['title'][:40]}"
    assert candidate["source_evidence_id"] == evidence_id
    assert candidate["expires_at"] == (now + timedelta(days=7)).isoformat()
    # 候选行与数据库里的 payload 一致。
    payloads = await initiatives.candidate_payloads(MEMORY_ECHO_KIND)
    assert payloads == [
        {
            "episode_id": episode["episode_id"],
            "title": episode["title"],
            "started_at": episode["started_at"],
        }
    ]


async def test_young_episode_is_not_proposed(
    cog: CognitionStore, episodes: EpisodeStore, initiatives: InitiativeStore
) -> None:
    await _make_episode(cog, episodes)
    report = await run_memory_echo_producer(
        now=datetime.now(UTC), initiatives=initiatives, episodes=episodes
    )
    assert report.proposed == 0
    assert report.candidates == ()


async def test_exact_min_age_boundary_is_not_yet_old(
    cog: CognitionStore, episodes: EpisodeStore, initiatives: InitiativeStore
) -> None:
    # started_at 恰好等于 now - min_age 时还不算「早于」；多一秒才提出。
    episode, _ = await _make_episode(cog, episodes)
    started = datetime.fromisoformat(episode["started_at"])
    at_boundary = await run_memory_echo_producer(
        now=started + timedelta(days=14), initiatives=initiatives, episodes=episodes
    )
    assert at_boundary.proposed == 0
    past_boundary = await run_memory_echo_producer(
        now=started + timedelta(days=14, seconds=1),
        initiatives=initiatives,
        episodes=episodes,
    )
    assert past_boundary.proposed == 1


async def test_closed_episode_is_not_proposed(
    cog: CognitionStore, episodes: EpisodeStore, initiatives: InitiativeStore
) -> None:
    episode, _ = await _make_episode(cog, episodes)
    await episodes.close_episode(episode_id=episode["episode_id"])
    report = await run_memory_echo_producer(
        now=_aged_now(), initiatives=initiatives, episodes=episodes
    )
    assert report.proposed == 0


async def test_same_episode_is_not_proposed_twice(
    cog: CognitionStore, episodes: EpisodeStore, initiatives: InitiativeStore
) -> None:
    await _make_episode(cog, episodes)
    now = _aged_now()
    first = await run_memory_echo_producer(
        now=now, initiatives=initiatives, episodes=episodes
    )
    assert first.proposed == 1
    second = await run_memory_echo_producer(
        now=now, initiatives=initiatives, episodes=episodes
    )
    assert second.proposed == 0
    assert second.skipped_existing == 1


async def test_episode_without_evidence_is_skipped(
    episodes: EpisodeStore, initiatives: InitiativeStore
) -> None:
    # validate_refs 允许空引用列表，这样的经历没有谱系可携带。
    await episodes.create_episode(title="没有证据的话题", evidence_refs=[])
    report = await run_memory_echo_producer(
        now=_aged_now(), initiatives=initiatives, episodes=episodes
    )
    assert report.proposed == 0
    assert report.skipped_no_source == 1


async def test_candidate_carries_earliest_evidence_lineage(
    cog: CognitionStore, episodes: EpisodeStore, initiatives: InitiativeStore
) -> None:
    # 续聊追加第二条证据后，谱系仍指向最早记录的那条证据。
    episode, first_evidence = await _make_episode(cog, episodes)
    second_evidence = await cog.append_evidence(
        content="爬格子练到第五天了", source="test"
    )
    await episodes.continue_episode(
        episode_id=episode["episode_id"],
        evidence_refs=[f"evidence:{second_evidence}"],
    )
    report = await run_memory_echo_producer(
        now=_aged_now(), initiatives=initiatives, episodes=episodes
    )
    assert report.proposed == 1
    assert report.candidates[0]["source_evidence_id"] == first_evidence