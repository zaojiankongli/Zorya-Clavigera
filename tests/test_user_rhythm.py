# 学习式作息（Persisto Mate/Gatebox 借题）：从真实交互时间戳学活跃相位。
#
# 全部测试用真实 SQLite 与真实 ConversationStore；时区用固定 +08 注入，
# 与机器所在时区无关。休息谷是最长连续安静段，跨午夜环形处理。

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.presence.rhythm import (
    PHASE_ACTIVE,
    PHASE_UNKNOWN,
    PHASE_VALLEY,
    WINDOW_DAYS,
    UserRhythm,
    _longest_valley,
    consolidation_due,
)
from sora.store import apply_migrations, create_engine, dispose_engine

_ZONE = timezone(timedelta(hours=8))


class _FixedLocal:
    def to_local(self, moment: datetime) -> datetime:
        return moment.astimezone(_ZONE).replace(tzinfo=None)

    def to_instant(self, naive: datetime) -> datetime:
        return naive.replace(tzinfo=_ZONE)


class _Clock:
    def __init__(self, now: datetime) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now


NOW = datetime(2026, 10, 22, 4, 0, tzinfo=UTC)  # 本地 +08 的 12:00


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "rhythm.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    await store.ensure_schema()
    cid = await store.create_conversation(title="对话")
    rhythm = UserRhythm(engine, clock=_Clock(NOW), local_clock=_FixedLocal())
    yield engine, store, cid, rhythm
    await dispose_engine(engine)


async def _say(store, engine, cid, local_hour: int, *, day_offset: int = 0) -> None:
    local = (NOW.astimezone(_ZONE) + timedelta(days=day_offset)).replace(
        hour=local_hour, minute=0, second=0, microsecond=0
    )
    mid = await store.insert_message(
        conversation_id=cid, role="user", content="嗯", status="complete"
    )
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE messages SET created_at = :ts WHERE id = :id"),
            {"ts": local.astimezone(UTC).isoformat(), "id": mid},
        )


async def _learn_days(store, engine, cid, hours=(9, 12, 15, 18, 21), days=6) -> None:
    for day in range(days):
        for hour in hours:
            await _say(store, engine, cid, hour, day_offset=-day)


async def test_insufficient_data_claims_nothing(rig) -> None:
    engine, store, cid, rhythm = rig
    await _say(store, engine, cid, 10)
    profile = await rhythm.profile()
    assert profile.sufficient is False
    assert await rhythm.phase() == PHASE_UNKNOWN


async def test_the_learned_valley_is_the_longest_quiet_stretch(rig) -> None:
    engine, store, cid, rhythm = rig
    await _learn_days(store, engine, cid)
    profile = await rhythm.profile()
    assert profile.sufficient is True
    assert profile.total_messages == 30
    assert profile.active_days == 6
    # 活跃小时 9/12/15/18/21；最长安静段 22 → 次日 9。
    assert (profile.valley_start, profile.valley_end) == (22, 9)
    assert profile.contains_hour(2) is True
    assert profile.contains_hour(23) is True
    assert profile.contains_hour(12) is False


async def test_phase_follows_the_local_hour(rig) -> None:
    engine, store, cid, rhythm = rig
    await _learn_days(store, engine, cid)
    assert await rhythm.phase() == PHASE_ACTIVE  # 本地 12:00
    night = UserRhythm(
        engine,
        clock=_Clock(datetime(2026, 10, 22, 18, 0, tzinfo=UTC)),  # 本地 02:00
        local_clock=_FixedLocal(),
    )
    assert await night.phase() == PHASE_VALLEY


async def test_uniform_activity_has_no_valley(rig) -> None:
    engine, store, cid, rhythm = rig
    await _learn_days(store, engine, cid, hours=tuple(range(24)), days=6)
    profile = await rhythm.profile()
    assert profile.sufficient is True
    assert profile.valley_start is None
    assert await rhythm.phase() == PHASE_ACTIVE


async def test_messages_older_than_the_window_do_not_teach(rig) -> None:
    engine, store, cid, rhythm = rig
    await _learn_days(store, engine, cid, days=6)
    # 窗口外的消息：即使很多，也不参与学习。
    for hour in (9, 12, 15, 18, 21):
        await _say(store, engine, cid, hour, day_offset=-(WINDOW_DAYS + 1))
    profile = await rhythm.profile()
    assert profile.total_messages == 30


def test_consolidation_runs_once_per_day_in_the_valley() -> None:
    assert consolidation_due(PHASE_VALLEY, None, "2026-10-22") is True
    assert consolidation_due(PHASE_VALLEY, "2026-10-21", "2026-10-22") is True
    assert consolidation_due(PHASE_VALLEY, "2026-10-22", "2026-10-22") is False
    assert consolidation_due(PHASE_ACTIVE, None, "2026-10-22") is False
    assert consolidation_due(PHASE_UNKNOWN, None, "2026-10-22") is False


def test_longest_valley_needs_contrast_and_length() -> None:
    assert _longest_valley([True] * 24) is None
    assert _longest_valley([False] * 24) is None
    assert _longest_valley([True, True, True] + [False] * 21) is None  # 不足 4 小时
    assert _longest_valley([True] * 5 + [False] * 19) == (0, 5)
    # 跨午夜：23/0/1/2 安静。
    valley = [False] * 24
    for hour in (23, 0, 1, 2):
        valley[hour] = True
    assert _longest_valley(valley) == (23, 3)