# 约定跟进闭环（Starlit shared_agreements 借题）：她跟进过的约定留下审计
# 标记，且不再被重复提醒。承诺已在 prospective_intentions（ADR §5），
# due_at 提醒闭环已存在；本片补「确实跟进过」的 followed_up_at 与跟进后
# 停止产出提醒候选。

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore, MessageStatus
from sora.application.initiative_speaker import InitiativeSpeaker
from sora.cognition.prospective import ProspectiveStore
from sora.cognition.relationship import SelfRelationshipStore
from sora.ports.clock import DUE_GRACE, FakeClock
from sora.presence.agenda import AgendaStore
from sora.presence.temporal import TemporalRitualStore
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]


def local_at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 10, day, hour, minute).astimezone(UTC)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "followup.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def test_mark_followed_up_is_idempotent(engine) -> None:
    clock = FakeClock(local_at(23, 14, 0))
    store = ProspectiveStore(engine, clock=clock)
    saved = await store.remember(
        cue="整理照片", action="一起整理", due_at=local_at(22, 14, 0).isoformat(),
        source_evidence_id="ev1",
    )
    iid = saved["intention_id"]
    await store.mark_followed_up(iid)
    first = (await store.get(iid))["followed_up_at"]
    assert first is not None
    clock.advance(minutes=30)
    await store.mark_followed_up(iid)
    assert (await store.get(iid))["followed_up_at"] == first


async def test_a_closed_intention_is_not_marked(engine) -> None:
    store = ProspectiveStore(engine, clock=FakeClock(local_at(23, 14, 0)))
    saved = await store.remember(cue="c", action="a", source_evidence_id="ev1")
    iid = saved["intention_id"]
    await store.complete(iid)
    await store.mark_followed_up(iid)
    assert (await store.get(iid))["followed_up_at"] is None


async def test_due_intentions_skip_the_followed_up(engine) -> None:
    clock = FakeClock(local_at(23, 14, 0))
    store = ProspectiveStore(engine, clock=clock)
    due = (clock.now() - timedelta(hours=1)).isoformat()
    kept = await store.remember(cue="还没跟进", action="a", due_at=due, source_evidence_id="ev1")
    done = await store.remember(cue="已经跟进", action="a", due_at=due, source_evidence_id="ev2")
    await store.mark_followed_up(done["intention_id"])
    rows = await store.due_intentions(now=clock.now().isoformat(), grace=DUE_GRACE)
    ids = {row["intention_id"] for row in rows}
    assert kept["intention_id"] in ids
    assert done["intention_id"] not in ids, "跟进过的约定还在被重复提醒"


# --- speaker 级：跟进一句真的说出口后才标记 ------------------------------------


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "followup-speaker.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE relationship_state SET trust = 0.7, familiarity = 0.4 WHERE id = 1")
        )
    clock = FakeClock(local_at(23, 14, 0))
    intentions = ProspectiveStore(engine, clock=clock)
    speaker = InitiativeSpeaker(
        conversations, relationship, engine, clock=clock,
        agenda=AgendaStore(engine, clock=clock),
        temporal=TemporalRitualStore(engine, clock=clock),
        intentions=intentions,
    )
    cid = await conversations.create_conversation(title="对话")
    yield engine, conversations, speaker, intentions, cid
    await dispose_engine(engine)


async def test_speaking_a_commitment_marks_it_followed_up(rig) -> None:
    engine, conversations, speaker, intentions, cid = rig
    now = speaker._clock.now()  # type: ignore[attr-defined]
    saved = await intentions.remember(
        cue="整理那个东西", action="整理",
        due_at=(now - timedelta(days=1)).isoformat(), source_evidence_id="ev1",
    )
    at = now - timedelta(minutes=60)
    await conversations.insert_message(
        conversation_id=cid, role="user", content="嗯。", status=MessageStatus.COMPLETE.value
    )
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE messages SET created_at = :ts WHERE role = 'user'"),
            {"ts": at.isoformat()},
        )
    spoken = await speaker.maybe_speak_on_tick(last_user_message_at=at.isoformat())
    assert spoken is not None
    assert spoken["initiative_id"] == "memory.nudge"
    assert (await intentions.get(saved["intention_id"]))["followed_up_at"] is not None


def test_the_runtime_wires_intentions_into_the_speaker() -> None:
    source = (REPO / "core" / "src" / "sora" / "app.py").read_text(encoding="utf-8")
    construction = source.split("speaker = InitiativeSpeaker(", 1)[1].split("\n    )", 1)[0]
    assert "intentions=intentions" in construction