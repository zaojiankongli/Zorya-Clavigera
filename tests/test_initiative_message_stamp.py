"""她先开口的那句话，也要带 Core 自己的时间戳（P-234）。

P-57 让「一条消息的时间在刷新前后不变」，但**只覆盖了跑出来的回复**：
`conversation.message` 事件带 `created_at`，于是气泡用的是行的时间。

**主动开口那条线漏了**：`initiative_speaker._write()` 发出的事件没有 `created_at`，
于是活气泡用**到达时间**，刷新后的历史用**行的时间**——两者**在同一分钟内相等**，
**跨分钟就不等**。这就是 `inner-space` 里那条「偶发红」：一次跑红、下一次绿。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sora.application.conversation import ConversationStore
from sora.application.initiative_speaker import InitiativeSpeaker
from sora.cognition.relationship import SelfRelationshipStore
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine


async def _rig(tmp_path):
    engine = await create_engine(tmp_path / "stamp.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    moment = datetime(2026, 10, 26, 20, 0).astimezone(UTC)
    clock = FakeClock(moment)
    speaker = InitiativeSpeaker(conversations, relationship, engine, clock=clock)
    await conversations.create_conversation(title="对话")
    return engine, conversations, speaker


async def test_the_initiative_event_carries_the_rows_own_stamp(tmp_path) -> None:
    engine, conversations, speaker = await _rig(tmp_path)
    events: list[tuple[str, dict]] = []

    async def emit(kind: str, payload: dict) -> None:
        events.append((kind, payload))

    spoken = await speaker.maybe_speak(emit=emit)
    assert spoken is not None
    message_events = [payload for kind, payload in events if kind == "conversation.message"]
    assert message_events, "she spoke but no message event was emitted"
    payload = message_events[-1]
    assert payload.get("created_at"), (
        "an initiative line without created_at makes the live bubble and the reloaded"
        " history disagree whenever the minute turns between insert and arrival"
    )
    # The row is what a reloaded history will read: ask it for the same stamp.
    history = await conversations.history(
        conversation_id=payload["conversation_id"], limit=10
    )
    rows = [row for row in (history or []) if getattr(row, "id", None) == payload["id"]]
    assert rows, "the message she just said is not in the history"
    assert payload["created_at"] == rows[0].created_at, (
        "the event must carry the row stamp, or the two surfaces disagree"
    )
    await dispose_engine(engine)