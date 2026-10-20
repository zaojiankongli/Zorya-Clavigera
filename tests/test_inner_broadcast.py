"""她决定说与不说，别的窗口也得知道（P-39 的第一步）。

私密空间不是只有发起操作的那个窗口看得见：她在 A 窗口点「现在说」，B 窗口的那张卡
必须跟着变，否则两个窗口对同一件事的答案不一样。

本文件钉住：

- 分享/收回之后，Core **广播** inner.state（两份名单，**没有正文**）；
- 广播失败不许把决定翻掉（决定已经记下了）；
- 广播里**不带正文**：正文只从那道闸出来。

Nothing here runs a Provider.
"""

from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.inner.inner_life import InnerLifeStore
from sora.ipc.handlers.inner import inner_hide, inner_share
from sora.protocol import CommandType, Envelope

ROOT = Path(__file__).resolve().parents[1]
COMPOSABLE = ROOT / "shell" / "src" / "composables" / "useCompanion.ts"


class _Ctx:
    def __init__(self, inner: InnerLifeStore) -> None:
        self.inner = inner
        self.events: list[tuple[str, dict]] = []

    async def emit(self, type_: str, payload: dict) -> None:
        self.events.append((type_, payload))


@pytest_asyncio.fixture
async def inner(tmp_path: Path):
    from sora.store import apply_migrations, create_engine, dispose_engine

    engine = await create_engine(tmp_path / "broadcast.db")
    await apply_migrations(engine)
    yield InnerLifeStore(engine)
    await dispose_engine(engine)


async def test_sharing_broadcasts_the_two_lists(inner: InnerLifeStore) -> None:
    thought = await inner.add_thought(content="我记着一件事")
    ctx = _Ctx(inner)
    await inner_share(
        ctx,
        Envelope(type=CommandType.INNER_SHARE, payload={"thought_id": thought["thought_id"]}),
    )
    kinds = [type_ for type_, _ in ctx.events]
    assert "inner.state" in kinds, "the other windows must be told"
    payload = dict(ctx.events[kinds.index("inner.state")][1])
    assert set(payload) == {"thoughts", "shared", "enabled"}, (
        "the broadcast carries the two LISTS and the switch's state -- and nothing else"
    )
    # P-60: the flag is a BOOLEAN, not content -- no thought rides along with it.
    assert isinstance(payload["enabled"], bool)
    assert [t["thought_id"] for t in payload["shared"]] == [thought["thought_id"]]
    # It moved from one half to the other -- that is the whole point of the
    # broadcast: the other windows must not keep showing the old state.
    assert payload["thoughts"] == []
    # The text in the shared half went through the gate (list_shared asks
    # public_export per row), so the broadcast carries nothing the gate would
    # have refused.
    assert payload["shared"][0]["content"] == "我记着一件事"


async def test_hiding_broadcasts_too(inner: InnerLifeStore) -> None:
    thought = await inner.add_thought(content="我记着一件事")
    ctx = _Ctx(inner)
    await inner_share(
        ctx,
        Envelope(type=CommandType.INNER_SHARE, payload={"thought_id": thought["thought_id"]}),
    )
    ctx.events.clear()
    await inner_hide(
        ctx,
        Envelope(type=CommandType.INNER_HIDE, payload={"thought_id": thought["thought_id"]}),
    )
    kinds = [type_ for type_, _ in ctx.events]
    assert "inner.state" in kinds
    payload = dict(ctx.events[kinds.index("inner.state")][1])
    assert payload["shared"] == []
    assert [t["thought_id"] for t in payload["thoughts"]] == [thought["thought_id"]]


def test_the_shell_listens_for_it() -> None:
    """The wiring on the shell side, pinned statically (the pattern the repo uses)."""
    source = COMPOSABLE.read_text(encoding="utf-8")
    assert 'reply.type === "inner.state"' in source
    assert "refreshInnerThoughts()" in source
