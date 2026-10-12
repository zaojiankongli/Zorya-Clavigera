"""Needs signal layer: eight regulation signals, event-driven movement,
decay-to-neutral, the care double gate, prompt projection and IPC.

Design: docs/compose/spec/needs-signal-slice-20261012.md. The no-body and
no-demand disciplines are load-bearing: vocabulary lines are asserted
against the persona fences, and the IPC view carries bands -- never raw
levels -- so the shell cannot render a score.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from sora.persona.registry import reply_claims_lived_experience
from sora.presence.needs import NeedsStore, band_of
from sora.presence.needs_vocab import NEED_IDS, NEED_LINES


async def _store(tmp_path) -> NeedsStore:
    from sqlalchemy.ext.asyncio import create_async_engine

    from sora.store.db import apply_migrations

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'needs.db'}")
    await apply_migrations(engine)
    return NeedsStore(engine)


async def _ok() -> bool:
    return True


async def _last_contributor(store: NeedsStore, need_id: str) -> dict:
    """The most recent ledger entry of one signal (tests read it back)."""
    import json

    from sqlalchemy import text

    async with store._engine.connect() as conn:  # noqa: SLF001 - ledger is a store detail
        raw = (
            await conn.execute(
                text("SELECT contributors FROM companion_needs WHERE need_id = :n"),
                {"n": need_id},
            )
        ).scalar_one()
    return json.loads(raw)[-1]


async def test_seeded_neutral_and_event_moves_ledger(tmp_path):
    store = await _store(tmp_path)
    levels = await store.levels()
    assert set(levels) == set(NEED_IDS)
    assert all(v == 0.5 for v in levels.values())

    await store.apply_event(
        deltas={"connection": 0.3, "not_a_need": 1.0},
        source="chat_activity",
        now_iso="2026-10-12T10:00:00",
    )
    after = await store.levels()
    assert after["connection"] == pytest.approx(0.8)
    # Unknown ids are dropped, not invented.
    assert "not_a_need" not in after


async def test_clamp_and_view_bands(tmp_path):
    store = await _store(tmp_path)
    await store.apply_event(
        deltas={"connection": 5.0}, source="burst", now_iso="2026-10-12T10:00:00"
    )
    view = await store.view()
    by_id = {n["need_id"]: n for n in view["needs"]}
    assert by_id["connection"]["level_band"] == "high"
    assert by_id["connection"]["direction"] == "up"
    # Only significant signals produce lines; the view carries NO floats.
    assert "她最近很想和人交流" in view["significant_lines"]
    assert len(view["significant_lines"]) == 1
    for n in view["needs"]:
        assert set(n) == {"need_id", "label", "level_band", "direction"}


def test_vocabulary_passes_persona_fences():
    """Every curated line must stay inside the no-body fences -- this is
    the layer's hardest rule (words ship to prompts and chips)."""
    for line in NEED_LINES.values():
        assert reply_claims_lived_experience(line) is None, line


async def test_decay_pulls_to_neutral(tmp_path):
    store = await _store(tmp_path)
    await store.apply_event(
        deltas={"connection": 0.25}, source="e", now_iso="2026-10-12T10:00:00"
    )
    for i in range(30):
        await store.decay(now_iso=f"2026-10-12T11:{i:02d}:00")
    assert (await store.levels())["connection"] == pytest.approx(0.5)
    # Extra drift terms ride the decay (context load direction).
    await store.apply_event(
        deltas={"rest": -0.2}, source="e", now_iso="2026-10-12T12:00:00"
    )
    await store.decay(now_iso="2026-10-12T12:01:00", extra={"rest": -0.005})
    assert (await store.levels())["rest"] < 0.31


