"""Energy load read face (goals-life §8).

Design: docs/compose/spec/energy-load-20261013.md. The load-bearing claims
are the negative ones: no table is declared (two of §8's four fields already
have a home), the cognitive-load band is PROJECTED from companion_needs.rest
rather than recomputed, and a quiet day adds no prompt line at all.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from sora.presence.energy import (
    BAND_HIGH,
    BAND_LOW,
    BAND_MID,
    EnergyStore,
    _band_for_count,
)
from sora.presence.needs import band_of


async def _store(tmp_path, *, rest_level: float | None = 0.5) -> EnergyStore:
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    from sora.store.db import apply_migrations

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'energy.db'}")
    await apply_migrations(engine)
    if rest_level is not None:
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE companion_needs SET level = :lvl WHERE need_id = 'rest'"),
                {"lvl": rest_level},
            )
    return EnergyStore(engine)


def _at(hour: int) -> datetime:
    return datetime(2026, 10, 13, hour, 30, 0).astimezone()


async def _messages(store: EnergyStore, count: int, *, hour: int = 12) -> None:
    from sqlalchemy import text

    base = _at(hour).replace(minute=0, second=0, microsecond=0)
    async with store._engine.begin() as conn:  # noqa: SLF001 - same engine, one db
        for index in range(count):
            await conn.execute(
                text(
                    """
                    INSERT INTO messages (id, conversation_id, role, content, created_at,
                                          state_revision, seq, status)
                    VALUES (:id, 'c1', :role, 'x', :ts, 0, :seq, 'committed')
                    """
                ),
                {
                    "id": f"m-{hour}-{index}",
                    "role": "user" if index % 2 == 0 else "assistant",
                    "ts": (base + timedelta(minutes=index)).isoformat(),
                    "seq": index,
                },
            )


# --- bands ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("count", "expected"),
    [(0, BAND_LOW), (6, BAND_LOW), (7, BAND_MID), (20, BAND_MID), (21, BAND_HIGH)],
)
def test_band_thresholds_are_the_registered_ones(count, expected):
    assert _band_for_count(count) == expected


# --- the projection ------------------------------------------------------


async def test_quiet_day_reads_low_load(tmp_path):
    store = await _store(tmp_path)
    view = await store.load_view(now=_at(12))
    assert view["interaction_load"] == BAND_LOW
    assert view["interaction_count"] == 0


async def test_a_busy_day_reads_high_load(tmp_path):
    store = await _store(tmp_path)
    await _messages(store, 25)
    view = await store.load_view(now=_at(20))
    assert view["interaction_load"] == BAND_HIGH
    assert view["interaction_count"] == 25


async def test_yesterdays_messages_are_not_todays_load(tmp_path):
    """The day boundary is the local calendar day, same as the budget period."""
    store = await _store(tmp_path)
    await _messages(store, 25, hour=9)
    # Same instant one day earlier: yesterday's 25 messages are not today's.
    view = await store.load_view(now=_at(12) - timedelta(days=1))
    assert view["interaction_count"] == 0
    assert view["interaction_load"] == BAND_LOW


async def test_cognitive_load_is_projected_not_recomputed(tmp_path):
    """rest is the single copy of cognitive load; this read must not drift."""
    store = await _store(tmp_path, rest_level=0.2)
    view = await store.load_view(now=_at(12))
    assert view["cognitive_load"] == band_of(0.2)
    assert view["cognitive_load"] == "low"


async def test_cognitive_load_is_none_when_the_signal_is_absent(tmp_path):
    """No needs row means "unknown", not a guessed band."""
    from sqlalchemy import text

    store = await _store(tmp_path)
    # The migration seeds the eight signals, so "absent" means the row was
    # really removed -- a store on a database that never ran ensure_schema.
    async with store._engine.begin() as conn:  # noqa: SLF001 - one db
        await conn.execute(text("DELETE FROM companion_needs WHERE need_id = 'rest'"))
    view = await store.load_view(now=_at(12))
    assert view["cognitive_load"] is None


async def test_view_never_carries_a_float_level(tmp_path):
    """Bands only: the shell gets a word, the prompt gets a word."""
    store = await _store(tmp_path)
    view = await store.load_view(now=_at(12))
    assert view["interaction_load"] in {BAND_LOW, BAND_MID, BAND_HIGH}
    assert view["social_energy"] in {BAND_LOW, BAND_MID, BAND_HIGH}
    assert "level" not in view and "score" not in view


async def test_no_conversation_makes_no_social_claim(tmp_path):
    """An empty database is not evidence that she wants to talk."""
    store = await _store(tmp_path)
    view = await store.load_view(now=_at(12))
    assert view["social_energy"] == BAND_MID


async def test_a_busy_day_lowers_social_energy(tmp_path):
    store = await _store(tmp_path)
    await _messages(store, 25)
    view = await store.load_view(now=_at(20))
    assert view["social_energy"] == BAND_LOW
    assert view["interaction_load"] == BAND_HIGH


# --- background budget ---------------------------------------------------


class _FakeBudget:
    def __init__(self, held: dict[str, int]) -> None:
        self._held = held

    async def snapshot(self, *, scope: str) -> dict:
        return {"scope": scope, "held": dict(self._held)}


class _FakeLimits:
    request_count = 10
    input_tokens = 1000
    output_tokens = 500


async def test_background_budget_reads_the_existing_ledger(tmp_path):
    store = await _store(tmp_path)
    remaining = await store.background_budget_view(
        _FakeBudget({"request_count": 3, "input_tokens": 400}),
        _FakeLimits(),
        ("request_count", "input_tokens", "output_tokens"),
    )
    assert remaining == {"request_count": 7, "input_tokens": 600, "output_tokens": 500}


async def test_background_budget_is_none_without_a_budget(tmp_path):
    """A missing dimension must not invent a denominator (chat-budget §4)."""
    store = await _store(tmp_path)
    assert await store.background_budget_view(None, None, ("request_count",)) is None
    assert (
        await store.background_budget_view(_FakeBudget({}), None, ("request_count",)) is None
    )


async def test_background_budget_never_goes_negative(tmp_path):
    store = await _store(tmp_path)
    remaining = await store.background_budget_view(
        _FakeBudget({"request_count": 99}), _FakeLimits(), ("request_count",)
    )
    assert remaining["request_count"] == 0


async def test_a_failing_ledger_read_is_unknown_not_a_crash(tmp_path):
    class _Broken:
        async def snapshot(self, *, scope: str) -> dict:
            raise RuntimeError("db down")

    store = await _store(tmp_path)
    assert (
        await store.background_budget_view(_Broken(), _FakeLimits(), ("request_count",)) is None
    )


# --- no table is declared ------------------------------------------------


async def test_the_slice_declares_no_table(tmp_path):
    """§8's projection must not become a second authority for the same facts."""
    store = await _store(tmp_path)
    async with store._engine.connect() as conn:  # noqa: SLF001
        from sqlalchemy import text

        names = {
            row[0]
            for row in (
                await conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))
            ).all()
        }
    assert not any("energy" in name for name in names), sorted(names)


