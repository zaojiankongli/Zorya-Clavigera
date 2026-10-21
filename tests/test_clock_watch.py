"""机器换了时区或钟，人不能被算成离开（P-87）。

temporal-rituals §5 恢复流程：

    1. 计算 operational gap
    2. **检测系统时间/时区变化**
    3. **重算虚拟作息、energy 和日历**
    ...

§13 的失败模式之一：「**时区变化被记成长期缺席**」；§15 的验收：「**时区切换不会误判用户离开**」。

这一片之前**没有人检测过这件事** ✓——换一次时区之后，那个链**还锚在旧时区的钟点上** ✓，
日历的「今天」**按旧时区归档** ✓，而这一切**卡上看不出来** ✓。

本文件钉住：

- **第一次读数没有可比的对象** ✓（所以第一次启动**不是**一次变化 ✓），但**读数被存下来了** ✓；
- **换了一次时区** ✓（跨重启也认得 ✓——因为那个偏移量与时区名**活得比进程久** ✓）；
- **夏令时不是换时区** ✓（同一个时区、只是偏移变了 ✓——它**不触发重算** ✓）；
- **钟自己跳了** ✓（进程还在时**用单调钟**认得 ✓；**跨重启认不得** ✓——这是**机器的性质**，
  不是这里的漏洞 ✓，**写下来而不是糊过去** ✓）；
- **时区变化不会把缺席算长** ✓（缺席是**按 UTC** 量的 ✓）；
- **重算**：仪式链**重新锚定** ✓、日历的「今天」**重新归档** ✓、作息与 energy **按新时区读** ✓；
- **energy 的「今天」** 跟的是**当地那一天** ✓（修掉了**拿本地偏移和 UTC 戳当字符串比**的洞 ✓）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.clock_recovery import ClockRecovery
from sora.ports.clock import FakeClock
from sora.presence.clock_watch import (
    CHANGE_CLOCK,
    CHANGE_DST,
    CHANGE_ZONE,
    ClockWatch,
    ZoneFacts,
)
from sora.presence.companion_life import CompanionLifeStore
from sora.presence.energy import EnergyStore
from sora.presence.life_day import LifeDayStore
from sora.presence.temporal import TemporalRitualStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "clock-watch.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


class _MovableZone:
    """A machine zone that can be moved (the person flying somewhere else).

    One object plays all three roles the production code has: the zone FACTS
    (what the clock watch reads), and the two CONVERSIONS (what the calendar
    and the load read use). A test that moves the zone moves it everywhere at
    once -- otherwise the pieces would disagree about where the person is.
    """

    def __init__(self, *, hours: int = 8, identity: str = "Test/Zone") -> None:
        self._hours = hours
        self._identity = identity

    def move_to(self, *, hours: int, identity: str) -> None:
        """The machine's timezone changed."""

        self._hours = hours
        self._identity = identity

    @property
    def offset(self) -> timedelta:
        return timedelta(hours=self._hours)

    def facts(self, moment: datetime) -> ZoneFacts:
        return ZoneFacts(
            offset_seconds=int(self.offset.total_seconds()),
            identity=self._identity,
        )

    def to_local(self, moment: datetime) -> datetime:
        """An instant as a naive local wall time.

        The input is converted to UTC first, the way the production
        ``LocalClock`` does it (``moment.astimezone()``): adding the offset to
        the moment's own wall reading is only right for a UTC-tagged input,
        and the ritual stamps carry the local offset on purpose.
        """

        return (moment.astimezone(UTC) + self.offset).replace(tzinfo=None)

    def to_instant(self, naive: datetime) -> datetime:
        """A naive local wall time as an instant, in this machine's zone.

        The production ``LocalClock.to_instant`` hands back an aware datetime
        in the machine's OWN zone (``naive.astimezone()``), and the local
        wall clock is read off that datetime's hour -- so the double does the
        same. A double that hands back UTC would make every local hour read
        as the UTC one.
        """

        return naive.replace(tzinfo=timezone(self.offset))

    def local(self, moment: datetime) -> datetime:
        """An instant as an aware local datetime."""

        return self.to_instant(self.to_local(moment))


class _Monotonic:
    """A monotonic clock the test moves by hand."""

    def __init__(self, start: float = 1000.0) -> None:
        self._value = start

    def __call__(self) -> float:
        return self._value

    def advance(self, seconds: float) -> None:
        self._value += seconds