async def test_workday_load_accumulates_then_recovers(tmp_path):
    """Behaviour for the spec's workday row: load sinks while working, rises back off duty.

    The store-level half of the wiring. Both directions matter -- a drift that
    only ever sinks would turn every past workday into permanent load, and one
    that only rises back would make "she has been working all day" unobservable.

    Note the vocabulary direction: ``rest`` HIGH is "有余力" (has headroom), so
    accumulating LOAD means driving the signal DOWN. That only shows while the
    level is above neutral -- below it, the pull back to 0.5 already points the
    right way and there is nothing left to observe.
    """
    store = await _store(tmp_path)
    # Headroom (low load) to start: the workday then eats into it.
    await store.apply_event(
        deltas={"rest": 0.15}, source="e", now_iso="2026-10-12T09:00:00"
    )
    baseline = (await store.levels())["rest"]
    assert baseline > 0.5, baseline

    # Working: the drift term drags the signal further down than plain decay.
    for i in range(5):
        await store.decay(now_iso=f"2026-10-12T10:{i:02d}:00", extra={"rest": -0.005})
    working = (await store.levels())["rest"]
    assert working < baseline - 0.02, (baseline, working)
    # The same five ticks WITHOUT the workday term differ measurably.
    assert working < baseline - 5 * 0.01, (baseline, working)

    # Now she is overworked: more work ticks push the signal BELOW neutral
    # (load is high). Five plain off-duty ticks then restore it, which is the
    # other half of the contract -- the drift never becomes a ratchet.
    for i in range(5):
        await store.decay(now_iso=f"2026-10-12T12:{i:02d}:00", extra={"rest": -0.005})
    assert (await store.levels())["rest"] < 0.5
    for i in range(5):
        await store.decay(now_iso=f"2026-10-12T15:{i:02d}:00")
    off_duty = (await store.levels())["rest"]
    assert off_duty == pytest.approx(0.5), off_duty


async def test_care_offer_double_gate(tmp_path):
    """Standing (stage) AND wanting (order >= 0.6); either closed = silent."""
    from sora.application.life_loop import run_care_offer_producer

    class _Initiatives:
        async def candidate_payloads(self, kind):
            return []

        async def propose(self, *, kind, reason, payload=None, **kw):
            row = {"candidate_id": "c1", "kind": kind, "reason": reason, "payload": payload or {}}
            return row

    class _Activity:
        async def stalled_next_steps(self, *, now, idle_for, owner=None):
            return [
                {
                    "next_step_id": "s1",
                    "project_id": "p1",
                    "title": "简历改版",
                    "text": "写完项目页",
                    "source_evidence_id": "ev1",
                    "updated_at": now,
                    "owner": "shared",
                }
            ]

    class _Relationship:
        async def relationship(self):
            return {"stage": "挚友", "trust": 0.7, "familiarity": 0.4}

    class _Needs:
        def __init__(self, order: float) -> None:
            self._order = order

        async def levels(self):
            return {"order": self._order}

    now = datetime(2026, 10, 12, 10, 0)

    # Standing but not wanting: silent.
    low = await run_care_offer_producer(
        now=now,
        initiatives=_Initiatives(),
        activity=_Activity(),
        relationship=_Relationship(),
        needs=_Needs(0.5),
    )
    assert low.proposed == 0

    # Standing and wanting: the offer goes out.
    high = await run_care_offer_producer(
        now=now,
        initiatives=_Initiatives(),
        activity=_Activity(),
        relationship=_Relationship(),
        needs=_Needs(0.7),
    )
    assert high.proposed == 1

    # Unwired store keeps the single-gate behavior (compatibility).
    compat = await run_care_offer_producer(
        now=now,
        initiatives=_Initiatives(),
        activity=_Activity(),
        relationship=_Relationship(),
    )
    assert compat.proposed == 1


