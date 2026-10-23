"""Life schedule exceptions (life-schedule slice, 2026-10-15).

The user's words: 「上班时间是双休 早9晚6 但有时候会请假 有时候会加班
周末和节假日照常上班」. Her normal week is Mon-Fri 09:00-18:00 with weekends
off; the exceptions are recorded facts and only ever come from two sources:

* the user, through ``life.override_set`` (the card's 今天休假 / 照常上班 /
  加班 buttons), and
* her own committed plan -- a rest day where she still has unfinished
  companion-owned work, which the life-loop producer below records as
  ``workday``.

``workday`` does not replace the clock: it suppresses the weekend branch so
working / overtime / resting (and the reply hold that follows from them) are
derived as usual. ``overtime`` replaces the clock for the rest of its day and,
being a day she is around, carries no hold.

Nothing here invents a leave, and nothing runs a Provider.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.life_loop import run_schedule_exception_producer
from sora.ipc.handlers.life import life_override_set
from sora.presence.companion_life import HOLD_RESTING, CompanionLifeStore
from sora.protocol import CommandType, Envelope, EventType
from sora.store import apply_migrations, create_engine, dispose_engine

CARD = (
    Path(__file__).resolve().parents[1]
    / "shell"
    / "src"
    / "components"
    / "CompanionLifeCard.vue"
)

SATURDAY_MIDDAY = datetime(2026, 10, 17, 12, 0)
SATURDAY_NIGHT = datetime(2026, 10, 17, 3, 0)
SATURDAY_END = datetime(2026, 10, 17, 23, 59)
SUNDAY_MIDDAY = datetime(2026, 10, 18, 12, 0)
SUNDAY_LATE = datetime(2026, 10, 18, 23, 30)
SUNDAY_END = datetime(2026, 10, 18, 23, 59)
MONDAY_MIDDAY = datetime(2026, 10, 19, 12, 0)


class _StubActivity:
    """The slice of ActivityStore the producer reads, with its calls recorded."""

    def __init__(
        self,
        rows: list[dict] | None = None,
        *,
        error: BaseException | None = None,
    ) -> None:
        self.rows = [dict(row) for row in rows or []]
        self.error = error
        self.calls: list[dict] = []

    async def list_projects(
        self, limit: int = 20, *, owner: str | None = None
    ) -> list[dict]:
        self.calls.append({"limit": limit, "owner": owner})
        if self.error is not None:
            raise self.error
        return [dict(row) for row in self.rows]


class _Ctx:
    """Minimal command context: the override handler only reads companion_life."""

    def __init__(self, life: CompanionLifeStore) -> None:
        self.companion_life: CompanionLifeStore | None = life


@pytest_asyncio.fixture
async def life(tmp_path):
    engine = await create_engine(tmp_path / "life.db")
    await apply_migrations(engine)
    store = CompanionLifeStore(engine)
    await store.ensure_schema()
    try:
        yield store
    finally:
        await dispose_engine(engine)


@pytest.mark.asyncio
async def test_a_rest_day_worked_through_uses_the_clock(life):
    await life.set_override(kind="workday", until=SUNDAY_END)

    midday = await life.derive_life_state(SUNDAY_MIDDAY)
    # Sunday is a weekend, but today counts as a working day: the clock runs.
    assert midday.phase == "working"
    assert midday.summary == "今天照常上班"
    assert midday.override == "workday"
    assert midday.override_until == SUNDAY_END.isoformat()
    assert midday.hold is None

    night = await life.derive_life_state(SATURDAY_NIGHT)
    # Before the window there is still no instant reply; the message waits.
    assert (night.phase, night.summary) == ("resting", "今天照常上班")
    assert night.hold == HOLD_RESTING
    assert night.hold_until == "2026-10-17T09:00:00"


@pytest.mark.asyncio
async def test_a_weekend_without_the_exception_stays_off(life):
    midday = await life.derive_life_state(SATURDAY_MIDDAY)
    assert midday.phase == "off_duty"
    assert midday.summary == "周末，按自己的节奏来"
    assert midday.override is None
    assert midday.hold is None

    night = await life.derive_life_state(SATURDAY_NIGHT)
    assert night.phase == "off_duty"
    assert night.hold == HOLD_RESTING
    assert night.hold_until == "2026-10-17T09:00:00"


@pytest.mark.asyncio
async def test_overtime_keeps_her_around(life):
    await life.set_override(kind="overtime", until=SUNDAY_END)

    late = await life.derive_life_state(SUNDAY_LATE)
    assert late.phase == "overtime"
    assert late.summary == "今天加班，还没收工"
    assert late.override == "overtime"
    assert late.hold is None  # she is here, just late

    expired = await life.derive_life_state(MONDAY_MIDDAY)
    assert expired.phase == "working"
    assert expired.override is None


@pytest.mark.asyncio
async def test_a_midnight_start_is_honored(life):
    # Regression (2026-10-16): ``_parse_hhmm("00:00")`` is 0, and the old
    # ``or 540`` fallback treated that as "unset" -- a midnight start
    # silently became 09:00, so every fixture window of 00:00-23:59 was
    # really 09:00-23:59 and messages parked all night long.
    await life.set_workday(start="00:00", end="23:59")

    just_after_midnight = await life.derive_life_state(datetime(2026, 10, 16, 0, 5))
    assert just_after_midnight.phase == "working"
    assert just_after_midnight.hold is None

    late = await life.derive_life_state(datetime(2026, 10, 16, 23, 30))
    assert late.hold is None  # still inside the window; she is around


@pytest.mark.asyncio
async def test_an_unknown_kind_is_refused(life):
    with pytest.raises(ValueError):
        await life.set_override(kind="nonsense")


@pytest.mark.asyncio
async def test_the_handler_reports_the_same_refusal(life):
    ctx = _Ctx(life)

    refused = await life_override_set(
        ctx, Envelope(type=CommandType.LIFE_OVERRIDE_SET, payload={"kind": "nonsense"})
    )
    assert refused.type == EventType.ERROR
    assert refused.payload["code"] == "life_error"

    accepted = await life_override_set(
        ctx,
        Envelope(
            type=CommandType.LIFE_OVERRIDE_SET,
            payload={"kind": "workday", "days": 1},
        ),
    )
    assert accepted.type == "life.state"
    assert accepted.payload["life"]["override"] == "照常上班"


@pytest.mark.asyncio
async def test_she_takes_a_rest_day_when_the_work_is_not_done(life):
    activity = _StubActivity([{"status": "active", "next_step": "把稿子收尾"}])

    report = await run_schedule_exception_producer(
        now=SATURDAY_MIDDAY, companion_life=life, activity=activity
    )

    assert report.kinds == ("schedule_exception",)
    assert report.candidates == ()
    assert activity.calls == [{"limit": 5, "owner": "companion"}]

    phase = await life.derive_life_state(SATURDAY_MIDDAY)
    assert phase.phase == "working"
    assert phase.override == "workday"
    assert phase.override_note == "她自己的安排：手上的事还没收尾"
    assert phase.override_until == "2026-10-18T00:00:00"


@pytest.mark.asyncio
async def test_she_only_decides_once_a_day(life):
    activity = _StubActivity([{"status": "active", "next_step": "把稿子收尾"}])
    await run_schedule_exception_producer(
        now=SATURDAY_MIDDAY, companion_life=life, activity=activity
    )

    again = await run_schedule_exception_producer(
        now=SATURDAY_MIDDAY + timedelta(hours=2),
        companion_life=life,
        activity=activity,
    )

    # The exception she already recorded is the guard for the rest of the day.
    assert again.kinds == ()
    assert activity.calls == [{"limit": 5, "owner": "companion"}]
    phase = await life.derive_life_state(SATURDAY_MIDDAY)
    assert (phase.override, phase.override_until) == (
        "workday",
        "2026-10-18T00:00:00",
    )


@pytest.mark.asyncio
async def test_a_weekday_is_not_a_rest_day(life):
    activity = _StubActivity([{"status": "active", "next_step": "把稿子收尾"}])

    report = await run_schedule_exception_producer(
        now=MONDAY_MIDDAY, companion_life=life, activity=activity
    )

    assert report.kinds == ()
    assert activity.calls == []  # nothing to read: her week is already running
    phase = await life.derive_life_state(MONDAY_MIDDAY)
    assert phase.override is None


@pytest.mark.asyncio
async def test_without_her_own_work_nothing_is_recorded(life):
    for rows in (
        [],
        [{"status": "active", "next_step": None}],
        [{"status": "completed", "next_step": "交稿"}],
    ):
        report = await run_schedule_exception_producer(
            now=SATURDAY_MIDDAY,
            companion_life=life,
            activity=_StubActivity(rows),
        )
        assert report.kinds == ()
        phase = await life.derive_life_state(SATURDAY_MIDDAY)
        assert phase.override is None
        assert phase.phase == "off_duty"


@pytest.mark.asyncio
async def test_an_existing_override_is_never_overwritten(life):
    await life.set_override(kind="vacation", until=SUNDAY_END)
    activity = _StubActivity([{"status": "active", "next_step": "把稿子收尾"}])

    report = await run_schedule_exception_producer(
        now=SATURDAY_MIDDAY, companion_life=life, activity=activity
    )

    assert report.kinds == ()
    assert activity.calls == []
    phase = await life.derive_life_state(SATURDAY_MIDDAY)
    assert (phase.override, phase.override_until) == (
        "vacation",
        SUNDAY_END.isoformat(),
    )


@pytest.mark.asyncio
async def test_activity_failures_stay_quiet(life):
    activity = _StubActivity(error=RuntimeError("boom"))

    report = await run_schedule_exception_producer(
        now=SATURDAY_MIDDAY, companion_life=life, activity=activity
    )

    assert report.kinds == ()
    phase = await life.derive_life_state(SATURDAY_MIDDAY)
    assert phase.override is None


def test_the_life_card_can_record_the_facts():
    # These were pinned as `life.override_set` / `life.override_clear` until P-142 --
    # names Core never dispatched. The test was therefore asserting the defect: the
    # card sent unknown commands, Core refused them, the card swallowed the refusal,
    # and this assertion stayed green while every chip did nothing. The dotted names
    # are the protocol's, and tests/test_shell_command_names.py now checks the whole
    # shell against Core's real dispatch table instead of trusting a pinned string.
    card = CARD.read_text(encoding="utf-8")
    for needle in (
        "life.override.set",
        "life.override.clear",
        "今天休假",
        "照常上班",
        "加班",
        "清除",
    ):
        assert needle in card, needle
