"""「她的一天」：她今天真正做过什么（her-day slice，2026-10-15）。

她有自己的生活，前提是这件事能**从已经发生、并且已经存在别处的事实里读出来**：
一个走完的步骤留下了产物，一条被记下的作息例外改变了她的可用性。这份记录只做一件事——
把那些事实按本地日历归到「今天」，于是「你今天做了什么」有据可答，而不是被编出来。

本文件钉住四件事：

- 一行一个事实：空白摘要不落行、摘要被折叠并截断、本地日界线（昨天的行不算今天）；
- 写入口径：她自己记下的作息例外（origin=companion）与用户按下的（origin=user）都进记录；
- 读出口径：``life.today`` 提示块只在有行时出现（空的一天就该是空的），卡片与
  ``life.status`` 载荷带上今天；
- 步骤完成那一路的接线（在 ``activity_execution`` 的成功事务里写行）。

Nothing here runs a Provider.
"""

from __future__ import annotations

import inspect
from datetime import datetime
from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.life_loop import run_schedule_exception_producer
from sora.ipc.handlers.life import life_status
from sora.ipc.server import handle_command
from sora.presence.companion_life import CompanionLifeStore
from sora.presence.life_day import LIFE_DAY_KINDS, LifeDayStore
from sora.protocol import CommandType, Envelope
from sora.runtime.contributors import life_today
from sora.runtime.prompt import (
    DEFAULT_PROMPT_ASSEMBLY_REGISTRY,
    LIFE_TODAY_PRIORITY,
)
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "shell" / "src" / "components" / "CompanionLifeCard.vue"
EXECUTION = (
    ROOT / "core" / "src" / "sora" / "application" / "activity_execution.py"
)

MONDAY_MIDDAY = datetime(2026, 10, 19, 12, 0)
MONDAY_LATE = datetime(2026, 10, 19, 23, 30)
TUESDAY_MIDDAY = datetime(2026, 10, 20, 12, 0)
WEDNESDAY_MIDDAY = datetime(2026, 10, 21, 12, 0)
SATURDAY_MIDDAY = datetime(2026, 10, 17, 12, 0)


class _StubActivity:
    """The slice of ActivityStore the schedule-exception producer reads."""

    def __init__(self, rows: list[dict] | None = None) -> None:
        self.rows = [dict(row) for row in rows or []]
        self.calls: list[dict] = []

    async def list_projects(
        self, limit: int = 20, *, owner: str | None = None
    ) -> list[dict]:
        self.calls.append({"limit": limit, "owner": owner})
        return [dict(row) for row in self.rows]


class _Ctx:
    """Minimal context: ``life.status`` reads the life store and the day store."""

    def __init__(self, life: CompanionLifeStore, life_day: LifeDayStore | None = None):
        self.companion_life = life
        self.life_day = life_day


@pytest_asyncio.fixture
async def stores(tmp_path):
    engine = await create_engine(tmp_path / "life-day.db")
    await apply_migrations(engine)
    life = CompanionLifeStore(engine)
    await life.ensure_schema()
    day = LifeDayStore(engine)
    await day.ensure_schema()
    try:
        yield life, day
    finally:
        await dispose_engine(engine)


def test_the_vocabulary_is_small_and_named() -> None:
    assert set(LIFE_DAY_KINDS) == {"step_completed", "schedule"}


@pytest.mark.asyncio
async def test_a_row_is_one_bounded_fact(stores) -> None:
    _life, day = stores

    row_id = await day.append(
        kind="schedule",
        summary="  今天休假  今天休假\n （用户按下的） ",
        origin="user",
    )
    assert row_id

    rows = await day.today()
    assert len(rows) == 1
    row = rows[0]
    assert row["event_id"] == row_id
    assert row["kind"] == "schedule"
    assert row["origin"] == "user"
    assert row["summary"] == "今天休假 今天休假 （用户按下的）"
    assert row["project_id"] is None

    long_id = await day.append(kind="schedule", summary="事" * 400)
    assert long_id
    rows = await day.today()
    assert len(rows) == 2
    stored = rows[-1]["summary"]
    assert len(stored) <= 200
    assert stored.endswith("…")


@pytest.mark.asyncio
async def test_an_empty_line_is_not_a_row(stores) -> None:
    _life, day = stores

    assert await day.append(kind="schedule", summary="   \n  ") == ""
    assert await day.today() == []


@pytest.mark.asyncio
async def test_the_day_boundary_is_the_local_calendar(stores) -> None:
    _life, day = stores

    await day.append(kind="schedule", summary="昨天的事", at=TUESDAY_MIDDAY)
    await day.append(kind="schedule", summary="今天的事", at=WEDNESDAY_MIDDAY)

    today_rows = await day.today(WEDNESDAY_MIDDAY)
    assert [row["summary"] for row in today_rows] == ["今天的事"]