async def test_care_offer_decision_feeds_needs(tmp_path):
    """The registered follow-up: a decided care offer moves her signals.

    needs-signal-slice §2 deferred this hook (the initiative.decide path
    aggregates on the shell side). Accept feeds connection+order, a refusal
    trims autonomy -- the two directions are NOT symmetric: taking her offer
    is contact and closed loops, being turned down is about her own
    initiative, and flattening both into "a decision happened" would lose
    exactly the distinction the signals exist to carry.
    """
    from sora.ipc.handlers.autonomy import _care_offer_feedback
    from sora.ipc.server import CoreContext

    class _Initiatives:
        async def kind_of(self, candidate_id):
            return "care_offer"

    store = await _store(tmp_path)
    ctx = CoreContext(token="t", data_dir=str(tmp_path), health_fn=_ok)
    ctx.initiatives = _Initiatives()
    ctx.needs = store

    await _care_offer_feedback(ctx, kind=None, candidate_id="c1", accept=True)
    after_accept = await store.levels()
    assert after_accept["connection"] == pytest.approx(0.56)
    assert after_accept["order"] == pytest.approx(0.56)
    # The ledger records WHICH real decision moved the signal.
    contributors = await _last_contributor(store, "connection")
    assert contributors["source"] == "care_offer_accepted"
    await _care_offer_feedback(ctx, kind=None, candidate_id="c1", accept=False)
    after_refuse = await store.levels()
    assert after_refuse["autonomy"] == pytest.approx(0.48)
    # A refusal does not touch connection/order: refusing is not a cold shoulder.
    assert after_refuse["connection"] == pytest.approx(0.56)
    assert (await _last_contributor(store, "autonomy"))["source"] == "care_offer_rejected"


async def test_care_offer_feedback_ignores_other_kinds(tmp_path):
    """Only care offers feed back; every other candidate stays silent.

    A routine 'ask' candidate being dismissed is not a statement about her
    initiative, and a goal-step accept is already covered by the step hook.
    Reading the kind back is what keeps the two from being conflated.
    """
    from sora.ipc.handlers.autonomy import _care_offer_feedback
    from sora.ipc.server import CoreContext

    class _Initiatives:
        async def kind_of(self, candidate_id):
            return "ask"

    store = await _store(tmp_path)
    ctx = CoreContext(token="t", data_dir=str(tmp_path), health_fn=_ok)
    ctx.initiatives = _Initiatives()
    ctx.needs = store

    await _care_offer_feedback(ctx, kind=None, candidate_id="c9", accept=True)
    assert await store.levels() == {k: 0.5 for k in NEED_IDS}


async def test_care_offer_feedback_without_needs_is_inert(tmp_path):
    """Unwired store: nothing raises, nothing is recorded."""
    from sora.ipc.handlers.autonomy import _care_offer_feedback
    from sora.ipc.server import CoreContext

    class _Initiatives:
        async def kind_of(self, candidate_id):
            return "care_offer"

    ctx = CoreContext(token="t", data_dir=str(tmp_path), health_fn=_ok)
    ctx.initiatives = _Initiatives()
    # needs is never assigned on this context.
    await _care_offer_feedback(ctx, kind=None, candidate_id="c1", accept=True)


async def test_needs_ipc_bands_only(tmp_path):
    from sora.ipc.server import CoreContext, handle_command
    from sora.protocol.messages import CommandType, Envelope

    async def health() -> bool:
        return True

    store = await _store(tmp_path)
    ctx = CoreContext(token="t", data_dir=str(tmp_path), health_fn=health)
    ctx.needs = store
    reply = await handle_command(
        ctx, Envelope(type=CommandType.NEEDS_GET.value, payload={})
    )
    assert reply.type == "needs.state"
    body = reply.payload
    assert len(body["needs"]) == 8
    # No raw level floats anywhere on the wire.
    import json

    assert "0.5" not in json.dumps(body)


