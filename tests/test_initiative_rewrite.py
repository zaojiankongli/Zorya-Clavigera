"""她先开口的那句话，会按此刻改一改；改不了就用原文（P-117 / 审计 G-11）。

产品规格:132：「内容库用于语气标尺、问候和故障降级，**不强制长期 80% 原样抽句**」。
P-116 之前 `llm_rewrite=True` 的条目**全部不可达**，所以接改写没有意义；
P-116 把**纪念日**与**到期约定**接上之后，其中两条（anniversary.shared / memory.nudge）
的 `llm_rewrite=True` **第一次真的会被触发** —— 这一片才接改写。

契约（本文件钉住）：

- **只改语气，不加事实**：prompt 带着原句、她为什么现在说、当前时间，并要求不新增事实；
- **失败回退原文**：没有模型 / 离线 profile / 抛异常 / 输出为空 / 有换行 / 超过 40 字
  → **一律说原文**，且 **`initiative_rewritten` 标记为 False**（**不许静默失败**）；
- **不需要改写的条目不调模型**（`llm_rewrite=False` 的句子原样说）；
- 改写走**同一条日预算**（一句一次，最多就是当天额度）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore, MessageStatus
from sora.application.initiative_speaker import InitiativeSpeaker
from sora.cognition.relationship import SelfRelationshipStore
from sora.persona.initiatives import INITIATIVES, REWRITE_MAX_CHARS
from sora.ports.clock import FakeClock
from sora.ports.model import ModelChunk
from sora.presence.agenda import AgendaStore
from sora.presence.temporal import TemporalRitualStore
from sora.store import apply_migrations, create_engine, dispose_engine

ANNIVERSARY_LINES = tuple(
    variant
    for item in INITIATIVES
    if item.id == "anniversary.shared"
    for variant in item.variants
)


def local_at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 10, day, hour, minute).astimezone(UTC)


class _FakeModel:
    def __init__(self, profile_id: str = "fake-provider", body: str = "改过的一句。") -> None:
        self.profile_id = profile_id
        self._body = body
        self.calls = 0
        self.prompts: list[dict] = []

    async def stream(self, **kwargs) -> AsyncIterator[ModelChunk]:  # type: ignore[no-untyped-def]
        self.calls += 1
        self.prompts.append(dict(kwargs))
        yield ModelChunk(text=self._body, done=True)


class _FailingModel:
    profile_id = "fake-provider"

    async def stream(self, **kwargs) -> AsyncIterator[ModelChunk]:  # type: ignore[no-untyped-def]
        raise RuntimeError("gateway down")
        yield ModelChunk(text="", done=True)  # pragma: no cover


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "rewrite.db")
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
    agenda = AgendaStore(engine, clock=clock)
    temporal = TemporalRitualStore(engine, clock=clock)
    conversation_id = await conversations.create_conversation(title="对话")
    yield {
        "engine": engine,
        "conversations": conversations,
        "relationship": relationship,
        "clock": clock,
        "agenda": agenda,
        "temporal": temporal,
        "conversation_id": conversation_id,
    }
    await dispose_engine(engine)


async def _anniversary(rig) -> None:
    temporal = rig["temporal"]
    landmark = await temporal.record_landmark(label="一个日子")
    async with rig["engine"].begin() as conn:
        await conn.execute(
            text("UPDATE temporal_landmarks SET occurred_at = :ts WHERE landmark_id = :id"),
            {
                "ts": local_at(23, 14, 0).replace(year=2025).isoformat(),
                "id": landmark["landmark_id"],
            },
        )


async def _speak(rig, *, silence_minutes: int = 60, model=None):
    engine = rig["engine"]
    now = rig["clock"].now()
    at = now - timedelta(minutes=silence_minutes)
    await rig["conversations"].insert_message(
        conversation_id=rig["conversation_id"],
        role="user",
        content="嗯。",
        status=MessageStatus.COMPLETE.value,
    )
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE messages SET created_at = :ts WHERE role = 'user'"),
            {"ts": at.isoformat()},
        )
    speaker = InitiativeSpeaker(
        rig["conversations"],
        rig["relationship"],
        engine,
        clock=rig["clock"],
        agenda=rig["agenda"],
        temporal=rig["temporal"],
        model=model,
        rewrite_deadline_s=5.0,
    )
    return await speaker.maybe_speak_on_tick(last_user_message_at=at.isoformat())


async def test_the_rewritten_line_is_what_she_says(rig) -> None:
    """**改写成功**：说出改写后的句子，并标记 rewritten ✓。"""

    await _anniversary(rig)
    model = _FakeModel()
    spoken = await _speak(rig, model=model)
    assert spoken is not None
    assert spoken["initiative_id"] == "anniversary.shared"
    assert spoken["initiative_rewritten"] is True
    # 两次调用：一次改写、一次送出前复核（复核只否决、不改写）。
    assert model.calls == 2
    assert "复核" in str(model.prompts[1]["system"])
    prompt = model.prompts[0]
    assert prompt["tools"] is None
    # The measured floor: a short ceiling comes back EMPTY on a reasoning
    # gateway (300 and 1200 both did), so the rewrite must leave room.
    assert prompt["limits"].max_output_tokens >= 1500
    assert "原句" in str(prompt["user_text"])
    assert "她为什么现在说这句" in str(prompt["user_text"])
    rows = await rig["conversations"].history(spoken["conversation_id"], limit=5)
    assistant = [row for row in rows if row.role == "assistant"]
    assert assistant and assistant[0].content == "改过的一句。"


async def test_the_offline_profile_says_the_literal_line(rig) -> None:
    """**离线**：不调模型，说原文，标记 False。"""

    await _anniversary(rig)
    spoken = await _speak(rig, model=_FakeModel(profile_id="offline-v1"))
    assert spoken is not None
    assert spoken["initiative_rewritten"] is False
    rows = await rig["conversations"].history(spoken["conversation_id"], limit=5)
    assistant = [row for row in rows if row.role == "assistant"]
    literal = {
        variant
        for item in INITIATIVES
        if item.id == "anniversary.shared"
        for variant in item.variants
    }
    assert assistant and assistant[0].content in literal


async def test_a_failed_rewrite_falls_back_to_the_line(rig) -> None:
    """**失败回退**：抛异常也照常说话，标记 False。"""

    await _anniversary(rig)
    spoken = await _speak(rig, model=_FailingModel())
    assert spoken is not None
    assert spoken["initiative_rewritten"] is False
    rows = await rig["conversations"].history(spoken["conversation_id"], limit=5)
    assistant = [row for row in rows if row.role == "assistant"]
    assert assistant and assistant[0].content in ANNIVERSARY_LINES


@pytest.mark.parametrize(
    "bad",
    ["第一句。\n第二句。", "长" * (REWRITE_MAX_CHARS + 1), "   "],
)
async def test_a_contract_breaking_rewrite_is_rejected(rig, bad: str) -> None:
    """**改坏了就不算**：有换行 / 太长 / 为空 → 原文。"""

    await _anniversary(rig)
    spoken = await _speak(rig, model=_FakeModel(body=bad))
    assert spoken is not None
    assert spoken["initiative_rewritten"] is False, bad


async def test_a_literal_line_is_not_rewritten(rig) -> None:
    """**不需要改写的句子不走改写**（llm_rewrite=False）；唯一一次调用是送出前复核。"""

    model = _FakeModel()
    # silence 60 -> idle.poke (好友/亲密 stage, llm_rewrite=False).
    spoken = await _speak(rig, model=model)
    assert spoken is not None
    assert spoken["initiative_id"] == "idle.poke"
    assert spoken["initiative_rewritten"] is False
    assert model.calls == 1
    assert "复核" in str(model.prompts[0]["system"])
    assert "原句" not in str(model.prompts[0]["user_text"])
