"""人回来了，她先认一句（P-120 / 审计 G-11 的 presence.return）。

`presence.return` 是语料里最像"人"的一条：不是"到点了"，是"**你回来了**"。
此前它**没有任何入口** ✗（P-115 量到 10/15 不可达 ✓；P-116/118 之后只剩它这类）。

这一片的形状与钟点行不同：它**由回合触发** ✓——人回来的唯一可观测时刻，就是
沉默之后的第一条消息 ✓。那句话写在**回复之前** ✓，所以顺序是
「你：回来了？」→「她：你走了好几个小时。」→「她：答你的话」 ✓。

边界（本文件钉住）：

- **15 分钟以下不认**（那是"接着说"，不是"回来" ✓）；
- **一整天以上不认**（「你走了好几个小时」对一周的沉默是假话 ✓，那是降温/absent 的活 ✓）；
- **一天只认一次**（一天回来五次是正常的 ✓，人不每次都播报 ✓）；
- **写在回复前** ✓（历史顺序 ✓）；
- **带 P-114 的理由行** ✓（`TRIGGER_REASONS["presence.return"]` ✓）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore, RunStatus
from sora.application.initiative_speaker import InitiativeSpeaker
from sora.cognition.relationship import SelfRelationshipStore
from sora.persona.initiatives import INITIATIVES, TRIGGER_REASONS
from sora.ports.clock import FakeClock
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

RETURN_LINES = tuple(
    variant for item in INITIATIVES if item.id == "return.long" for variant in item.variants
) + tuple(
    variant for item in INITIATIVES if item.id == "return.short" for variant in item.variants
)


def local_at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 10, day, hour, minute).astimezone(UTC)


class _FastModel:
    profile_id = "offline-v1"
    supports_tools = False

    async def stream(self, **kwargs) -> AsyncIterator[ModelChunk]:  # type: ignore[no-untyped-def]
        yield ModelChunk(text="在。", done=True)


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "return.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    clock = FakeClock(local_at(23, 14, 0))
    speaker = InitiativeSpeaker(conversations, relationship, engine, clock=clock)
    events: list[tuple[str, dict]] = []

    async def emit(kind: str, payload: dict) -> None:
        events.append((kind, payload))

    controller = RunController(
        conversations,
        _FastModel(),
        emit,
        clock=clock,
        relationship=relationship,
        initiative_speaker=speaker,
    )
    conversation_id = await conversations.create_conversation(title="对话")
    yield {
        "engine": engine,
        "conversations": conversations,
        "clock": clock,
        "controller": controller,
        "conversation_id": conversation_id,
        "events": events,
    }
    await dispose_engine(engine)


async def _stamp(engine, moment: datetime) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE messages SET created_at = :ts"),
            {"ts": moment.isoformat()},
        )


async def _wait_terminal(conversations: ConversationStore, run_id: str) -> None:
    for _ in range(400):
        run = await conversations.get_run(run_id)
        if run is not None and run.status in {
            RunStatus.COMPLETE.value,
            RunStatus.CANCELLED.value,
            RunStatus.ERROR.value,
        }:
            return
        await __import__("asyncio").sleep(0.01)
    raise TimeoutError("run did not finish")


async def _turn(rig, text_content: str = "在吗") -> list:
    controller = rig["controller"]
    started = await controller.send(conversation_id=rig["conversation_id"], text=text_content)
    await _wait_terminal(rig["conversations"], started["run_id"])
    return await rig["conversations"].history(rig["conversation_id"], limit=10)


async def test_a_return_after_hours_is_greeted_before_the_answer(rig) -> None:
    clock: FakeClock = rig["clock"]
    rows = await _turn(rig)
    assert [row.role for row in rows if row.role == "assistant"] == ["assistant"]
    await _stamp(rig["engine"], clock.now())
    clock.advance(minutes=180)
    rows = await _turn(rig, "我回来了")
    assistants = [row for row in rows if row.role == "assistant"]
    # Newest first: this turn's answer, then the greeting (written before it),
    # then the first turn's answer.
    assert len(assistants) == 3
    assert assistants[0].content == "在。"
    assert assistants[0].produced_by != "initiative"
    assert assistants[1].produced_by == "initiative"
    assert assistants[1].content in RETURN_LINES
    assert assistants[1].initiative_reason == TRIGGER_REASONS["presence.return"]


async def test_a_short_pause_is_not_a_return(rig) -> None:
    clock: FakeClock = rig["clock"]
    await _turn(rig)
    await _stamp(rig["engine"], clock.now())
    clock.advance(minutes=5)
    rows = await _turn(rig, "对了")
    assert [row for row in rows if row.produced_by == "initiative"] == []


async def test_a_whole_day_away_is_not_a_greeting(rig) -> None:
    clock: FakeClock = rig["clock"]
    await _turn(rig)
    await _stamp(rig["engine"], clock.now())
    clock.advance(minutes=30 * 60)
    rows = await _turn(rig, "我回来了")
    assert [row for row in rows if row.produced_by == "initiative"] == []


async def test_one_return_per_day_is_recognised_once(rig) -> None:
    clock: FakeClock = rig["clock"]
    await _turn(rig)
    await _stamp(rig["engine"], clock.now())
    clock.advance(minutes=180)
    await _turn(rig, "我回来了")
    await _stamp(rig["engine"], clock.now())
    clock.advance(minutes=180)
    rows = await _turn(rig, "我又回来了")
    greetings = [row for row in rows if row.produced_by == "initiative"]
    assert len(greetings) == 1