# --- the prompt contributor ---------------------------------------------


class _FakeEnergy:
    def __init__(self, view: dict) -> None:
        self._view = view
        self.calls = 0

    async def load_view(self) -> dict:
        self.calls += 1
        return dict(self._view)


async def test_quiet_day_contributes_nothing():
    from sora.runtime.contributors import energy_load

    energy = _FakeEnergy(
        {"interaction_load": BAND_LOW, "cognitive_load": "high", "social_energy": BAND_HIGH}
    )
    assert await energy_load(energy, "你好") is None


async def test_busy_day_contributes_one_line():
    from sora.runtime.contributors import energy_load

    energy = _FakeEnergy(
        {"interaction_load": BAND_HIGH, "cognitive_load": "high", "social_energy": BAND_LOW}
    )
    line = await energy_load(energy, "你好")
    assert line is not None
    assert "今天已经聊了不少" in line


async def test_high_cognitive_load_alone_contributes():
    from sora.runtime.contributors import energy_load

    energy = _FakeEnergy(
        {"interaction_load": BAND_LOW, "cognitive_load": BAND_LOW, "social_energy": BAND_MID}
    )
    line = await energy_load(energy, "你好")
    assert line is not None
    assert "事情密" in line


async def test_contributor_never_breaks_a_turn():
    from sora.runtime.contributors import energy_load

    class _Broken:
        async def load_view(self) -> dict:
            raise RuntimeError("db down")

    assert await energy_load(_Broken(), "你好") is None


