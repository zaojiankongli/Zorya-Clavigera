# G9：话题线。
#
# 线程有且只有两个入口：她的 topic_note 工具写，提示词贡献者读。这一组把两边
# 各自钉住，并走一次真实回合证明那一行真的进了 system prompt。

from __future__ import annotations

import asyncio
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from sora.application.topic_thread import (
    MAX_AGE,
    MAX_POINTS,
    TopicThread,
)
from sora.capability.topic_tool import topic_tool_specs


class FixedClock:
    def __init__(self, moment: datetime) -> None:
        self.moment = moment

    def now(self) -> datetime:
        return self.moment

    def advance(self, **kwargs: Any) -> None:
        self.moment = self.moment + timedelta(**kwargs)


def fixed() -> FixedClock:
    return FixedClock(datetime(2026, 11, 12, 12, 0, tzinfo=UTC))


# --- 状态本身 ---


def test_a_new_topic_starts_an_empty_thread() -> None:
    thread = TopicThread(clock=fixed())
    assert thread.current() is None
    thread.note(topic="今天的曲子")
    line = thread.current()
    assert line is not None
    assert line.topic == "今天的曲子"
    assert line.points == ()
    assert line.question is None


def test_points_accumulate_and_are_capped() -> None:
    thread = TopicThread(clock=fixed())
    thread.note(topic="今天的曲子")
    for index in range(MAX_POINTS + 2):
        thread.note(point=f"要点{index}")
    line = thread.current()
    assert line is not None
    assert len(line.points) == MAX_POINTS
    # 丢的是最旧的两条。
    assert line.points[0] == "要点2"
    assert line.points[-1] == f"要点{MAX_POINTS + 1}"


def test_the_same_point_is_not_stored_twice() -> None:
    thread = TopicThread(clock=fixed())
    thread.note(topic="今天的曲子")
    thread.note(point="副歌改了")
    thread.note(point="副歌改了")
    line = thread.current()
    assert line is not None
    assert line.points == ("副歌改了",)


def test_a_new_topic_drops_the_old_points() -> None:
    thread = TopicThread(clock=fixed())
    thread.note(topic="今天的曲子", point="副歌改了")
    thread.note(topic="观众问的那个游戏")
    line = thread.current()
    assert line is not None
    assert line.topic == "观众问的那个游戏"
    assert line.points == ()


def test_a_question_rides_along() -> None:
    thread = TopicThread(clock=fixed())
    thread.note(topic="今天的曲子", question="要不要再来一首")
    line = thread.current()
    assert line is not None
    assert line.question == "要不要再来一首"


def test_a_point_without_a_topic_is_refused() -> None:
    thread = TopicThread(clock=fixed())
    with pytest.raises(ValueError, match="a point needs a topic first"):
        thread.note(point="没有话题的要点")


def test_blank_and_oversized_values_are_refused() -> None:
    thread = TopicThread(clock=fixed())
    with pytest.raises(ValueError, match="must not be blank"):
        thread.note(topic="   ")
    with pytest.raises(ValueError, match="must be at most"):
        thread.note(topic="话" * 200)


def test_clear_empties_the_thread() -> None:
    thread = TopicThread(clock=fixed())
    thread.note(topic="今天的曲子", point="副歌改了")
    thread.note(clear=True)
    assert thread.current() is None


def test_a_stale_thread_stops_contributing() -> None:
    clock = fixed()
    thread = TopicThread(clock=clock)
    thread.note(topic="今天的曲子")
    assert thread.current() is not None
    clock.moment = clock.moment + MAX_AGE + timedelta(minutes=1)
    assert thread.current() is None
    assert thread.render() is None


def test_render_names_the_topic_the_points_and_the_open_question() -> None:
    thread = TopicThread(clock=fixed())
    thread.note(topic="今天的曲子", point="副歌改了", question="要不要再来一首")
    text = thread.render()
    assert text is not None
    assert "今天的曲子" in text
    assert "副歌改了" in text
    assert "要不要再来一首" in text
    assert "不要把这几个要点重讲一遍" in text


