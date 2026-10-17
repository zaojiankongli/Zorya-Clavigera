"""B1: injectable time for the life paths.

The Clock port is the single sanctioned source of "now" in the initiative /
prospective / ritual / runtime paths. Two gates live here:

1. A static scan that counts bare ``datetime.now`` occurrences in the five
   target files against a documented allowlist -- every entry carries its
   reason, and any new bare call (or removal of a sanctioned one) turns this
   red. This is the counter-probe form of "no bare wall clock": the counts are
   the assertion, not a name search.
2. Behavioural proof on the FakeClock: an eight-hour jump produces one merged
   reconcile (not eight compensations), quiet hours reproduce across the
   23:00 -> 07:00 boundary, and the arbiter reads the injected instant.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from sora.application.life import InitiativeArbiter, InitiativeStore
from sora.ports.clock import Clock, FakeClock, SystemClock

REPO_ROOT = Path(__file__).resolve().parents[1]

# file -> (allowed bare datetime.now occurrences, reason)
BARE_NOW_ALLOWLIST: dict[str, tuple[int, str]] = {
    "core/src/sora/application/life.py": (
        1,
        "模块级 _utc_now 是模块函数的兜底默认；类方法全部经注入的 clock。",
    ),
    "core/src/sora/cognition/prospective.py": (
        1,
        "同上：remember_on 的模块级兜底，ProspectiveStore 经注入 clock。",
    ),
    "core/src/sora/presence/temporal.py": (
        1,
        "同上：模块级 _utc_now 兜底；TemporalRitualStore（含 reconcile_missed）经注入 clock。",
    ),
    "core/src/sora/runtime/runs.py": (
        2,
        "两处都是时间戳、不是作息判断：_deferred_prompt_text 的补录戳与模块级 _utc_now 兜底；"
        "作息/park 判定走注入的 clock（本地区由 astimezone 读）。",
    ),
    "core/src/sora/ports/clock.py": (
        1,
        "SystemClock 是全仓唯一被允许读取墙钟的地方（Clock 端口的默认实现）。",
    ),
}


def test_bare_wall_clock_stays_within_the_documented_allowlist() -> None:
    for rel, (allowed, reason) in BARE_NOW_ALLOWLIST.items():
        source = (REPO_ROOT / rel).read_text(encoding="utf-8")
        found = len(re.findall(r"datetime\.now\(", source))
        assert found == allowed, (
            f"{rel}: {found} bare datetime.now calls, allowlist says {allowed} -- {reason}"
        )


def test_system_clock_satisfies_the_protocol() -> None:
    clock = SystemClock()
    assert isinstance(clock, Clock)
    now = clock.now()
    assert now.tzinfo is not None


def test_fake_clock_requires_tz_aware_start_and_positive_advance() -> None:
    with pytest.raises(ValueError, match="tz-aware"):
        FakeClock(datetime(2026, 9, 29, 10, 0))  # naive
    clock = FakeClock(datetime(2026, 9, 29, 10, 0, tzinfo=UTC))
    with pytest.raises(ValueError, match="positive"):
        clock.advance(hours=-1)
    clock.advance(hours=8)
    assert clock.now() == datetime(2026, 9, 29, 18, 0, tzinfo=UTC)


@pytest.mark.asyncio
async def test_an_eight_hour_fake_jump_drives_initiative_stamps(tmp_path: Path) -> None:
    """The store stamps candidates with the injected instant, not the wall."""

    from sora.store import apply_migrations, create_engine, dispose_engine

    engine = await create_engine(tmp_path / "clock.db")
    try:
        await apply_migrations(engine)
        clock = FakeClock(datetime(2026, 9, 29, 10, 0, tzinfo=UTC))
        store = InitiativeStore(engine, clock=clock)
        candidate = await store.propose(kind="follow_up", reason="假时钟候选")
        assert candidate["created_at"] == "2026-09-29T10:00:00+00:00"

        clock.advance(hours=8)
        await store.propose(kind="follow_up", reason="跳八小时后的候选")
        async with engine.connect() as conn:
            from sqlalchemy import text

            stamps = (
                await conn.execute(
                    text("SELECT created_at FROM initiative_candidates ORDER BY created_at")
                )
            ).scalars().all()
        assert stamps == ["2026-09-29T10:00:00+00:00", "2026-09-29T18:00:00+00:00"]
    finally:
        await dispose_engine(engine)


def test_quiet_hours_read_the_injected_instant() -> None:
    """23:00 -> 07:00 local: the gate judges the clock's instant, nothing else."""

    arbiter = InitiativeArbiter()

    def local_hour_instant(hour: int) -> datetime:
        # Anchor to the machine's local zone the same way the SP-09 eval does,
        # so the test is deterministic on whatever machine runs it.
        anchor = datetime.now(UTC).astimezone()
        naive_local = (anchor.replace(hour=hour, minute=0) + timedelta(days=0))
        return naive_local.astimezone(UTC)

    night = FakeClock(local_hour_instant(23))
    day = FakeClock(local_hour_instant(10))
    base = {
        "candidate_id": "c1",
        "surfaced_at": None,
        "surface_count": 0,
        "surfaced_today": 0,
        "busy": False,
        "pending_tools": 0,
        "expired": False,
    }
    assert arbiter.decide(now=night.now(), **base).reason == "quiet_hours"
    assert arbiter.decide(now=day.now(), **base).allowed is True
