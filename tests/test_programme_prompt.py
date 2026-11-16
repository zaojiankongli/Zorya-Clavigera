# G9：节目单进入提示词。
#
# R7 交付了 ProgrammeRunner.render()，而 core/src/sora 里没有任何生产消费者：
# 分段规则当时只对主动开口生效，对回复本身不生效。这一组走 RunController 的完整
# 装配，断言那一行真的进了真实回合的 system prompt。

from __future__ import annotations

import asyncio
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sora.application.programme import ProgrammeRunner


class FixedClock:
    """固定时刻：节目单推进是纯时间比较，读数不该随墙钟漂移。"""

    def __init__(self, moment: datetime) -> None:
        self._moment = moment

    def now(self) -> datetime:
        return self._moment


class CapturingModel:
    profile_id = "programme-prompt-test"
    supports_tools = False

    def __init__(self) -> None:
        self.system = ""

    async def stream(self, *, system: str, history: Any, user_text: str, tools: Any = None):
        from sora.ports.model import ModelChunk

        self.system = system
        del history, user_text, tools
        yield ModelChunk(text="好，我知道了。", done=True)


async def _system_prompt_for(*, programme: ProgrammeRunner | None, clock: FixedClock) -> str:
    from sora.application.conversation import ConversationStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.cognition.store import CognitionStore
    from sora.runtime.runs import RunController
    from sora.store import apply_migrations, create_engine, dispose_engine

    tmp = Path(tempfile.mkdtemp(prefix="sora-programme-prompt-"))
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
            programme=programme,
        )
        conversation_id = await store.create_conversation()
        result = await controller.send(conversation_id=conversation_id, text="你在忙什么")
        run_id = result["run_id"]
        for _ in range(600):
            run = await store.get_run(run_id)
            if run is not None and run.status in {"complete", "cancelled", "error"}:
                break
            await asyncio.sleep(0.01)
        return model.system
    finally:
        await dispose_engine(engine)


async def test_the_open_segment_reaches_the_turn_prompt() -> None:
    moment = datetime(2026, 11, 12, 12, 0, tzinfo=UTC)
    clock = FixedClock(moment)
    programme = ProgrammeRunner(clock=clock, started_at=moment)

    system = await _system_prompt_for(programme=programme, clock=clock)

    assert "现在这一段：开场" in system
    assert "这一段的规则：一次最多 2 句" in system


async def test_the_rest_segment_tells_the_turn_not_to_speak() -> None:
    moment = datetime(2026, 11, 12, 12, 0, tzinfo=UTC)
    clock = FixedClock(moment)
    # 开场 5 + 主段一 45 + 答疑 20 + 主段二 60 + 歌回 5 = 135 分钟之后是休息段。
    programme = ProgrammeRunner(
        clock=clock, started_at=moment - timedelta(minutes=136)
    )

    system = await _system_prompt_for(programme=programme, clock=clock)

    assert "现在这一段：休息" in system
    assert "这一段的规则：不说话" in system


async def test_a_companion_turn_carries_no_programme_line() -> None:
    moment = datetime(2026, 11, 12, 12, 0, tzinfo=UTC)
    clock = FixedClock(moment)

    system = await _system_prompt_for(programme=None, clock=clock)

    assert "现在这一段" not in system