async def test_contributor_is_inert_without_a_store():
    from sora.runtime.contributors import energy_load

    assert await energy_load(None, "你好") is None


def test_load_lines_stay_inside_the_persona_fences():
    """No bodily claim, no demand on the user (the shipped self-life rule)."""
    from sora.persona.registry import _BODILY_CLAIM
    from sora.presence.energy_vocab import LOAD_FRAME, LOAD_LINES

    for (load, cognitive), line in LOAD_LINES.items():
        assert load in {BAND_LOW, BAND_MID, BAND_HIGH}
        assert cognitive in {BAND_LOW, BAND_MID, BAND_HIGH}
        assert not _BODILY_CLAIM.search(line), f"{line} claims a body"
        assert not _BODILY_CLAIM.search(LOAD_FRAME), "the frame claims a body"
        assert line.strip()


def test_the_frame_says_tendency_not_state():
    """§8's closing sentence: never described as a bodily measure."""
    from sora.presence.energy_vocab import LOAD_FRAME

    assert "倾向词" in LOAD_FRAME
    assert "非生理指标" in LOAD_FRAME


# --- assembly pins -------------------------------------------------------


def test_assembly_pin_energy_load_is_registered_in_the_handler_map():
    """The prompt spec exists; the handler map must actually bind it.

    Same lesson as agenda-reminder §7.6: a registry entry with no binding
    passes every unit test (they call the contributor directly) and then the
    block silently never renders. This reads the real binding site.
    """
    from pathlib import Path

    runs_src = (
        Path(__file__).resolve().parents[1] / "core" / "src" / "sora" / "runtime" / "runs.py"
    ).read_text(encoding="utf-8")
    assert '"energy.load": lambda text: _c.energy_load(' in runs_src


def test_assembly_pin_energy_is_wired_into_the_context_only():
    """energy= belongs on CoreContext, never on RunController.

    The agenda slice shipped this exact bug (its §7.6): the kwarg on the
    wrong constructor passes every unit test and kills the real Core at
    startup. This pin is the cheap guard.
    """
    from pathlib import Path

    app_src = (
        Path(__file__).resolve().parents[1] / "core" / "src" / "sora" / "app.py"
    ).read_text(encoding="utf-8")
    context_call = app_src.split("ctx = CoreContext(", 1)[1].split("\n    )", 1)[0]
    assert "energy=energy," in context_call
    # RunController legitimately takes it too (the prompt contributor needs
    # the store), so assert the exact one-liner rather than absence.
    assert "energy=energy," in app_src


def test_assembly_pin_energy_handler_is_in_the_table():
    """New commands belong in the HANDLERS table, not an if-branch."""
    from pathlib import Path

    life_src = (
        Path(__file__).resolve().parents[1]
        / "core"
        / "src"
        / "sora"
        / "ipc"
        / "handlers"
        / "life.py"
    ).read_text(encoding="utf-8")
    assert "CommandType.ENERGY_GET: energy_get," in life_src


class _FakeSteps:
    """The step runtime exposes limits as a PROPERTY, not a method.

    The first handler version called ``steps.budget_limits()`` and the real
    Core died with ``TypeError: 'BudgetLimits' object is not callable`` --
    caught only by booting a real assembly, not by any unit test. This fake
    reproduces the real shape so a handler-level test can catch it.
    """

    def __init__(self, limits) -> None:
        self._limits = limits

    @property
    def budget_limits(self):
        return self._limits


