"""她先开口时，说得出来为什么（审计 G-11 的 "why" 那一半）。

Design source: character.md 的阶段表 / 「她可以主动」；审计 G-11 的原话：
**「她为什么说这句」是"像人"和"推送"的分界**。引擎早就有一个机器 trigger
（app.launch / idle.long / clock.late…），可它**只活在选择器里**——
用户看到的是凭空出现的一句话，刷新之后连 trigger 都没有了。

这一片把 **why** 落成两件事：

- 一张**声明的理由表**（`TRIGGER_REASONS`，与语料 trigger 一一对应；
  新增 trigger 不写理由 → 契约测试红，而不是悄悄发一句没有来由的话）；
- **理由进消息行**（迁移 0056 的 `initiative_reason` 列）：广播里有、
  刷新后还在、气泡下面显示「她先开口：…」。

本文件钉住：

- **每个语料 trigger 都有理由**，且没有多余条目（双向）；
- 真说一句时：**返回值/广播/历史行**三处都带着同一个理由；
- **回复没有理由**（回复的理由是它回的那句话，不是这一片的事）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.application.initiative_speaker import InitiativeSpeaker
from sora.cognition.relationship import SelfRelationshipStore
from sora.persona.initiatives import INITIATIVES, TRIGGER_REASONS, reason_for_initiative
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

ROOT = Path(__file__).resolve().parents[1]


def local_at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 10, 23, hour, minute).astimezone(UTC)


def test_every_corpus_trigger_has_one_reason_and_no_extras() -> None:
    """**双向契约**：语料里每个 trigger 都有理由；理由表里也没有孤儿条目。"""

    triggers = {item.trigger for item in INITIATIVES}
    assert triggers == set(TRIGGER_REASONS), (
        "a proactive line would fire with no reason, or a reason names no line"
    )
    for trigger, reason in TRIGGER_REASONS.items():
        assert reason.strip(), trigger
        assert "。" in reason or "，" in reason, reason
    # The helper the speaker uses returns the declared sentence, per item.
    for item in INITIATIVES:
        assert reason_for_initiative(item) == TRIGGER_REASONS[item.trigger]


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "reason.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    clock = FakeClock(local_at(9, 0))
    speaker = InitiativeSpeaker(conversations, relationship, engine, clock=clock)
    yield speaker, conversations, engine
    await dispose_engine(engine)


def _item(initiative_id: str):
    return next(item for item in INITIATIVES if item.id == initiative_id)


async def test_the_reason_travels_from_the_picker_to_the_row(rig) -> None:
    """**返回 / 广播 / 历史行**三处都是同一句理由。"""

    speaker, conversations, engine = rig
    await conversations.create_conversation(title="对话")
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE relationship_state SET trust = 0.5, familiarity = 0.1 WHERE id = 1")
        )
    events: list[tuple[str, dict]] = []

    async def emit(kind: str, payload: dict) -> None:
        events.append((kind, payload))

    spoken = await speaker.maybe_speak(emit=emit)
    assert spoken is not None
    item = _item(str(spoken["initiative_id"]))
    assert spoken["initiative_reason"] == TRIGGER_REASONS[item.trigger]

    broadcast = [payload for kind, payload in events if kind == "conversation.message"]
    assert broadcast and broadcast[-1]["initiative_reason"] == spoken["initiative_reason"]

    rows = await conversations.history(str(spoken["conversation_id"]), limit=10)
    assistant = [row for row in rows if row.role == "assistant"]
    assert assistant[0].initiative_reason == spoken["initiative_reason"]


async def test_a_reply_has_no_initiative_reason(rig) -> None:
    """**回复没有理由**：理由属于"她先开口"，不属于每一句话。"""

    speaker, conversations, engine = rig
    conversation_id = await conversations.create_conversation(title="对话")
    await conversations.insert_message(
        conversation_id=conversation_id,
        role="assistant",
        content="在。",
        status="complete",
    )
    rows = await conversations.history(conversation_id, limit=10)
    assert rows[0].initiative_reason is None


def test_the_shell_renders_the_why_under_her_bubble() -> None:
    """**壳真的显示它**：只有带理由的消息才出现这一行。"""

    pane = (ROOT / "shell" / "src" / "components" / "ChatPane.vue").read_text(encoding="utf-8")
    assert 'data-testid="chat-initiative-reason"' in pane
    assert "row.message.initiative_reason" in pane
    assert "她先开口" in pane
    companion = (ROOT / "shell" / "src" / "composables" / "useCompanion.ts").read_text(
        encoding="utf-8"
    )
    assert "initiative_reason?: string | null;" in companion