async def test_the_first_reading_has_nothing_to_compare_with(engine) -> None:
    """第一次启动**不是**一次变化 ✓——但读数**得存下来** ✓，不然下次启动认不得 ✓。"""

    zone = _MovableZone()
    clock = FakeClock(datetime(2026, 10, 24, 1, 0, tzinfo=UTC))
    watch = ClockWatch(engine, clock=clock, zone=zone)
    assert await watch.detect() == []
    # The reading is on disk now: a NEW process can compare against it.
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT value FROM app_meta WHERE key = 'clock_observation'")
            )
        ).first()
    assert row is not None, "the observation was not stored"


async def test_a_zone_change_is_detected_across_a_restart(engine) -> None:
    """换了一次时区 ✓——**跨重启也认得** ✓（偏移量与时区名**活得比进程久** ✓）。"""

    zone = _MovableZone(hours=8, identity="Asia/Shanghai")
    first = ClockWatch(
        engine,
        clock=FakeClock(datetime(2026, 10, 24, 1, 0, tzinfo=UTC)),
        zone=zone,
    )
    assert await first.detect() == []
    # The app is closed; the person flies somewhere else.
    zone.move_to(hours=-5, identity="America/New_York")
    second = ClockWatch(
        engine,
        clock=FakeClock(datetime(2026, 10, 24, 14, 0, tzinfo=UTC)),
        zone=zone,
    )
    changes = await second.detect()
    assert [c.kind for c in changes] == [CHANGE_ZONE]
    assert changes[0].before.zone.identity == "Asia/Shanghai"
    assert changes[0].after.zone.identity == "America/New_York"
    assert changes[0].before.zone.offset_seconds == 8 * 3600
    assert changes[0].after.zone.offset_seconds == -5 * 3600


async def test_daylight_saving_is_not_a_zone_change(engine) -> None:
    """夏令时**不是**换时区 ✓——同一个时区、只是偏移变了 ✓。"""

    zone = _MovableZone(hours=8, identity="Europe/Berlin")
    clock = FakeClock(datetime(2026, 10, 24, 1, 0, tzinfo=UTC))
    watch = ClockWatch(engine, clock=clock, zone=zone)
    assert await watch.detect() == []
    zone.move_to(hours=9, identity="Europe/Berlin")  # the clocks went forward
    changes = await watch.detect()
    assert [c.kind for c in changes] == [CHANGE_DST]


async def test_a_clock_jump_is_seen_while_the_process_runs(engine) -> None:
    """钟自己跳了 ✓——单调钟**认得** ✓（进程还在的时候 ✓）。"""

    zone = _MovableZone()
    clock = FakeClock(datetime(2026, 10, 24, 1, 0, tzinfo=UTC))
    mono = _Monotonic()
    watch = ClockWatch(engine, clock=clock, zone=zone, monotonic=mono)
    assert await watch.detect() == []
    mono.advance(10.0)  # ten seconds of real time
    clock.advance(hours=1)  # and somebody set the clock an hour ahead
    changes = await watch.detect()
    assert [c.kind for c in changes] == [CHANGE_CLOCK]
    # The wall clock moved 3600s while only 10s of real time passed.
    assert changes[0].drift_seconds == pytest.approx(3590.0, abs=0.5)


async def test_a_clock_jump_across_a_restart_is_not_claimed(engine) -> None:
    """**跨重启**认不出钟跳了 ✓——这是**机器的性质** ✓，不是这里瞎报 ✓。"""

    zone = _MovableZone()
    first = ClockWatch(
        engine,
        clock=FakeClock(datetime(2026, 10, 24, 1, 0, tzinfo=UTC)),
        zone=zone,
    )
    assert await first.detect() == []
    # A new process: the monotonic clock started from zero again, and the
    # stored observation has no monotonic reading to compare with.
    second = ClockWatch(
        engine,
        clock=FakeClock(datetime(2026, 10, 24, 2, 0, tzinfo=UTC)),
        zone=zone,
        monotonic=_Monotonic(start=0.0),
    )
    assert await second.detect() == [], "a restart must not be read as a clock jump"


async def test_a_zone_change_does_not_lengthen_the_absence(engine) -> None:
    """时区变化**不会**把缺席算长 ✓（§13 的失败模式 ✓、§15 的验收 ✓）。"""

    zone = _MovableZone(hours=8, identity="Asia/Shanghai")
    clock = FakeClock(datetime(2026, 10, 24, 1, 0, tzinfo=UTC))
    temporal = TemporalRitualStore(engine, clock=clock, local_clock=zone)
    await temporal.open_session()
    # Two hours later the app is closed and the person flies west.
    clock.advance(hours=2)
    await temporal.close_session()
    zone.move_to(hours=-5, identity="America/New_York")
    clock.advance(minutes=5)
    absence = await temporal.record_absence()
    assert absence is not None
    # Five minutes of real time passed. The zone moved, so the wall clock
    # moved thirteen hours -- and the gap must not read thirteen hours.
    assert absence["seconds"] == pytest.approx(300.0, abs=2.0)


