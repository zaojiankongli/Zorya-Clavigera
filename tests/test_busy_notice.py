"""她正在忙，而你正好来找她（P-131 / chat.user_interrupt）。

标尺里 `self.busy` 挂在 `chat.user_interrupt` 上 ✓，台词是「等一下，我看完这一段。」✓
——这句的意思不是"别烦我"，是"我在，我忙完就回" ✓。

引擎里**"她忙"这件事早就有了** ✓：`reply_hold` 的 busy 会把消息**停**下来
（deferred reply ✓），消息不丢 ✓、之后一起答 ✓。可**用户这边看到的是一句话发出去、
没有回音** ✗——这正是 P-17 记过的「发了消息没反应」形状 ✗。

这一片把那一句**在停下的同时**说出来 ✓：busy 停车时额外发一条 `conversation.typing`
（带 `reason="busy"` ✓），文字**取自语料** ✓（`slow_reply_notice()` ✓，同一个来源，
不另写一句 ✓）；壳把它当成**不依赖 run 的状态行** ✓（停车没有 run ✓，所以原来的
`responding` 判据会让它永远不显示 ✓——这是这一片的第二个修）。

本文件钉住：

- busy 停车 → 有 `conversation.typing`、文字是语料那句、带 `reason=busy` ✓；
- **没跑 run / 消息仍是 deferred** ✓（说一句不等于开始回答 ✓）；
- resting（她根本不在）停车 → **没有**这句 ✓（「等一下，我看完这一段」在不在一趟时是假话 ✓）；
- 壳的接线：`awayLine` 独立于 run ✓、`conversation.delta` 会清掉它 ✓。
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.persona.initiatives import slow_reply_notice
from sora.ports.clock import FakeClock
from sora.ports.model import OfflineModel
from sora.presence.companion_life import CompanionLifeStore
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

SHELL = Path(__file__).resolve().parents[1] / "shell" / "src"


def night_clock() -> FakeClock:
    """03:00 LOCAL, pinned: outside a 09:00-18:00 workday in every timezone."""

    return FakeClock(datetime(2026, 10, 23, 3, 0).astimezone(UTC))


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "busy-notice.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    life = CompanionLifeStore(engine)
    await life.ensure_schema()
    # A window covering the whole clock: these tests are about the busy hold.
    await life.set_workday(start="00:00", end="23:59")
    yield conversations, life, engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
def events():
    out: list[tuple[str, dict]] = []

    async def emit(type_: str, payload: dict) -> None:
        out.append((type_, payload))

    return out, emit


async def test_a_busy_park_says_wait_a_moment(rig, events) -> None:
    conversations, life, engine = rig
    out, emit = events
    runs = RunController(
        conversations, OfflineModel(), emit=emit, companion_life=life, clock=night_clock()
    )
    await life.set_override(kind="busy", note="见客户")

    result = await runs.send(conversation_id=None, text="在吗")

    assert result["deferred"] is True
    assert result["reason"] == "busy"
    notices = [p for t, p in out if t == "conversation.typing"]
    assert len(notices) == 1, "the busy park explained nothing to the person"
    assert notices[0]["reason"] == "busy"
    assert notices[0]["text"] == slow_reply_notice()
    assert "run_id" not in notices[0], "the notice must not pretend a run exists"

    # Saying "wait" is not answering: no run, the row is still parked.
    async with engine.connect() as conn:
        assert (await conn.execute(text("SELECT COUNT(*) FROM runs"))).scalar_one() == 0
        assert (
            await conn.execute(
                text("SELECT COUNT(*) FROM messages WHERE status = 'deferred'")
            )
        ).scalar_one() == 1


async def test_an_off_duty_park_says_when_she_is_back(rig, events) -> None:
    """She is not "in the middle of something" -- she is away (P-144).

    The busy line would be a lie here. Silence was the old answer, and it is the
    same "发了消息没反应" shape the busy notice exists to prevent -- except this
    one lasts all night. So the line is the APP's: it names when she is back and
    claims nothing about what she is doing.
    """

    conversations, life, engine = rig
    out, emit = events
    runs = RunController(
        conversations, OfflineModel(), emit=emit, companion_life=life, clock=night_clock()
    )
    # A window far from 03:00: the park reason is the schedule, not the busy
    # override, and "等一下，我看完这一段" would be a lie at that hour.
    await life.set_workday(start="09:00", end="18:00")

    result = await runs.send(conversation_id=None, text="在吗")

    assert result.get("deferred") is True, result
    notices = [p for t, p in out if t == "conversation.typing"]
    assert len(notices) == 1, notices
    notice = notices[0]
    assert notice["reason"] == "resting", notice
    assert "之后回你" in notice["text"], notice
    # The hour comes from the hold itself (the next workday start), not a guess.
    assert "09:00" in notice["text"], notice
    # Still not answering: no run, no corpus busy line.
    assert "run_id" not in notice
    assert "看完这一段" not in notice["text"], "the busy line would be a lie here"


def test_the_shell_renders_the_busy_line_without_a_run() -> None:
    """The parked line has no run; a `responding`-only gate would hide it."""

    companion = (SHELL / "composables" / "useCompanion.ts").read_text(encoding="utf-8")
    assert "const awayLine = ref<string | null>(null)" in companion
    assert 'p.reason === "busy"' in companion
    assert 'p.reason === "resting"' in companion, (
        "the off-hours line would be dropped by the shell: it routes on the reason"
    )
    assert "awayLine.value = null" in companion, (
        "nothing clears the busy line; it would outlive the answer"
    )

    app = (SHELL / "App.vue").read_text(encoding="utf-8")
    assert "responding || awayLine" in app, (
        "the status line is still gated on a run, so the parked line never shows"
    )
    assert "awayLine || typingLine" in app