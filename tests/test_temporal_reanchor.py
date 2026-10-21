"""「每天九点」要跟着人走（P-86）。

temporal-rituals §5 第 3 步：「**重算虚拟作息、energy 和日历**」；§8：仪式是**双方认可、可重复**的
共同活动 ✓。承接 P-85（docs/compose/spec/ritual-local-hour-20260721.md ✓）：那个片把
**下一个时刻 = 同一个当地钟点，再往后一个周期** ✓ 做出来了 ✓。

这一片之前**那个链还是锚在旧时区的钟点上** ✓——人在 UTC+08 定下「每天九点」 ✓，飞到 UTC-05 之后，
**下一次落在当地二十点** ✓：**九点的承诺变成了二十点的承诺** ✓，而**没有人被问过** ✓
（卡上写的是当地钟点 ✓，所以它只是**不再是九点**了 ✓）。

这一片：**承诺写在 stamp 里** ✓（stamp 带着写下它时那个时区的偏移 ✓），**下一个时刻按承诺算** ✓，
**落在人现在所在的时区** ✓；另外给了一个**公开的重新锚定** ✓（`reanchor_pending` ✓）。

本文件钉住：

- **承诺跟着人走** ✓（换时区之后，下一次仍是**新时区的九点** ✓，**不是二十点** ✓）；
- **开着的那一次被重新锚定** ✓（`reanchor_pending` ✓，并报出 from/to ✓）；
- **没换时区就什么也不动** ✓（空列表 ✓，stamp **一个字节都不变** ✓）；
- **链仍然不会落在过去** ✓（换时区之后也是 ✓）；
- **「每周」还是七天** ✓、**还是同一个钟点** ✓；
- **naive 的 first_at 按当地墙钟读** ✓（**不是 UTC** ✓）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest_asyncio

from sora.ports.clock import FakeClock
from sora.presence.temporal import TemporalRitualStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "reanchor.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


class _MovableZone:
    """A zone whose base offset can be moved: the person flies."""

    def __init__(self, base_hours: int = 8) -> None:
        self._base = timedelta(hours=base_hours)

    def move_to(self, base_hours: int) -> None:
        """The machine's zone changes under the person's feet."""
        self._base = timedelta(hours=base_hours)

    def to_local(self, moment: datetime) -> datetime:
        """An instant as a naive local wall time.

        Model the machine's own `astimezone()`: the moment is converted to
        UTC FIRST, and only then is the zone offset applied. A shortcut that
        adds the offset to the moment's own wall reading is only right while
        every stamp is UTC-tagged -- and a stamp that carries the local
        offset is the whole point of this slice.
        """
        utc = moment.astimezone(UTC)
        for shift in (timedelta(0), timedelta(days=1), timedelta(days=-1)):
            probe = utc + shift
            candidate = (probe + self._base).replace(tzinfo=None)
            if self.to_instant(candidate) == utc:
                return candidate
        return (utc + self._base).replace(tzinfo=None)

    def to_instant(self, naive: datetime) -> datetime:
        """A naive local wall time as an instant."""
        return (naive - self._base).replace(tzinfo=UTC)


async def test_the_promise_follows_the_person(engine) -> None:
    """Flying to another zone must not move the nine o'clock."""
    zone = _MovableZone(base_hours=8)  # UTC+08, where the promise is made
    clock = FakeClock(datetime(2026, 10, 24, 1, 0, tzinfo=UTC))  # 09:00 there
    store = TemporalRitualStore(engine, clock=clock, local_clock=zone)
    promise = zone.to_instant(datetime(2026, 10, 24, 9, 0))
    ritual = await store.create_ritual(title="早安", first_at=promise.isoformat())

    # The stamp carries the zone the promise was made in: that is where the
    # promise lives.
    stored = datetime.fromisoformat(ritual["scheduled_for"])
    assert stored.utcoffset() == timedelta(hours=8), "the stamp lost the local offset"
    assert zone.to_local(stored).hour == 9

    # The person flies: the machine's zone is now UTC-05.
    zone.move_to(-5)
    await store.confirm_occurrence(ritual["occurrence_id"])
    overview = await store.ritual_overview()
    nxt = datetime.fromisoformat(overview[0]["scheduled_for"])
    assert zone.to_local(nxt).hour == 9, "the promise moved with the person"

    # What the OLD code would have done: read the anchor instant in the NEW
    # zone and carry THAT hour forward -- twenty o'clock.
    old = zone.to_instant(zone.to_local(promise) + timedelta(days=1))
    assert zone.to_local(old).hour == 20, "the old behaviour was 20:00"
    assert zone.to_local(nxt).hour != zone.to_local(old).hour