async def _insert_message(engine, created_at: str) -> None:
    """One message row, stamped exactly where the test says."""

    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO messages (id, role, content, created_at) "
                "VALUES (:id, 'user', 'hi', :ts)"
            ),
            {"id": f"msg-{created_at}", "ts": created_at},
        )


async def test_the_load_read_counts_the_small_hours_of_the_local_day(engine) -> None:
    """energy 的「今天」跟的是**当地那一天** ✓。

    这一片之前那个窗口是**带本地偏移的字符串**，而消息的戳是 **UTC** ✓——两者当字符串比，
    比的是**写下来的数字**，不是**它们指的那个瞬间** ✓：当地凌晨四点的那条消息存成
    "2026-10-23T20:00:00+00:00"，而窗口的下界读作 "2026-10-24T00:00:00+08:00"，
    于是**每天凌晨那几个小时的消息全都不算数** ✓。
    """

    zone = _MovableZone(hours=8, identity="Asia/Shanghai")
    clock = FakeClock(datetime(2026, 10, 24, 4, 0, tzinfo=UTC))  # 12:00 local
    energy = EnergyStore(engine, clock=clock, local_clock=zone)
    # 04:00 local on the 24th.
    await _insert_message(engine, "2026-10-23T20:00:00.000000+00:00")
    # 04:00 local on the 23rd -- the day before.
    await _insert_message(engine, "2026-10-22T20:00:00.000000+00:00")
    view = await energy.load_view(now=clock.now())
    assert view["interaction_count"] == 1, "the small hours of the local day went missing"


async def test_the_calendar_is_re_filed_under_the_new_zone(engine) -> None:
    """日历的「今天」**重新归档** ✓——事实不动，**归属的那一天跟着人走** ✓。"""

    zone = _MovableZone(hours=8, identity="Asia/Shanghai")
    day = LifeDayStore(engine, local_clock=zone)
    await day.ensure_schema()
    # A fact that happened at 07:00 on the 24th, in Shanghai.
    moment = datetime(2026, 10, 23, 23, 0, tzinfo=UTC)
    await day.append(kind="step_completed", summary="我把「…」往前推了一步", at=moment)
    assert len(await day.today(moment)) == 1
    zone.move_to(hours=-5, identity="America/New_York")
    # The same instant is 18:00 on the 23rd in the new zone, so the row
    # belongs to a different day -- and until it is re-filed, 「今天」 is empty.
    assert await day.today(moment) == [], "the row is still filed under the old day"
    assert await day.recompute_days() == 1
    assert len(await day.today(moment)) == 1, "the fact was not re-filed under its day"
    # And it is the right day now.
    async with engine.connect() as conn:
        row = (await conn.execute(text("SELECT day FROM life_day_events"))).first()
    assert row is not None and row[0] == "2026-10-23"


async def test_the_recovery_re_anchors_the_chain_and_re_files_the_day(engine) -> None:
    """**重算**：仪式链**重新锚定** ✓、日历**重新归档** ✓、作息与 energy **按新时区读** ✓。"""

    zone = _MovableZone(hours=8, identity="Asia/Shanghai")
    clock = FakeClock(datetime(2026, 10, 23, 12, 0, tzinfo=UTC))
    watch = ClockWatch(engine, clock=clock, zone=zone)
    temporal = TemporalRitualStore(engine, clock=clock, local_clock=zone)
    life_day = LifeDayStore(engine, local_clock=zone)
    await life_day.ensure_schema()
    companion_life = CompanionLifeStore(engine)
    await companion_life.ensure_schema()
    energy = EnergyStore(engine, clock=clock, local_clock=zone)
    recovery = ClockRecovery(
        watch=watch,
        local_clock=zone,
        temporal=temporal,
        life_day=life_day,
        companion_life=companion_life,
        energy=energy,
    )
    # The first reading has nothing to compare with, so nothing is recomputed.
    report = await recovery.run(clock.now())
    assert report.changed is False
    assert report.reanchored == ()
    assert report.calendar_days_moved == 0
    # A promise made for nine in the morning, and a fact from that morning.
    await temporal.create_ritual(
        title="早安",
        first_at=zone.to_instant(datetime(2026, 10, 24, 9, 0)).isoformat(),
    )
    await life_day.append(
        kind="step_completed",
        summary="我把「…」往前推了一步",
        at=datetime(2026, 10, 23, 23, 0, tzinfo=UTC),
    )
    # The app is closed and the person flies somewhere else.
    zone.move_to(hours=-5, identity="America/New_York")
    clock.advance(hours=6)
    report = await recovery.run(clock.now())
    assert report.changed is True
    assert report.zone_changed is True
    assert report.calendar_days_moved == 1
    assert len(report.reanchored) == 1, "the open occurrence was not re-anchored"
    # The promise is still nine o'clock -- nine in the zone the person is in now.
    overview = await temporal.ritual_overview()
    when = datetime.fromisoformat(overview[0]["scheduled_for"])
    assert zone.to_local(when).hour == 9, f"the promise moved to {zone.to_local(when).hour}"
    # The virtual schedule and the load are read in the new zone.
    assert report.schedule_phase == "working"
    assert report.energy is not None
    assert "interaction_load" in report.energy


