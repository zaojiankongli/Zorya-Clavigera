"""Agenda view + overdue sweep (goals-life §7).

Design: docs/compose/spec/agenda-reminder-20261013.md. The load-bearing
claims are the negative ones: the view projects what already carries
lineage and never invents fields the database does not hold
(``interruptibility`` is a declared constant, ``timing`` distinguishes a
real due time from an idle measure), and the sweep closes what the grace
window says is missed -- including the case that was broken before, where
an overdue commitment stayed ``open`` until the user happened to speak.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from sora.application.life_loop import run_agenda_sweep
from sora.presence.agenda import INTERRUPTIBLE, TIMING_DUE, TIMING_IDLE, AgendaStore


async def _store(tmp_path) -> AgendaStore:
    from sqlalchemy.ext.asyncio import create_async_engine

    from sora.store.db import apply_migrations

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'agenda.db'}")
    await apply_migrations(engine)
    return AgendaStore(engine)


def _iso(days_from_now: float) -> str:
    return (datetime(2026, 10, 13, 12, 0, 0) + timedelta(days=days_from_now)).isoformat()


async def _remember(store: AgendaStore, *, cue: str, due: str | None, source: str | None) -> str:
    from sora.cognition.prospective import ProspectiveStore

    intentions = ProspectiveStore(store._engine)  # noqa: SLF001 - same engine, no second db
    row = await intentions.remember(
        cue=cue, action="做点什么", due_at=due, source_evidence_id=source
    )
    return str(row["intention_id"])


# --- the view ------------------------------------------------------------


async def test_view_projects_open_intentions_with_lineage(tmp_path):
    store = await _store(tmp_path)
    await _remember(store, cue="给花浇水", due=_iso(1), source="ev-1")
    view = await store.view(now=datetime(2026, 10, 13, 12, 0, 0))
    assert view["count"] == 1
    item = view["items"][0]
    assert item["kind"] == "intention"
    assert item["title"] == "给花浇水"
    assert item["due_at"] == _iso(1)
    assert item["source_evidence_id"] == "ev-1"
    assert item["timing"] == TIMING_DUE


async def test_view_excludes_items_without_lineage(tmp_path):
    """No source, no card: a loop the system cannot close must not be shown."""
    store = await _store(tmp_path)
    await _remember(store, cue="无来源的约定", due=_iso(1), source=None)
    view = await store.view(now=datetime(2026, 10, 13, 12, 0, 0))
    assert view["items"] == []
    assert view["count"] == 0


async def test_view_excludes_expired_and_completed(tmp_path):
    store = await _store(tmp_path)
    from sora.cognition.prospective import ProspectiveStore

    intentions = ProspectiveStore(store._engine)  # noqa: SLF001
    done = await intentions.remember(cue="已完成", action="x", source_evidence_id="ev-done")
    await intentions.complete(str(done["intention_id"]))
    await _remember(store, cue="还开着", due=_iso(1), source="ev-open")
    view = await store.view(now=datetime(2026, 10, 13, 12, 0, 0))
    assert [item["title"] for item in view["items"]] == ["还开着"]


async def test_view_never_invents_interruptibility(tmp_path):
    """The table has no such column; the view says so by constant, not by claim."""
    store = await _store(tmp_path)
    await _remember(store, cue="可打断的约定", due=_iso(1), source="ev-1")
    view = await store.view(now=datetime(2026, 10, 13, 12, 0, 0))
    assert view["items"][0]["interruptibility"] == INTERRUPTIBLE
    async with store._engine.connect() as conn:  # noqa: SLF001
        from sqlalchemy import text

        cols = {
            row[1]
            for row in (
                await conn.execute(text("PRAGMA table_info(prospective_intentions)"))
            ).all()
        }
    assert "interruptibility" not in cols


async def test_view_marks_next_steps_as_idle_not_due(tmp_path):
    """project_next_steps has no due column; calling its wait a deadline is a lie."""
    store = await _store(tmp_path)
    async with store._engine.begin() as conn:
        from sqlalchemy import text

        await conn.execute(
            text(
                "INSERT INTO shared_projects (project_id, title, status, created_at, updated_at) "
                "VALUES ('p1', '一起读书', 'active', '2026-10-01T00:00:00+00:00', "
                "'2026-10-01T00:00:00+00:00')"
            )
        )
        await conn.execute(
            text(
                """
                INSERT INTO project_next_steps
                    (next_step_id, project_id, text, actor, status, source_evidence_id,
                     created_at, updated_at)
                VALUES ('ns1', 'p1', '读第三章', 'user', 'waiting', 'ev-ns',
                        '2026-10-01T00:00:00+00:00', '2026-10-10T00:00:00+00:00')
                """
            )
        )
    view = await store.view(now=datetime(2026, 10, 13, 12, 0, 0))
    step = next(item for item in view["items"] if item["kind"] == "next_step")
    assert step["timing"] == TIMING_IDLE
    assert step["due_at"] is None
    assert step["updated_at"] == "2026-10-10T00:00:00+00:00"
    assert step["source_evidence_id"] == "ev-ns"


# --- the sweep -----------------------------------------------------------


async def test_sweep_closes_only_what_passed_the_grace_window(tmp_path):
    """In-window and undated commitments are left alone; overdue ones close."""
    store = await _store(tmp_path)
    now = datetime(2026, 10, 13, 12, 0, 0)
    overdue = await _remember(store, cue="太久以前的约定", due=_iso(-40), source="ev-late")
    in_window = await _remember(store, cue="刚过期的约定", due=_iso(-0.5), source="ev-recent")
    undated = await _remember(store, cue="没有时间点的约定", due=None, source="ev-none")
    closed = await store.expire_overdue(now=now)
    assert closed == [overdue]
    async with store._engine.connect() as conn:  # noqa: SLF001
        from sqlalchemy import text

        rows = dict(
            (
                await conn.execute(
                    text("SELECT intention_id, status FROM prospective_intentions")
                )
            ).all()
        )
    assert rows[overdue] == "expired"
    assert rows[in_window] == "open"
    assert rows[undated] == "open"


async def test_sweep_is_idempotent(tmp_path):
    store = await _store(tmp_path)
    now = datetime(2026, 10, 13, 12, 0, 0)
    await _remember(store, cue="过期约定", due=_iso(-40), source="ev-1")
    assert len(await store.expire_overdue(now=now)) == 1
    assert await store.expire_overdue(now=now) == []


async def test_sweep_uses_one_grace_definition(tmp_path):
    """Two answers to "how late is late" would let the sweep and the reminder disagree."""
    from sora.application.life_loop import DEFAULT_DUE_GRACE
    from sora.ports.clock import DUE_GRACE

    assert DEFAULT_DUE_GRACE is DUE_GRACE
    store = await _store(tmp_path)
    now = datetime(2026, 10, 13, 12, 0, 0)
    # Exactly at the grace boundary is NOT yet missed (the reminder still owns it).
    boundary = await _remember(store, cue="边界", due=(now - DUE_GRACE).isoformat(), source="ev-b")
    assert await store.expire_overdue(now=now) == []
    async with store._engine.connect() as conn:  # noqa: SLF001
        from sqlalchemy import text

        status = (
            await conn.execute(
                text("SELECT status FROM prospective_intentions WHERE intention_id = :i"),
                {"i": boundary},
            )
        ).scalar_one()
    assert status == "open"


async def test_view_drops_what_the_sweep_closed(tmp_path):
    """The pre-existing hole: an overdue row stayed 'open' until someone spoke."""
    store = await _store(tmp_path)
    now = datetime(2026, 10, 13, 12, 0, 0)
    await _remember(store, cue="被错过的约定", due=_iso(-40), source="ev-1")
    # Before the sweep it is still an open commitment and must be VISIBLE:
    # hiding it here would make the sweep report closing nothing.
    assert (await store.view(now=now))["count"] == 1
    closed = await store.expire_overdue(now=now)
    assert closed != []
    assert (await store.view(now=now))["count"] == 0


async def test_view_shows_overdue_items_the_sweep_will_close(tmp_path):
    """An overdue row is not yet a closed row: the plan shows it until swept."""
    store = await _store(tmp_path)
    now = datetime(2026, 10, 13, 12, 0, 0)
    await _remember(store, cue="刚过期的约定", due=_iso(-0.5), source="ev-1")
    await _remember(store, cue="早就过期的约定", due=_iso(-40), source="ev-2")
    items = (await store.view(now=now))["items"]
    assert len(items) == 2
    # Earliest first (ORDER BY due_at ascending): the longest-missed
    # commitment leads the plan rather than hiding behind fresher ones.
    assert [item["title"] for item in items] == ["早就过期的约定", "刚过期的约定"]
    # Only the one past the grace window is what the sweep will close.
    closed = await store.expire_overdue(now=now)
    assert len(closed) == 1


async def test_overdue_count_reports_the_backlog(tmp_path):
    """The sweep's own read is the count: closed ids are the backlog."""
    store = await _store(tmp_path)
    now = datetime(2026, 10, 13, 12, 0, 0)
    await _remember(store, cue="a", due=_iso(-40), source="ev-a")
    await _remember(store, cue="b", due=_iso(-2), source="ev-b")
    await _remember(store, cue="c", due=_iso(1), source="ev-c")
    assert len(await store.expire_overdue(now=now)) == 2
    assert await store.expire_overdue(now=now) == []