async def test_the_open_occurrence_is_re_anchored(engine) -> None:
    """The one still ahead of you moves to the promised hour, where you are."""
    zone = _MovableZone(base_hours=8)
    clock = FakeClock(datetime(2026, 10, 24, 1, 0, tzinfo=UTC))
    store = TemporalRitualStore(engine, clock=clock, local_clock=zone)
    promise = zone.to_instant(datetime(2026, 10, 24, 9, 0))
    ritual = await store.create_ritual(title="早安", first_at=promise.isoformat())
    before = ritual["scheduled_for"]

    zone.move_to(-5)
    moved = await store.reanchor_pending()
    assert len(moved) == 1, "the open occurrence moved"
    assert moved[0]["ritual_id"] == ritual["ritual_id"]
    assert moved[0]["occurrence_id"] == ritual["occurrence_id"]
    assert moved[0]["from"] == before

    overview = await store.ritual_overview()
    after = overview[0]["scheduled_for"]
    assert after == moved[0]["to"]
    assert zone.to_local(datetime.fromisoformat(after)).hour == 9, "the promise hour"
    assert datetime.fromisoformat(after) != datetime.fromisoformat(before)


async def test_re_anchoring_without_a_change_moves_nothing(engine) -> None:
    """Same zone: the open occurrence stays exactly where it was."""
    zone = _MovableZone(base_hours=8)
    clock = FakeClock(datetime(2026, 10, 24, 1, 0, tzinfo=UTC))
    store = TemporalRitualStore(engine, clock=clock, local_clock=zone)
    promise = zone.to_instant(datetime(2026, 10, 24, 9, 0))
    ritual = await store.create_ritual(title="早安", first_at=promise.isoformat())
    before = ritual["scheduled_for"]

    assert await store.reanchor_pending() == [], "nothing moved, so nothing was written"
    overview = await store.ritual_overview()
    assert overview[0]["scheduled_for"] == before, "the stamp is byte-identical"


async def test_the_chain_still_never_lands_in_the_past(engine) -> None:
    """The app was away for days across a zone change: the next one is ahead."""
    zone = _MovableZone(base_hours=8)
    clock = FakeClock(datetime(2026, 10, 20, 1, 0, tzinfo=UTC))
    store = TemporalRitualStore(engine, clock=clock, local_clock=zone)
    promise = zone.to_instant(datetime(2026, 10, 20, 9, 0))
    ritual = await store.create_ritual(title="早安", first_at=promise.isoformat())

    zone.move_to(-5)
    clock.advance(days=9, hours=11)  # the app was away for days
    await store.confirm_occurrence(ritual["occurrence_id"])
    overview = await store.ritual_overview()
    nxt = datetime.fromisoformat(overview[0]["scheduled_for"])
    assert nxt > clock.now(), "the chain landed in the past"
    assert zone.to_local(nxt).hour == 9, "and the hour is still the promise"


async def test_the_weekly_cadence_keeps_seven_days_and_the_hour(engine) -> None:
    """「每周复盘」 is still seven days later, at the same promised hour."""
    zone = _MovableZone(base_hours=8)
    clock = FakeClock(datetime(2026, 10, 20, 1, 0, tzinfo=UTC))
    store = TemporalRitualStore(engine, clock=clock, local_clock=zone)
    promise = zone.to_instant(datetime(2026, 10, 20, 9, 0))
    ritual = await store.create_ritual(
        title="每周复盘", schedule_hint="weekly", first_at=promise.isoformat()
    )

    zone.move_to(-5)
    await store.confirm_occurrence(ritual["occurrence_id"])
    overview = await store.ritual_overview()
    nxt = datetime.fromisoformat(overview[0]["scheduled_for"])
    local = zone.to_local(nxt)
    assert local.hour == 9, "the promised hour"
    assert local.date() == date(2026, 10, 27), "seven days, not one"

    # The OLD code would have read the anchor in the new zone: six days
    # later, at twenty o'clock.
    old = zone.to_instant(zone.to_local(promise) + timedelta(days=7))
    assert zone.to_local(old).hour == 20
    assert zone.to_local(old).date() == date(2026, 10, 26)


async def test_a_naive_first_at_is_a_local_wall_clock(engine) -> None:
    """「2026-10-24T09:00」 means nine o'clock HERE, not nine o'clock UTC."""
    zone = _MovableZone(base_hours=8)
    clock = FakeClock(datetime(2026, 10, 20, 1, 0, tzinfo=UTC))
    store = TemporalRitualStore(engine, clock=clock, local_clock=zone)
    ritual = await store.create_ritual(title="早安", first_at="2026-10-24T09:00")

    stamp = datetime.fromisoformat(ritual["scheduled_for"])
    assert zone.to_local(stamp).hour == 9, "the hour was read as UTC"
    assert stamp.utcoffset() == timedelta(hours=8), "the stamp carries the local offset"
    assert stamp.astimezone(UTC) == datetime(2026, 10, 24, 1, 0, tzinfo=UTC), (
        "09:00 local is 01:00 UTC"
    )
    assert stamp.astimezone(UTC) != datetime(2026, 10, 24, 9, 0, tzinfo=UTC), (
        "and not 09:00 UTC"
    )


async def test_re_anchoring_with_no_rituals_moves_nothing(engine) -> None:
    """Nothing to re-anchor is not an error."""
    zone = _MovableZone(base_hours=8)
    clock = FakeClock(datetime(2026, 10, 24, 1, 0, tzinfo=UTC))
    store = TemporalRitualStore(engine, clock=clock, local_clock=zone)

    assert await store.reanchor_pending() == []
