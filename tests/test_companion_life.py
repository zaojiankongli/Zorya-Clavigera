"""Her own life: workday phases, overrides, interests, relationship stages,
and the CLOSE-stage care-offer channel.

Design: docs/compose/spec/companion-life-slice-20261012.md. The no-body rule
is load-bearing here: phases speak availability vocabulary only (在忙/休息),
never bodily sensation (发烧/累) -- the summary strings are asserted against
the bodily-token vocabulary from the persona registry so this store can
never become a body-claim factory. The care offer is the sanctioned
"she asks, you answer" channel: it unlocks by relationship stage and
proposes on stalled USER/SHARED steps only.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from sora.cognition.relationship import relationship_stage
from sora.persona.registry import reply_claims_lived_experience
from sora.presence.companion_life import CompanionLifeStore

# ---------------------------------------------------------------------------
# Relationship stages (§2)
# ---------------------------------------------------------------------------


def test_stage_ladder_starts_at_friend() -> None:
    """The stored initial pair (0.5/0.1) must be 朋友 -- we begin as friends."""
    assert relationship_stage(0.5, 0.1) == "朋友"
    assert relationship_stage(0.4, 0.2) == "新识"
    assert relationship_stage(0.7, 0.4) == "挚友"
    assert relationship_stage(0.8, 0.6) == "默契"
    # Trust alone is not closeness: high trust with thin shared history
    # stays 朋友 -- 挚友 needs BOTH trust and accumulated familiarity.
    assert relationship_stage(0.9, 0.2) == "朋友"


async def test_relationship_payload_and_snippet_carry_stage(tmp_path):
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'rel.db'}")
    from sora.store.db import apply_migrations

    await apply_migrations(engine)
    from sora.cognition.relationship import SelfRelationshipStore

    store = SelfRelationshipStore(engine)
    rel = await store.relationship()
    assert rel["stage"] == "朋友"
    snippet = await store.prompt_snippet()
    assert "关系阶段：朋友" in snippet
    await store.ingest_user_signal("谢谢你")
    rel = await store.relationship()
    assert isinstance(rel["stage"], str)
    await engine.dispose()


# ---------------------------------------------------------------------------
# Life phases + overrides (§1)
# ---------------------------------------------------------------------------


async def _life(tmp_path) -> CompanionLifeStore:
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'life.db'}")
    from sora.store.db import apply_migrations

    await apply_migrations(engine)
    store = CompanionLifeStore(engine)
    await store.ensure_schema()
    return store


@pytest.mark.parametrize(
    ("when", "expected"),
    [
        (datetime(2026, 10, 12, 10, 0), "working"),  # Monday inside 09-18
        (datetime(2026, 10, 12, 20, 0), "overtime"),  # within 5h past window
        (datetime(2026, 10, 12, 23, 30), "resting"),
        (datetime(2026, 10, 10, 10, 0), "off_duty"),  # Saturday
    ],
)
async def test_derived_phases_follow_local_clock(tmp_path, when, expected):
    store = await _life(tmp_path)
    phase = await store.derive_life_state(when)
    assert phase.phase == expected
    # Availability vocabulary only: no summary may trip the persona fences.
    assert reply_claims_lived_experience(phase.summary) is None


async def test_override_eclipses_phase_and_expires_by_time(tmp_path):
    store = await _life(tmp_path)
    await store.set_override(
        kind="sick_leave",
        note="重感冒",
        until=datetime(2026, 10, 12, 18, 0),
    )
    phase = await store.derive_life_state(datetime(2026, 10, 12, 10, 0))
    assert phase.phase == "sick_leave"
    assert "病假" in phase.summary
    # The note stays a UI field -- folding it into the summary would make
    # her SAY a bodily state (重感冒 trips the persona fence); vocabulary
    # summaries only.
    assert phase.override_note == "重感冒"
    assert "重感冒" not in phase.summary
    # The summary states a schedule fact; it must not claim the body.
    assert reply_claims_lived_experience(phase.summary) is None
    # Past the expiry the override reads as absent -- time function, no write.
    phase_after = await store.derive_life_state(datetime(2026, 10, 12, 19, 0))
    assert phase_after.phase == "overtime"

    await store.clear_override()
    phase_cleared = await store.derive_life_state(datetime(2026, 10, 12, 10, 0))
    assert phase_cleared.phase == "working"


async def test_workday_window_respected(tmp_path):
    store = await _life(tmp_path)
    status = await store.set_workday(start="11:00", end="12:00")
    assert status["workday"] == {"start": "11:00", "end": "12:00"}
    phase = await store.derive_life_state(datetime(2026, 10, 12, 11, 30))
    assert phase.phase == "working"
    phase = await store.derive_life_state(datetime(2026, 10, 12, 10, 30))
    assert phase.phase == "resting"
    with pytest.raises(ValueError):
        await store.set_workday(start="25:00", end="18:00")


async def test_interests_grow_when_touched(tmp_path):
    store = await _life(tmp_path)
    created = await store.add_interest(label="给概念起名", kind="hobby")
    assert created["label"] == "给概念起名"
    for _ in range(3):
        await store.touch_interest(label="给概念起名")
    status = await store.status(datetime(2026, 10, 12, 10, 0))
    assert status["interests"][0]["strength"] == 4  # 1 at add + 3 touches
    assert await store.touch_interest(label="不存在的") is None
    with pytest.raises(ValueError):
        await store.add_interest(label="x", kind="sport")  # undeclared kind


# ---------------------------------------------------------------------------
# Care offers (§3): stage-gated, user/shared steps only
# ---------------------------------------------------------------------------


class _Initiatives:
    """Minimal InitiativeStore double: record proposals, report payloads."""

    def __init__(self) -> None:
        self.proposed: list[dict] = []

    async def candidate_payloads(self, kind: str):
        return [p["payload"] for p in self.proposed if p["kind"] == kind]

    async def propose(self, *, kind, reason, payload=None, **kwargs):
        row = {
            "candidate_id": f"c{len(self.proposed)}",
            "kind": kind,
            "reason": reason,
            "payload": payload or {},
            **kwargs,
        }
        self.proposed.append(row)
        return row


class _Activity:
    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows

    async def stalled_next_steps(self, *, now, idle_for, owner=None):
        if owner is None:
            return self._rows
        return [r for r in self._rows if r.get("owner") == owner]


class _Relationship:
    def __init__(self, stage: str) -> None:
        self._stage = stage

    async def relationship(self):
        return {"stage": self._stage, "trust": 0.7, "familiarity": 0.4}


def _step(owner: str, *, step_id: str = "s1", with_source: bool = True) -> dict:
    return {
        "next_step_id": step_id,
        "project_id": "p1",
        "title": "简历改版",
        "text": "把项目一页写完",
        "source_evidence_id": "ev1" if with_source else None,
        "updated_at": "2026-10-01T00:00:00",
        "owner": owner,
    }


async def test_care_offer_unlocks_at_close_stage_only():
    from sora.application.life_loop import run_care_offer_producer

    now = datetime(2026, 10, 12, 10, 0)
    steps = [_step("shared"), _step("user", step_id="s2")]
    for stage in ("新识", "朋友"):
        initiatives = _Initiatives()
        report = await run_care_offer_producer(
            now=now,
            initiatives=initiatives,
            activity=_Activity(steps),
            relationship=_Relationship(stage),
        )
        assert report.proposed == 0  # below CLOSE: no offers, ever

    initiatives = _Initiatives()
    report = await run_care_offer_producer(
        now=now,
        initiatives=initiatives,
        activity=_Activity(steps),
        relationship=_Relationship("挚友"),
    )
    assert report.proposed == 2
    assert all(c["kind"] == "care_offer" for c in initiatives.proposed)
    assert "帮你推进" in initiatives.proposed[0]["reason"]
    # Source lineage rides along: forgetting the evidence retires the offer.
    assert initiatives.proposed[0]["source_evidence_id"] == "ev1"


async def test_care_offer_skips_her_own_projects_and_lineageless_steps():
    from sora.application.life_loop import run_care_offer_producer

    steps = [
        _step("companion"),  # her own project: autonomy path owns it
        _step("shared", with_source=False),  # no lineage: user's direct matter
    ]
    initiatives = _Initiatives()
    report = await run_care_offer_producer(
        now=datetime(2026, 10, 12, 10, 0),
        initiatives=initiatives,
        activity=_Activity(steps),
        relationship=_Relationship("默契"),
    )
    assert report.proposed == 0


async def test_stalled_producer_now_scopes_to_companion(tmp_path):
    """B3's stalled kind feeds the autonomy executor (companion-only gate);
    proposing non-companion stalls there was noise that could only die at
    the gate. The query now scopes to companion; the care channel covers
    the rest."""
    from sora.application.life_loop import run_life_producers

    initiatives = _Initiatives()
    await run_life_producers(
        now=datetime(2026, 10, 12, 10, 0),
        initiatives=initiatives,
        activity=_Activity([_step("user"), _step("companion")]),
    )
    assert [p["payload"]["next_step_id"] for p in initiatives.proposed] == ["s1"]
    # and that one candidate came from the companion step
    assert initiatives.proposed[0]["kind"] == "project_next_step_stalled"


# ---------------------------------------------------------------------------
# IPC surface (§1.3)
# ---------------------------------------------------------------------------


async def test_life_ipc_roundtrip(tmp_path):
    from sora.ipc.server import CoreContext, handle_command
    from sora.protocol.messages import CommandType, Envelope

    async def health() -> bool:
        return True

    store = await _life(tmp_path)
    ctx = CoreContext(token="t", data_dir=str(tmp_path), health_fn=health)
    ctx.companion_life = store

    reply = await handle_command(
        ctx, Envelope(type=CommandType.LIFE_STATUS.value, payload={})
    )
    assert reply.type == "life.state"
    assert reply.payload["life"]["phase"] in (
        "working",
        "overtime",
        "resting",
        "off_duty",
    )

    reply = await handle_command(
        ctx,
        Envelope(
            type=CommandType.LIFE_OVERRIDE_SET.value,
            payload={"kind": "vacation", "note": "回老家", "days": 2},
        ),
    )
    assert reply.payload["life"]["phase"] == "vacation"

    reply = await handle_command(
        ctx, Envelope(type=CommandType.LIFE_OVERRIDE_CLEAR.value, payload={})
    )
    assert reply.payload["life"]["phase"] != "vacation"

    reply = await handle_command(
        ctx,
        Envelope(
            type=CommandType.LIFE_INTEREST_ADD.value,
            payload={"label": "整理旧对话", "kind": "hobby"},
        ),
    )
    assert reply.payload["life"]["interests"][0]["label"] == "整理旧对话"

    bad = await handle_command(
        ctx,
        Envelope(type=CommandType.LIFE_OVERRIDE_SET.value, payload={"kind": "mood"}),
    )
    assert bad.type == "error"


# ---------------------------------------------------------------------------
# Prompt consumption (§1.4)
# ---------------------------------------------------------------------------


async def test_self_life_prompt_gains_one_availability_line():
    from sora.persona.registry import SELF_LIFE_TEXT
    from sora.runtime import contributors

    class _FakeLife:
        async def derive_life_state(self, now):
            from sora.presence.companion_life import LifePhase

            return LifePhase(
                phase="overtime",
                summary="过了下班点还在收尾",
                override=None,
                override_note=None,
                override_until=None,
            )

    # Contributor functions take their stores explicitly (§A4) -- no
    # controller construction needed for the unit under test.
    contributed = await contributors.self_life(_FakeLife(), "")
    assert contributed.startswith(SELF_LIFE_TEXT)
    assert "当前生活状态" in contributed
    # Exactly one availability line was appended -- the self-life block's
    # budget discipline (a second block once evicted user memories, 11.4).
    added = contributed[len(SELF_LIFE_TEXT) :].strip("\n")
    assert added.count("\n") == 0
    # The ADDED line stays inside the fences (the static block itself
    # contains the deliberate "我没有身体" declaration, which the reply
    # fence matches by design -- fences judge replies, not prompts).
    assert reply_claims_lived_experience(added) is None

    # No life store: the static block ships unchanged.
    assert await contributors.self_life(None, "") == SELF_LIFE_TEXT


# ---------------------------------------------------------------------------
# Reflection pass (v2.1 §7): the four defects the first cut shipped with
# ---------------------------------------------------------------------------


def test_snapshot_event_is_declared_in_the_protocol():
    """life.snapshot_changed was emitted but never declared -- the shell
    received an event outside the EventType contract. The enum IS the
    contract; an undeclared emission is a wire-surface drift."""
    from sora.protocol.messages import EventType

    assert EventType("life.snapshot_changed") is not None


def test_snapshot_pump_lives_outside_the_autonomy_heartbeat():
    """The pump sat inside _life_tick, and the heartbeat is OFF by default
    (AutonomyPolicy.enabled=False): presence pushes would never fire for a
    default install. The pin: the pump function is named and defined
    OUTSIDE the tick body, and startup creates its own task unconditionally
    while the heartbeat stays gated."""
    source = (Path(__file__).resolve().parents[1] / "core" / "src" / "sora" / "app.py").read_text(
        encoding="utf-8"
    )
    tick_body = source.split("async def _life_tick")[1].split("async def _life_snapshot_tick")[0]
    assert "snapshot_changed" not in tick_body
    assert "async def _life_snapshot_tick" in source
    startup = source.split("logger.info(\"starting core providers=")[1]
    assert "life-snapshot-pump" in startup
    # and the heartbeat gate is still conditional (autonomy stays opt-in)
    assert "if heartbeat_should_run(" in startup


def test_producer_requires_resolve_from_ctx():
    """The first cut registered producers with closures -- requires= was
    dead code. Declarative deps must actually flow: the handler receives
    exactly the ctx attributes named, and a missing required store skips
    the producer."""
    from datetime import datetime as _dt

    from sora.application.producers import ProducerRegistry, ProducerSpec

    calls: list[dict] = []

    async def handler(now, alpha, beta):  # type: ignore[no-untyped-def]
        calls.append({"now": now, "alpha": alpha, "beta": beta})
        return None

    class _Ctx:
        alpha = "A"
        beta = "B"

    registry = ProducerRegistry().register(
        ProducerSpec(
            producer_id="probe", handler=handler, requires=("alpha", "beta")
        )
    )
    resolved = registry.resolve(_Ctx())
    assert len(resolved) == 1
    _spec, deps = resolved[0]
    assert deps == {"alpha": "A", "beta": "B"}

    import asyncio

    asyncio.run(handler(_dt(2026, 10, 12), **deps))
    assert calls[0] == {"now": _dt(2026, 10, 12), "alpha": "A", "beta": "B"}

    class _MissingBeta:
        alpha = "A"

    assert registry.resolve(_MissingBeta()) == []  # missing store skips, no raise


def test_app_registers_producers_with_declared_requires():
    """The real assembly uses requires (not closures) -- otherwise the
    registry's dependency checking never runs in production."""
    source = (Path(__file__).resolve().parents[1] / "core" / "src" / "sora" / "app.py").read_text(
        encoding="utf-8"
    )
    assert 'requires=("initiatives", "intentions", "activity")' in source
    # care_offer carries the needs store too: double gate needs the levels.
    assert 'requires=("initiatives", "activity", "relationship", "needs")' in source


def test_life_handlers_do_not_import_back_into_server():
    """Domain handler modules must not import from server.py -- the
    dependency arrow is server -> handlers, or the table dispatch gains a
    cycle that only shows up under a specific import order."""
    handlers_dir = (
        Path(__file__).resolve().parents[1] / "core" / "src" / "sora" / "ipc" / "handlers"
    )
    for module in handlers_dir.glob("*.py"):
        text = module.read_text(encoding="utf-8")
        assert "from sora.ipc.server import" not in text, module.name