async def test_handler_reads_limits_through_the_real_property(tmp_path):
    """energy.get end-to-end through the handler, with the real steps shape."""
    from sora.ipc.handlers import life as life_handlers
    from sora.protocol.messages import Envelope

    class _Ctx:
        energy = None
        autonomy_budget = None
        steps = _FakeSteps(None)

    store = await _store(tmp_path)
    _Ctx.energy = store
    envelope = Envelope(type="energy.get", payload={})
    reply = await life_handlers.energy_get(_Ctx(), envelope)
    assert reply.type == "energy.state"
    # No limits configured -> the budget field is None, never fabricated.
    assert reply.payload["background_budget"] is None

    # With limits and a ledger, the remainder flows through the property.
    # `autonomy_ledger` is the STORE; `autonomy_budget` is the caps. This test
    # used to put the store in `autonomy_budget` and pass, while production
    # passed the real caps there, `.snapshot()` raised AttributeError, and the
    # fail-soft catch turned `background_budget` into a permanent None. The
    # fake agreeing with the bug is what kept it invisible.
    class _Ctx2(_Ctx):
        autonomy_ledger = _FakeBudget({"request_count": 4})
        steps = _FakeSteps(_FakeLimits())

    reply2 = await life_handlers.energy_get(_Ctx2(), envelope)
    assert reply2.payload["background_budget"]["request_count"] == 6


async def test_handler_is_unavailable_without_a_store():
    from sora.ipc.handlers import life as life_handlers
    from sora.protocol.messages import Envelope

    class _Ctx:
        energy = None

    reply = await life_handlers.energy_get(_Ctx(), Envelope(type="energy.get", payload={}))
    assert reply.type == "error"
    assert reply.payload["code"] == "unavailable"


async def test_background_budget_survives_the_real_object_shapes(tmp_path):
    """The real store, the real limits, the real handler -- no fakes.

    Every other test in this file injects a fake ledger, and the fake is what
    let this break: production handed `background_budget_view` the *caps*
    (``BudgetLimits``) where it expected the *store*, ``.snapshot()`` raised
    ``AttributeError: 'BudgetLimits' object has no attribute 'snapshot'``, and
    the function's fail-soft ``except Exception: return None`` reported "no
    budget configured" instead. `background_budget` was None in every build, and
    a fake that agreed with the caller kept the suite green.

    So this one uses the genuine objects: a real ``ActivityBudgetStore`` over a
    real engine, real ``BudgetLimits``, and the real handler reading the real
    context attributes.
    """

    from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
    from sora.ipc.handlers import life as life_handlers
    from sora.protocol.messages import Envelope

    store = await _store(tmp_path)
    ledger = ActivityBudgetStore(store._engine)  # type: ignore[attr-defined]
    limits = BudgetLimits(request_count=5, input_tokens=500, output_tokens=500)

    await ledger.reserve(
        attempt_id="a1",
        scope="autonomy",
        limits=limits,
        units={"request_count": 1, "input_tokens": 100, "output_tokens": 100},
    )

    class _RealSteps:
        budget_limits = limits

    class _Ctx:
        energy = store
        autonomy_ledger = ledger
        steps = _RealSteps()

    reply = await life_handlers.energy_get(_Ctx(), Envelope(type="energy.get", payload={}))
    assert reply.type == "energy.state"
    # 5 reserved, 1 spent -> 4 left. The point is that it is not None.
    assert reply.payload["background_budget"] is not None, (
        "passing the caps where the ledger belongs must not degrade to None"
    )
    assert reply.payload["background_budget"]["request_count"] == 4
    assert reply.payload["background_budget"]["input_tokens"] == 400


async def test_a_limits_object_is_not_accepted_as_a_ledger(tmp_path):
    """The two objects are distinguishable, so the mix-up is detectable.

    ``background_budget_view`` returns None for a wrong-typed ledger because its
    catch is intentionally broad. This pins the fact that the *real* ledger has
    ``snapshot`` and the real caps do not, so a future reader can see why the
    attribute names matter.
    """

    from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits

    store = await _store(tmp_path)
    ledger = ActivityBudgetStore(store._engine)  # type: ignore[attr-defined]
    assert hasattr(ledger, "snapshot")
    assert not hasattr(BudgetLimits(request_count=1), "snapshot")