# --- the producer (mechanism + assembly pin) -----------------------------


class _RecordingAgenda:
    """Stands in for AgendaStore so the producer's contract is testable."""

    def __init__(self, expired: list[str]) -> None:
        self._expired = expired
        self.calls: list[datetime] = []

    async def expire_overdue(self, *, now: datetime) -> list[str]:
        self.calls.append(now)
        return list(self._expired)


async def test_producer_reports_closures_without_surfacing():
    """A sweep surfaces nothing: the reminder already announced it in window."""
    agenda = _RecordingAgenda(["i-1", "i-2"])
    report = await run_agenda_sweep(now=datetime(2026, 10, 13, 12, 0, 0), agenda=agenda)
    assert report.candidates == ()
    assert report.proposed == 0
    assert "agenda_expired" in report.kinds


async def test_producer_with_nothing_to_close_reports_nothing():
    report = await run_agenda_sweep(
        now=datetime(2026, 10, 13, 12, 0, 0), agenda=_RecordingAgenda([])
    )
    assert report.kinds == ()
    assert report.candidates == ()


async def test_producer_survives_a_failing_sweep():
    """One producer never fails the tick."""

    class _Broken:
        async def expire_overdue(self, *, now: datetime) -> list[str]:
            raise RuntimeError("db down")

    report = await run_agenda_sweep(now=datetime(2026, 10, 13, 12, 0, 0), agenda=_Broken())
    assert report.candidates == ()
    assert report.proposed == 0