def test_status_is_a_projection_without_invented_fields() -> None:
    thread = TopicThread(clock=fixed())
    assert thread.status() == {"active": False, "points": 0, "has_question": False}
    thread.note(topic="今天的曲子", point="副歌改了")
    status = thread.status()
    assert status["active"] is True
    assert status["topic"] == "今天的曲子"
    assert status["points"] == 1
    assert status["has_question"] is False


# --- 写入面：工具 ---


async def test_the_tool_writes_the_thread() -> None:
    thread = TopicThread(clock=fixed())
    (spec,) = topic_tool_specs(thread, enabled=True)
    assert spec.name == "topic_note"
    assert spec.toolset == "topic"
    assert spec.requires_approval is False
    await spec.handler({"topic": "今天的曲子"})
    await spec.handler({"point": "副歌改了"})
    line = thread.current()
    assert line is not None
    assert line.topic == "今天的曲子"
    assert line.points == ("副歌改了",)


async def test_the_tool_is_hidden_when_the_rhythm_is_not_stage() -> None:
    thread = TopicThread(clock=fixed())
    (spec,) = topic_tool_specs(thread, enabled=False)
    assert spec.check_fn is not None
    assert spec.check_fn() is False
    (visible,) = topic_tool_specs(thread, enabled=True)
    assert visible.check_fn is not None
    assert visible.check_fn() is True


async def test_the_tool_refuses_a_call_with_no_arguments() -> None:
    thread = TopicThread(clock=fixed())
    (spec,) = topic_tool_specs(thread, enabled=True)
    with pytest.raises(ValueError, match="topic_note needs"):
        await spec.handler({})


# --- 读取面：真实回合的 system prompt ---


class CapturingModel:
    profile_id = "topic-prompt-test"
    supports_tools = False

    def __init__(self) -> None:
        self.system = ""

    async def stream(self, *, system: str, history: Any, user_text: str, tools: Any = None):
        from sora.ports.model import ModelChunk

        self.system = system
        del history, user_text, tools
        yield ModelChunk(text="好。", done=True)


async def _system_prompt_with(thread: TopicThread | None, clock: FixedClock) -> str:
    from sora.application.conversation import ConversationStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.cognition.store import CognitionStore
    from sora.runtime.runs import RunController
    from sora.store import apply_migrations, create_engine, dispose_engine

    tmp = Path(tempfile.mkdtemp(prefix="sora-topic-prompt-"))
    engine = await create_engine(tmp / "t.db")
    await apply_migrations(engine)
    try:
        store = ConversationStore(engine)
        model = CapturingModel()

        async def emit(_kind: str, _payload: dict) -> None:
            return None

        controller = RunController(
            store,
            model,
            emit=emit,
            clock=clock,
            cognition=CognitionStore(engine),
            emotion=AppraisalEmotionStore(engine),
            relationship=SelfRelationshipStore(engine),
            committer=CognitiveCommitter(engine),
            burst_pause_s=0.0,
            burst_long_pause_s=0.0,
            topic_thread=thread,
        )
        conversation_id = await store.create_conversation()
        result = await controller.send(conversation_id=conversation_id, text="继续说")
        run_id = result["run_id"]
        for _ in range(600):
            run = await store.get_run(run_id)
            if run is not None and run.status in {"complete", "cancelled", "error"}:
                break
            await asyncio.sleep(0.01)
        return model.system
    finally:
        await dispose_engine(engine)


async def test_the_thread_reaches_the_turn_prompt() -> None:
    clock = fixed()
    thread = TopicThread(clock=clock)
    thread.note(topic="今天的曲子", point="副歌改了", question="要不要再来一首")

    system = await _system_prompt_with(thread, clock)

    assert "今天的曲子" in system
    assert "副歌改了" in system
    assert "要不要再来一首" in system


async def test_a_turn_without_a_thread_carries_no_thread_line() -> None:
    clock = fixed()

    system = await _system_prompt_with(None, clock)

    assert "你这一段在讲" not in system
