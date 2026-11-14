from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.cognition.commit import CognitiveCommitter
from sora.cognition.emotion import AppraisalEmotionStore
from sora.cognition.relationship import SelfRelationshipStore
from sora.cognition.store import CognitionStore
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


class SilentModel:
    profile_id = "realtime-conversation-test"
    supports_tools = False

    async def stream(self, *, system, history, user_text, tools=None):  # noqa: ANN001
        from sora.ports.model import ModelChunk

        yield ModelChunk(text="", done=True)


@pytest.fixture
async def store(tmp_path: Path):
    engine = await create_engine(tmp_path / "t.db")
    await apply_migrations(engine)
    try:
        yield ConversationStore(engine), engine
    finally:
        await dispose_engine(engine)


async def _controller(store, engine) -> RunController:
    return RunController(
        store,
        SilentModel(),
        emit=_noop_emit,
        cognition=CognitionStore(engine),
        emotion=AppraisalEmotionStore(engine),
        relationship=SelfRelationshipStore(engine),
        committer=CognitiveCommitter(engine),
    )


async def _noop_emit(kind: str, payload: dict) -> None:
    del kind, payload


@pytest.mark.asyncio
async def test_two_exchanges_stay_in_one_conversation(store) -> None:
    conversations, engine = store
    controller = await _controller(conversations, engine)
    conversation_id = await conversations.create_conversation()

    await controller.commit_external_exchange(
        conversation_id=conversation_id, user_text="今天过得怎么样", assistant_text="还行。"
    )
    await controller.commit_external_exchange(
        conversation_id=conversation_id, user_text="明天呢", assistant_text="不知道。"
    )

    rows = await conversations.history(conversation_id, limit=50)
    assert [row.content for row in rows] == ["今天过得怎么样", "还行。", "明天呢", "不知道。"]
    async with engine.connect() as conn:
        total = (
            await conn.execute(text("SELECT COUNT(*) FROM conversations"))
        ).scalar_one()
    assert total == 1, "a second conversation means the exchange lost its owner again"


@pytest.mark.asyncio
async def test_exchange_writes_assistant_evidence(store) -> None:
    conversations, engine = store
    controller = await _controller(conversations, engine)
    conversation_id = await conversations.create_conversation()

    await controller.commit_external_exchange(
        conversation_id=conversation_id, user_text="你好", assistant_text="你好呀。"
    )

    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT kind, source, content FROM interaction_evidence "
                    "WHERE kind = 'assistant_turn'"
                )
            )
        ).all()
    assert len(rows) == 1
    assert rows[0].source == "omni-realtime"
    assert "你好呀" in rows[0].content


@pytest.mark.asyncio
async def test_missing_conversation_id_still_creates_one(store) -> None:
    """Old clients do not send an id; the fallback is the old behaviour, stated."""

    conversations, engine = store
    controller = await _controller(conversations, engine)
    result = await controller.commit_external_exchange(
        conversation_id=None, user_text="喂", assistant_text="在。"
    )
    assert result["conversation_id"]


@pytest.mark.asyncio
async def test_realtime_turn_context_carries_a_retrieved_fact(store) -> None:
    conversations, engine = store
    cognition = CognitionStore(engine)
    controller = RunController(
        conversations,
        SilentModel(),
        emit=_noop_emit,
        cognition=cognition,
        committer=CognitiveCommitter(engine),
    )
    evidence = await cognition.append_evidence(content="我喜欢喝咖啡", source="test")
    await cognition.upsert_assertion(
        subject="user", predicate="likes", object="咖啡", source_evidence_id=evidence
    )

    # 这是检索器认得的问法；「我喜欢喝什么」会被查询解析判成弃权，走的是
    # 被动触发通道，两条路径在同一段里都有测试外的读数记录。
    note = await controller.realtime_turn_context("喜欢什么")
    assert note is not None
    assert "咖啡" in note


@pytest.mark.asyncio
async def test_realtime_turn_context_is_quiet_without_a_question(store) -> None:
    conversations, engine = store
    controller = await _controller(conversations, engine)
    assert await controller.realtime_turn_context("   ") is None
