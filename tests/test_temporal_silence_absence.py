"""另一种缺席：你在、app 也开着、你走了（P-77）。

temporal-rituals §6：缺席长度影响重逢内容的丰富度，**不直接降低关系** ✓。

P-74 量的那个「缺席」是**app 没跑的那段时间** ✓——而**桌面端那个常开的 app 恰好就是
「你走了但 app 一直在」这种情况** ✗。真正的「你不在」是**你们多久没说话** ✓，不是 app 关了
多久 ✓。

这一片补上：

- **对话的沉默也是缺席** ✓：上一句消息到这一句之间有多久 ✓，就是她不在了多久 ✓；
- **它是实时算的** ✓：所以它在**沉默之后的第一句**说 ✓，**下一句就不说了** ✓（沉默已经被
  打破 ✓）——重逢是一个**时刻** ✓，不是每一轮重复一遍的事实 ✓；
- **app 没跑的那段仍然算** ✓（§5 的 operational gap ✓）：两者取**更长的那个** ✓。

本文件钉住：

- **app 从没停过、只是你们没说话** → 那一句**照说** ✓；
- **下一句** → **不再说** ✓；
- 存根那一条**确实取的是上一句** ✓（不是刚写进去的那句 ✓）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.ports.clock import FakeClock
from sora.runtime import contributors as contrib
from sora.store import apply_migrations, create_engine, dispose_engine


class _SilentThread:
    """A thread whose last word was at a given moment."""

    def __init__(self, moment: str | None) -> None:
        self._moment = moment

    async def previous_message_at(self) -> str | None:
        return self._moment


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "temporal-silence.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def test_a_silent_thread_is_an_absence_even_when_the_app_never_stopped() -> None:
    """The desktop app is always on; the silence is the real absence."""
    clock = FakeClock(datetime(2026, 10, 21, 9, 0, tzinfo=UTC))
    three_days_ago = (clock.now() - timedelta(days=3)).isoformat()
    line = await contrib.shared_absence(None, "回来了", _SilentThread(three_days_ago), clock)
    assert line is not None, "the silence is an absence"
    assert "3天" in line


async def test_the_next_message_is_not_another_absence() -> None:
    """A reunion is a moment, not a fact repeated every turn."""
    clock = FakeClock(datetime(2026, 10, 21, 9, 0, tzinfo=UTC))
    just_now = (clock.now() - timedelta(seconds=30)).isoformat()
    assert await contrib.shared_absence(None, "还在吗", _SilentThread(just_now), clock) is None


async def test_the_store_takes_the_message_before_the_last(engine) -> None:
    """The row one back is the previous message; the last one is the current."""
    from sqlalchemy import text

    store = ConversationStore(engine)
    async with engine.begin() as conn:
        for index, stamp in enumerate(("2026-10-18T09:00:00+00:00", "2026-10-21T09:00:00+00:00")):
            await conn.execute(
                text(
                    "INSERT INTO messages (id, conversation_id, role, content, created_at) "
                    "VALUES (:i, 'c1', 'user', :c, :s)"
                ),
                {"i": f"m{index}", "c": f"hello {index}", "s": stamp},
            )
    assert await store.previous_message_at() == "2026-10-18T09:00:00+00:00"


async def test_a_thread_with_one_message_has_no_previous(engine) -> None:
    """Nothing before the first message: no absence, no invention."""
    from sqlalchemy import text

    store = ConversationStore(engine)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO messages (id, conversation_id, role, content, created_at) "
                "VALUES ('m0', 'c1', 'user', 'hello', '2026-10-21T09:00:00+00:00')"
            )
        )
    assert await store.previous_message_at() is None