async def test_initiative_decide_feeds_care_needs(tmp_path):
    """Assembly pin: the real IPC command path moves her signals.

    Driving ``_care_offer_feedback`` directly proves the helper works; this
    drives ``handle_command INITIATIVE_DECIDE`` through a REAL InitiativeStore
    so the wiring -- the handler calling the helper at all -- is the thing
    under test. A private helper with no caller is exactly the R5/F1 failure
    mode the architecture doc warns about (mechanism built, nothing reads it).
    """
    from sqlalchemy.ext.asyncio import create_async_engine

    from sora.application.life import InitiativeStore
    from sora.ipc.server import CoreContext, handle_command
    from sora.protocol.messages import CommandType, Envelope
    from sora.store.db import apply_migrations

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'wire.db'}")
    await apply_migrations(engine)
    initiatives = InitiativeStore(engine)
    care = await initiatives.propose(
        kind="care_offer",
        reason="「简历改版」停了约 3 天，要不要我帮你推进这一步？",
        payload={"project_id": "p1", "next_step_id": "s1", "text": "写完项目页"},
        expires_in=timedelta(days=1),
    )
    store = await _store(tmp_path)
    ctx = CoreContext(token="t", data_dir=str(tmp_path), health_fn=_ok)
    ctx.initiatives = initiatives
    ctx.needs = store

    reply = await handle_command(
        ctx,
        Envelope(
            type=CommandType.INITIATIVE_DECIDE.value,
            payload={"candidate_id": care["candidate_id"], "accept": True},
        ),
    )
    assert reply.type == "initiative.state"
    assert reply.payload["state"] == "accepted"

    levels = await store.levels()
    assert levels["connection"] == pytest.approx(0.56)
    assert levels["order"] == pytest.approx(0.56)
    assert (await _last_contributor(store, "connection"))["source"] == "care_offer_accepted"

    # Refusing the next one trims autonomy instead.
    ask = await initiatives.propose(kind="ask", reason="clarify", payload={})
    reply = await handle_command(
        ctx,
        Envelope(
            type=CommandType.INITIATIVE_DECIDE.value,
            payload={"candidate_id": ask["candidate_id"], "accept": False},
        ),
    )
    assert reply.payload["state"] == "rejected"
    levels = await store.levels()
    assert levels["autonomy"] == pytest.approx(0.5)  # an 'ask' refusal is not about her
    assert (await _last_contributor(store, "connection"))["source"] == "care_offer_accepted"


async def test_prompt_contributor_quiet_and_significant(tmp_path):
    from sora.runtime.contributors import needs_signal

    store = await _store(tmp_path)
    quiet = await needs_signal(store, "")
    assert quiet is None  # neutral board contributes nothing

    await store.apply_event(
        deltas={"order": 0.25}, source="e", now_iso="2026-10-12T10:00:00"
    )
    contributed = await needs_signal(store, "")
    assert contributed is not None
    assert "把未决的事收拢" in contributed
    # The framing forbids reading it as user facts.
    assert "不是用户的事实" in contributed

    assert await needs_signal(None, "") is None


def test_band_thresholds():
    assert band_of(0.71) == "high"
    assert band_of(0.7) == "high"
    assert band_of(0.5) == "neutral"
    assert band_of(0.3) == "low"
    assert band_of(0.29) == "low"


def test_workday_load_drift_phases():
    """Only the work phases load the cognitive-load signal (spec §2 decay row).

    The drift term is ``extra={"rest": -0.005}`` for the work phases, so a long
    workday accumulates load instead of recovering. The set is deliberately
    narrow and the boundaries are the point: ``busy`` is an override for a
    booked personal block (not her schedule), and ``off_duty`` is a weekend --
    calling either of them "work" would load a signal for something that is
    not work.
    """
    from sora.app import _workday_load_phase

    for phase in ("working", "overtime"):
        assert _workday_load_phase(phase) is True, phase
    for phase in ("resting", "off_duty", "vacation", "sick_leave", "personal_leave", "busy", ""):
        assert _workday_load_phase(phase) is False, phase


def test_pump_feeds_workday_drift_to_decay():
    """Assembly pin: the pump derives the drift from the phase it just read.

    Without this the helper is a function nothing calls -- exactly the R5/F1
    failure mode (mechanism built, never read). The pin reads the pump body as
    text, the same way test_companion_life pins the pump's location.
    """
    from pathlib import Path

    from sora import app as app_module

    source = Path(app_module.__file__).read_text(encoding="utf-8")
    # The pump is the last def in run_forever, so there is no following def to
    # cut at. Its body ends where run_forever resumes: the next statement at
    # the pump's own indent level (the `_life_snapshot_pump` state dict).
    tail = source.split("async def _life_snapshot_tick", 1)[1]
    pump = tail.split("\n    _life_snapshot_pump", 1)[0]
    # Sanity: the slice really is the pump body, not a short-circuit.
    assert "digest_parts" in pump and "life.snapshot_changed" in pump
    assert "_workday_load_phase(work_phase)" in pump, (
        "the pump no longer derives the load drift from the life phase"
    )
    assert '{"rest": -0.005}' in pump, "the workday drift term is gone"
    assert "needs.decay(now_iso=now_iso, extra=extra)" in pump, (
        "the drift never reaches the decay call"
    )