@pytest.mark.asyncio
async def test_rows_read_in_the_order_they_happened(stores) -> None:
    _life, day = stores

    # Insertion order is deliberately the reverse of the clock order.
    await day.append(kind="schedule", summary="下午的事", at=MONDAY_LATE)
    await day.append(kind="schedule", summary="上午的事", at=MONDAY_MIDDAY)

    rows = await day.today(MONDAY_MIDDAY)
    assert [row["summary"] for row in rows] == ["上午的事", "下午的事"]


@pytest.mark.asyncio
async def test_an_unknown_kind_or_origin_is_refused(stores) -> None:
    _life, day = stores

    with pytest.raises(ValueError):
        await day.append(kind="mood", summary="今天有点累")
    with pytest.raises(ValueError):
        await day.append(kind="schedule", summary="今天休假", origin="system")


@pytest.mark.asyncio
async def test_a_recorded_exception_lands_in_her_day(stores) -> None:
    life, day = stores

    await life.set_override(kind="vacation", until=MONDAY_LATE)

    rows = await day.today()
    assert len(rows) == 1
    assert (rows[0]["kind"], rows[0]["summary"], rows[0]["origin"]) == (
        "schedule",
        "今天休假",
        "user",
    )


@pytest.mark.asyncio
async def test_her_own_arrangement_is_hers_in_the_record(stores) -> None:
    life, day = stores
    activity = _StubActivity(
        [{"status": "active", "next_step": "把稿子收尾", "title": "稿子"}]
    )

    report = await run_schedule_exception_producer(
        now=SATURDAY_MIDDAY, companion_life=life, activity=activity
    )
    assert report.kinds == ("schedule_exception",)

    rows = await day.today()
    assert [(row["kind"], row["summary"], row["origin"]) for row in rows] == [
        ("schedule", "今天照常上班", "companion")
    ]


@pytest.mark.asyncio
async def test_the_prompt_line_quotes_only_real_rows(stores) -> None:
    _life, day = stores

    assert await life_today(None, "你今天做了什么") is None
    assert await life_today(day, "你今天做了什么") is None

    await day.append(kind="schedule", summary="今天照常上班", origin="companion")
    text = await life_today(day, "你今天做了什么")
    assert text is not None
    assert text.splitlines() == [
        "她今天真实做过的事（当天事实记录，按发生顺序，可追溯；没说过的不要编）：",
        "- 今天照常上班",
    ]

    await day.append(kind="step_completed", summary="事" * 200)
    text = await life_today(day, "你今天做了什么")
    assert text is not None
    assert len(text.splitlines()) == 3
    assert text.splitlines()[-1].endswith("…")


def test_the_registry_declares_her_day() -> None:
    spec = next(
        item
        for item in DEFAULT_PROMPT_ASSEMBLY_REGISTRY.specs
        if item.id == "life.today"
    )
    assert spec.kind == "life_today"
    assert spec.instruction_class == "historical_quote"
    assert spec.priority == LIFE_TODAY_PRIORITY
    assert LIFE_TODAY_PRIORITY < 40  # below her declared self-life block


def test_the_runtime_can_see_her_day() -> None:
    params = inspect.signature(RunController.__init__).parameters
    assert "life_day" in params
    assert params["life_day"].default is None


@pytest.mark.asyncio
async def test_the_status_payload_carries_today(stores) -> None:
    life, day = stores
    await day.append(kind="schedule", summary="今天照常上班", origin="companion")

    envelope = await life_status(
        _Ctx(life, day), Envelope(type=CommandType.LIFE_STATUS, payload={})
    )

    assert envelope.type == "life.state"
    today = envelope.payload["life"]["today"]
    assert [row["summary"] for row in today] == ["今天照常上班"]


def test_the_card_shows_her_day() -> None:
    card = CARD.read_text(encoding="utf-8")
    for needle in (
        'data-testid="life-today"',
        "她今天",
        "today?: { kind: string; summary: string; at: string }[]",
        "clockOf",
    ):
        assert needle in card, needle


def test_the_step_path_records_her_completion() -> None:
    source = EXECUTION.read_text(encoding="utf-8")
    for needle in (
        "insert_life_day_event_on(",
        'kind="step_completed"',
        'origin="companion"',
        'str(author) == "companion"',
    ):
        assert needle in source, needle

class _BrokenDay:
    """读今天记录时抛：模拟存储真的坏了。"""

    async def today(self, now, limit: int = 20):  # noqa: ANN001, ANN201
        raise RuntimeError("day store unreadable")

    async def count_today(self, now) -> int:  # noqa: ANN001
        return 0


@pytest.mark.asyncio
async def test_a_broken_day_read_fails_the_status_instead_of_an_empty_day(stores) -> None:
    """读坏了不是「今天什么都没做」：空列表会被卡片当成空的一天。"""

    life, _day = stores
    envelope = await handle_command(
        _Ctx(life, _BrokenDay()), Envelope(type=CommandType.LIFE_STATUS, payload={})
    )
    assert envelope.type == "error"
    assert envelope.payload["code"] == "internal_error"