async def test_assembly_pin_agenda_due_is_registered(tmp_path):
    """F1's lesson: a registry's unit tests are not proof the assembly uses it.

    This reads the real registration site (app.py source) and the real
    registry resolve path, so deleting the spec fails here rather than
    silently leaving a mechanism with no consumer.
    """
    from pathlib import Path

    from sora.application.producers import ProducerRegistry, ProducerSpec

    app_src = (
        Path(__file__).resolve().parents[1] / "core" / "src" / "sora" / "app.py"
    ).read_text(encoding="utf-8")
    assert 'producer_id="agenda_due"' in app_src
    assert 'requires=("agenda",)' in app_src

    # And the declared shape resolves against a context that has the store.
    class _Ctx:
        agenda = object()

    registry = ProducerRegistry().register(
        ProducerSpec(producer_id="agenda_due", handler=_noop, requires=("agenda",))
    )
    resolved = registry.resolve(_Ctx())
    assert [spec.producer_id for spec, _deps in resolved] == ["agenda_due"]


async def test_assembly_pin_agenda_is_not_passed_to_run_controller(tmp_path):
    """A wiring slip that no unit test can see.

    Adding ``agenda=agenda`` to the RunController(...) call (instead of only
    to CoreContext) passes every unit test -- they construct their own
    controllers -- and then the real Core dies at startup with a TypeError
    before printing SORA_CORE_READY. The gateway/soak tests catch it, but
    only after a seven-minute full run. This reads the two call sites and
    asserts the kwarg lands on ctx only.
    """
    from pathlib import Path

    app_src = (
        Path(__file__).resolve().parents[1] / "core" / "src" / "sora" / "app.py"
    ).read_text(encoding="utf-8")
    # The RunController call is the one that carries tools=tool_runtime.
    controller_call = app_src.split("runs = RunController(", 1)[1].split("\n    )", 1)[0]
    assert "agenda=agenda" not in controller_call
    # ...and the CoreContext call does carry it (the store must be reachable).
    context_call = app_src.split("ctx = CoreContext(", 1)[1].split("\n    )", 1)[0]
    assert "agenda=agenda" in context_call
    assert "needs=needs" in context_call


async def _noop(*, now: datetime, **deps: object) -> None:
    return None


async def test_negative_control_a_missing_store_skips_the_producer():
    """The registry's own gate, exercised so the pin above is not vacuous."""
    from sora.application.producers import ProducerRegistry, ProducerSpec

    class _EmptyCtx:
        agenda = None

    registry = ProducerRegistry().register(
        ProducerSpec(producer_id="agenda_due", handler=_noop, requires=("agenda",))
    )
    assert registry.resolve(_EmptyCtx()) == []


@pytest.mark.parametrize("days", [-40, -2])
async def test_sweep_boundary_is_the_documented_grace(tmp_path, days):
    """Anything past one day closes; anything inside it does not."""
    store = await _store(tmp_path)
    now = datetime(2026, 10, 13, 12, 0, 0)
    await _remember(store, cue=f"cue-{days}", due=_iso(days), source=f"ev-{days}")
    closed = await store.expire_overdue(now=now)
    if days <= -2:
        assert len(closed) == 1
    else:
        assert closed == []
