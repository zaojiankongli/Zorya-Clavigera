"""Needs signal layer: eight regulation signals, event-driven movement,
decay-to-neutral, the care double gate, prompt projection and IPC.

Design: docs/compose/spec/needs-signal-slice-20261012.md. The no-body and
no-demand disciplines are load-bearing: vocabulary lines are asserted
against the persona fences, and the IPC view carries bands -- never raw
levels -- so the shell cannot render a score.
"""

from __future__ import annotations

from datetime import datetime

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