async def test_a_legacy_utc_stamp_is_rewritten_in_the_local_zone(engine) -> None:
    """旧行**不带本地偏移** ✓——它被**改写成当地的写法** ✓（**瞬间不动** ✓）。

    壳发过来的是 `toISOString()` ✓（**UTC** ✓），而这一片之前写下的 stamp 还是 **UTC 写法** ✓。
    一个 UTC 的 stamp 读回来是 **UTC 那个钟点** ✓——所以一个九点的承诺会被读成一点 ✓，
    **链会错一步** ✓，然后自己纠正回来 ✓。这一次启动把它**改写成当地的写法** ✓，
    于是承诺**读得出来** ✓，而且**那个瞬间一个字节都没动** ✓。
    """
    zone = _MovableZone(hours=8, identity="Asia/Shanghai")
    clock = FakeClock(datetime(2026, 10, 24, 1, 0, tzinfo=UTC))
    watch = ClockWatch(engine, clock=clock, zone=zone)
    temporal = TemporalRitualStore(engine, clock=clock, local_clock=zone)
    ritual = await temporal.create_ritual(
        title="早安",
        first_at=zone.to_instant(datetime(2026, 10, 24, 9, 0)).isoformat(),
    )
    # A row from before the rule existed: the shell sent UTC.
    legacy = "2026-10-25T01:00:00+00:00"
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE ritual_occurrences SET scheduled_for = :sf "
                "WHERE occurrence_id = :id"
            ),
            {"sf": legacy, "id": ritual["occurrence_id"]},
        )
    recovery = ClockRecovery(watch=watch, local_clock=zone, temporal=temporal)
    report = await recovery.run(clock.now())
    assert len(report.normalised) == 1, "the legacy stamp was not rewritten"
    overview = await temporal.ritual_overview()
    stored = overview[0]["scheduled_for"]
    assert stored == "2026-10-25T09:00:00+08:00", stored
    assert datetime.fromisoformat(stored) == datetime.fromisoformat(
        legacy
    ), "the instant moved"
    # And the next boot has nothing left to repair.
    again = await recovery.run(clock.now())
    assert again.normalised == (), "a healthy stamp must not be rewritten again"


async def test_a_legacy_row_keeps_the_old_reading(engine) -> None:
    """旧行**带 UTC** ✓——它按**旧的读法**读 ✓（当地那个钟点 ✓，不是 UTC 那个 ✓）。

    这一片之前写下的 stamp 还是 **UTC 写法** ✓（壳发的是 `toISOString()` ✓），
    而那个**九点的承诺**存成 "2026-10-25T01:00:00+00:00" ✓——**当地九点** ✓，**UTC 一点** ✓。
    照字面读就是 **UTC 一点** ✓，于是链会**落到当地一点** ✓——**比改之前还差** ✓。
    所以：**带 UTC 而机器不在 UTC** ✓，那就是**旧写法** ✓，按**旧读法**读 ✓
    （**当地那个墙钟** ✓，正是旧代码读的那个 ✓）。
    """
    zone = _MovableZone(hours=8, identity="Asia/Shanghai")
    clock = FakeClock(datetime(2026, 10, 24, 1, 0, tzinfo=UTC))
    temporal = TemporalRitualStore(engine, clock=clock, local_clock=zone)
    ritual = await temporal.create_ritual(
        title="早安",
        first_at=zone.to_instant(datetime(2026, 10, 24, 9, 0)).isoformat(),
    )
    # A row from before the rule existed: the shell sent UTC.
    legacy = "2026-10-25T01:00:00+00:00"
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE ritual_occurrences SET scheduled_for = :sf "
                "WHERE occurrence_id = :id"
            ),
            {"sf": legacy, "id": ritual["occurrence_id"]},
        )
    await temporal.confirm_occurrence(ritual["occurrence_id"])
    overview = await temporal.ritual_overview()
    nxt = datetime.fromisoformat(overview[0]["scheduled_for"])
    local = zone.to_local(nxt)
    assert local.hour == 9, f"the legacy promise was read as {local.hour}:00"
    assert local.day == 26, "the legacy promise landed on the wrong day"
