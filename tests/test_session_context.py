from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.ports.clock import FakeClock
from sora.runtime.contributors import session_context
from sora.runtime.turn_scope import TurnScope, reset_turn_scope, set_turn_scope
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 11, 20, 14, 0).astimezone(UTC)


@pytest_asyncio.fixture
async def store(tmp_path: Path):
    engine = await create_engine(tmp_path / "session-context.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    yield conversations, engine
    await dispose_engine(engine)


async def _say(
    conversations: ConversationStore,
    conversation_id: str,
    role: str,
    content: str,
    when: datetime,
) -> str:
    message_id = await conversations.insert_message(
        conversation_id=conversation_id, role=role, content=content
    )
    async with conversations._engine.begin() as conn:
        await conn.execute(
            text("UPDATE messages SET created_at = :ts WHERE id = :id"),
            {"ts": when.isoformat(), "id": message_id},
        )
    return message_id


@pytest.mark.asyncio
async def test_a_first_message_says_the_session_is_new(store) -> None:
    conversations, _engine = store
    conversation_id = await conversations.create_conversation()
    scope = TurnScope(conversation_id=conversation_id, message_ids=frozenset())
    token = set_turn_scope(scope)
    try:
        line = await session_context(conversations, FakeClock(NOW), "在吗")
    finally:
        reset_turn_scope(token)
    assert line is not None
    assert "第一句" in line


@pytest.mark.asyncio
async def test_the_turn_s_own_messages_do_not_count_as_history(store) -> None:
    conversations, _engine = store
    conversation_id = await conversations.create_conversation()
    user_id = await _say(conversations, conversation_id, "user", "在吗", NOW)
    scope = TurnScope(
        conversation_id=conversation_id, message_ids=frozenset({user_id})
    )
    token = set_turn_scope(scope)
    try:
        line = await session_context(conversations, FakeClock(NOW), "在吗")
    finally:
        reset_turn_scope(token)
    assert line is not None
    assert "第一句" in line


@pytest.mark.asyncio
async def test_consecutive_unanswered_messages_are_named(store) -> None:
    conversations, _engine = store
    conversation_id = await conversations.create_conversation()
    first = await _say(conversations, conversation_id, "user", "在吗", NOW - timedelta(minutes=5))
    second = await _say(
        conversations, conversation_id, "user", "看这个", NOW - timedelta(minutes=1)
    )
    scope = TurnScope(conversation_id=conversation_id, message_ids=frozenset())
    token = set_turn_scope(scope)
    try:
        line = await session_context(conversations, FakeClock(NOW), "看这个")
    finally:
        reset_turn_scope(token)
    assert line is not None
    assert "连着发了 2 条" in line
    assert "先接住最后那条" in line
    assert first and second


@pytest.mark.asyncio
async def test_the_gap_is_a_band_not_a_clock_reading(store) -> None:
    conversations, _engine = store
    conversation_id = await conversations.create_conversation()
    await _say(
        conversations, conversation_id, "assistant", "早点睡", NOW - timedelta(hours=4)
    )
    scope = TurnScope(conversation_id=conversation_id, message_ids=frozenset())
    token = set_turn_scope(scope)
    try:
        line = await session_context(conversations, FakeClock(NOW), "睡不着")
    finally:
        reset_turn_scope(token)
    assert line is not None
    assert "几个小时前" in line
    assert "14:00" not in line
    assert "4 小时" not in line


@pytest.mark.asyncio
async def test_without_a_turn_scope_nothing_is_contributed(store) -> None:
    conversations, _engine = store
    assert await session_context(conversations, FakeClock(NOW), "在吗") is None
