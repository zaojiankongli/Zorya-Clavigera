"""她记得你提过、还没定日子的事（P-128 / memory.recall_pending）。

标尺里有两条「回忆」：一条是**定过日子的承诺**（memory.pending_commitment，
P-116 已接），另一条是**你随口说过、没有日期的愿望**——「你上次说想去那家店，
后来去了吗？」。后者此前**没有任何路径会说出来** ✗：同一条 agenda 投影里，
有 due_at 的行被 nudge 捡走，没 due_at 的行谁都不读。

这一片：`_recall_candidate` 从**同一份** agenda 投影里读**没有日期、且已经放了
至少 24 小时**的 intention ✓（「后来」得真的过去了 ✓），走和别的候选一样的
阶段门 / 日额度 / 冷却 / episode 去重 ✓，四要素照旧落在消息行上 ✓
（`relates_to` 是行 id、`relates_to_text` 是那句话本身 ✓）。

本文件钉住：

- 两天前写下、没有日期的愿望 → 说一句 memory.recall_pending，四要素带着原文 ✓；
- 一小时前写下的 → **不说** ✓（负对照：不是"看到就问"）；
- 定过日子的 → 仍归 commitment nudge ✓（两条回忆不会互相抢）；
- agenda 的投影真的带 `created_at` ✓（年龄是从这里读的）。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore, MessageStatus
from sora.application.initiative_speaker import RECALL_MIN_AGE_HOURS, InitiativeSpeaker
from sora.cognition.relationship import SelfRelationshipStore
from sora.ports.clock import FakeClock
from sora.presence.agenda import AgendaStore
from sora.presence.temporal import TemporalRitualStore
from sora.store import apply_migrations, create_engine, dispose_engine


def local_at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 10, day, hour, minute).astimezone(UTC)


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "recall.db")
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
    speaker = InitiativeSpeaker(
        conversations,
        relationship,
        engine,
        clock=clock,
        agenda=AgendaStore(engine, clock=clock),
        temporal=TemporalRitualStore(engine, clock=clock),
    )
    conversation_id = await conversations.create_conversation(title="对话")
    yield {
        "engine": engine,
        "conversations": conversations,
        "speaker": speaker,
        "clock": clock,
        "conversation_id": conversation_id,
    }
    await dispose_engine(engine)


async def _intention(rig, *, cue: str, age_hours: float, due_at: str | None = None) -> str:
    created = rig["clock"].now() - timedelta(hours=age_hours)
    async with rig["engine"].begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO prospective_intentions (intention_id, cue, action, due_at, "
                "status, source_evidence_id, created_at, updated_at) VALUES "
                "(:iid, :cue, '去', :due, 'open', 'ev1', :ts, :ts)"
            ),
            {
                "iid": "i-recall",
                "cue": cue,
                "due": due_at,
                "ts": created.isoformat(),
            },
        )
    return "i-recall"


async def _speak(rig, *, silence_minutes: int = 60):
    now = rig["clock"].now()
    at = now - timedelta(minutes=silence_minutes)
    await rig["conversations"].insert_message(
        conversation_id=rig["conversation_id"],
        role="user",
        content="嗯。",
        status=MessageStatus.COMPLETE.value,
    )
    async with rig["engine"].begin() as conn:
        await conn.execute(
            text("UPDATE messages SET created_at = :ts WHERE role = 'user'"),
            {"ts": at.isoformat()},
        )
    events: list[tuple[str, dict]] = []

    async def emit(kind: str, payload: dict) -> None:
        events.append((kind, payload))

    spoken = await rig["speaker"].maybe_speak_on_tick(
        last_user_message_at=at.isoformat(), emit=emit
    )
    return spoken, events


async def test_the_agenda_item_carries_its_age(rig) -> None:
    """The age is read from here; without it the trigger could only guess."""

    await _intention(rig, cue="想去那家店", age_hours=48)
    view = await rig["speaker"]._agenda.view(now=rig["clock"].now())
    item = next(i for i in view["items"] if i["kind"] == "intention")
    assert item["created_at"], "the agenda projection lost the intention age"


async def test_an_old_undated_plan_is_asked_about_again(rig) -> None:
    intention_id = await _intention(rig, cue="想去那家店", age_hours=48)
    spoken, events = await _speak(rig)
    assert spoken is not None
    assert spoken["initiative_id"] == "memory.recall"
    assert spoken["initiative_relates_to"] == intention_id
    assert spoken["initiative_relates_to_text"] == "想去那家店"
    assert spoken["initiative_wanted_outcome"]

    broadcast = [p for kind, p in events if kind == "conversation.message"][-1]
    assert broadcast["initiative_relates_to_text"] == "想去那家店"


async def test_a_plan_from_an_hour_ago_is_not_a_recollection(rig) -> None:
    """Negative control: "later" has to have actually passed."""

    await _intention(rig, cue="想去那家店", age_hours=1)
    spoken, _events = await _speak(rig)
    assert spoken is not None
    assert spoken["initiative_id"] == "idle.poke", (
        "a fresh plan was treated as a memory; the 24h floor is the point"
    )
    assert spoken["initiative_relates_to"] is None


async def test_a_dated_commitment_stays_with_the_nudge(rig) -> None:
    """Two recollections, two triggers: the dated one must not become a recall."""

    due = rig["clock"].now() - timedelta(days=1)
    await _intention(rig, cue="整理那个东西", age_hours=72, due_at=due.isoformat())
    spoken, _events = await _speak(rig)
    assert spoken is not None
    assert spoken["initiative_id"] == "memory.nudge"


def test_the_floor_is_a_declared_constant() -> None:
    assert RECALL_MIN_AGE_HOURS == 24

async def test_the_same_plan_is_asked_about_only_once(rig) -> None:
    """Episode dedupe: a recollection that has been said is not repeated.

    The clock advances past the 45-minute cooldown first; without that the
    second call would be quiet for a DIFFERENT reason and the assertion would
    pass without ever exercising the episode.
    """

    await _intention(rig, cue="想去那家店", age_hours=48)
    first, _events = await _speak(rig)
    assert first is not None and first["initiative_id"] == "memory.recall"
    rig["clock"].advance(minutes=60)
    second, _events2 = await _speak(rig)
    assert second is not None, "the cooldown should have passed after 60 minutes"
    assert second["initiative_id"] != "memory.recall", (
        "the same undated plan was raised twice; episode dedupe did not hold"
    )