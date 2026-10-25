"""「每天九点」要保住当地那个钟点（P-85）。

temporal-rituals §5 第 3 步：「**重算虚拟作息、energy 和日历**」；§8：仪式是**双方认可、可重复**的
共同活动 ✓。

这一片之前**那个链是按 UTC 加一天的** ✓——于是「每天九点」在**夏令时**那天**漂到十点** ✓，
**换一次时区**也**漂** ✓。**一个九点的承诺**慢慢**就不是九点了** ✓，而**卡上看不出来** ✓
（P-82 之后能看见那一刻 ✓，但那时候它**已经漂了** ✓）。

这一片：**下一个时刻 = 同一个当地钟点，再往后一个周期** ✓（换算走**这台机器自己的时区规则** ✓）。

本文件钉住：

- **夏令时那天，下一次仍是当地九点** ✓（UTC 上**差 23 小时** ✓，而不是 24 ✓）；
- **换时区**也一样 ✓（同一个当地钟点 ✓）；
- **链不会落在过去** ✓（app 关了很久之后，下一次仍在将来 ✓，**当地钟点不变** ✓）。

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
    eng = await create_engine(tmp_path / "local-hour.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


class _ShiftingZone:
    """A zone whose offset moves by an hour on a fixed date (daylight saving)."""

    def __init__(self, base_hours: int = 8, switch_on: date | None = None) -> None:
        self._base = timedelta(hours=base_hours)
        self._switch = switch_on or date(2026, 10, 25)

    def _offset(self, day: date) -> timedelta:
        return self._base + (timedelta(hours=1) if day >= self._switch else timedelta(0))

    def to_local(self, moment: datetime) -> datetime:
        """An instant as a naive local wall time.

        The input is converted to UTC FIRST, the way the production
        ``LocalClock`` does it (``moment.astimezone()``). Adding the offset to
        the moment's own wall reading is only right for a UTC-tagged input,
        and P-86 started handing this double a stamp that carries the local
        offset -- which is the whole point of that slice: the promise has to
        be readable out of the stamp. A double that only models one shape of
        input proves less than it looks like it proves.
        """
        utc = moment.astimezone(UTC)
        for shift in (timedelta(0), timedelta(days=1), timedelta(days=-1)):
            probe = utc + shift
            candidate = (probe + self._offset(probe.date())).replace(tzinfo=None)
            if self.to_instant(candidate) == utc:
                return candidate
        return (utc + self._offset(utc.date())).replace(tzinfo=None)

    def to_instant(self, naive: datetime) -> datetime:
        """A naive local wall time as an instant."""
        return (naive - self._offset(naive.date())).replace(tzinfo=UTC)


async def test_the_daily_hour_survives_a_daylight_saving_change(engine) -> None:
    """「每天九点」 must still be nine after the clocks change."""
    zone = _ShiftingZone()
    # P-179: pin "now". Without a clock this test reads the REAL one, and the store
    # refuses to schedule an occurrence in the past -- so on 2026-10-25 (after 08:00
    # local, i.e. after the shifted 09:00) the next occurrence was 10-26 and this
    # assertion went red on a calendar boundary it never intended to test.
    store = TemporalRitualStore(
        engine, local_clock=zone, clock=FakeClock(zone.to_instant(datetime(2026, 10, 24, 8, 0)))
    )
    first = zone.to_instant(datetime(2026, 10, 24, 9, 0))
    ritual = await store.create_ritual(title="早安", first_at=first.isoformat())
    await store.confirm_occurrence(ritual["occurrence_id"])
    overview = await store.ritual_overview()
    nxt = datetime.fromisoformat(overview[0]["scheduled_for"])
    local = zone.to_local(nxt)
    assert local.hour == 9, f"the hour drifted to {local.hour}"
    assert local.date() == date(2026, 10, 25)
    # The UTC instants are 23 hours apart -- that is the point.
    assert nxt - first == timedelta(hours=23)


async def test_the_zone_shift_keeps_the_hour_too(engine) -> None:
    """Flying somewhere else must not move the promise either."""
    zone = _ShiftingZone(base_hours=8, switch_on=date(2026, 10, 25))
    store = TemporalRitualStore(
        engine, local_clock=zone, clock=FakeClock(zone.to_instant(datetime(2026, 10, 20, 8, 0)))
    )
    first = zone.to_instant(datetime(2026, 10, 20, 9, 0))
    ritual = await store.create_ritual(title="早安", first_at=first.isoformat())
    await store.confirm_occurrence(ritual["occurrence_id"])
    overview = await store.ritual_overview()
    nxt = datetime.fromisoformat(overview[0]["scheduled_for"])
    assert zone.to_local(nxt).hour == 9


async def test_the_chain_never_lands_in_the_past(engine) -> None:
    """The app was away for days: the next one is still ahead, same hour."""
    zone = _ShiftingZone()
    clock = FakeClock(datetime(2026, 10, 29, 12, 0, tzinfo=UTC))
    store = TemporalRitualStore(engine, clock=clock, local_clock=zone)
    old = zone.to_instant(datetime(2026, 10, 20, 9, 0))
    ritual = await store.create_ritual(title="早安", first_at=old.isoformat())
    await store.confirm_occurrence(ritual["occurrence_id"])
    overview = await store.ritual_overview()
    nxt = datetime.fromisoformat(overview[0]["scheduled_for"])
    assert nxt > clock.now(), "the chain landed in the past"
    assert zone.to_local(nxt).hour == 9, "and the hour is still the promise"
