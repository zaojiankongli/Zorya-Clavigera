"""她的心里话：私密空间只装她自己的话，而且终于有地方可读（P-33）。

两件都是真的事：

1. **方向反了。** 捕捉私密话术的调用点一直传的是**用户**的消息——用户说
   「我先记一下」，被存成**她**的心里话。用户自己的事被塞进她的抽屉，而她从
   没说过这句话。这正是 inner-life 规格 §9 点名的失败模式：「私密空间成为隐藏
   用户事实的后门」。
2. **有里没有面。** decide_share 决定分享之后**没有任何读者**：她答应了要
   说给你听，那条路是断的——inner.list 只读未分享的那一半，于是「分享」这个
   动作在界面上没有任何后果。

本文件钉住：

- 她说的话里带「我先记一下 / 先不说 / 心里想 / 默默记下」时，那**一句**进入她
  的私密空间（是一行，不是一整段回话）；
- **用户**说同样的话时，什么都不进入——**两条写入路径都要验**（统一提交与
  旧式逐条写入），因为生产走统一提交，而只验一条会漏掉另一条；
- 分享过的心事读得到；再Hide 一次又重新封上（share -> hide -> 后悔不复活同意）；
- inner.list 一次给出两半：「她还没说的」和「她告诉你的」。

Nothing here runs a Provider.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.cognition.commit import CognitiveCommitter
from sora.cognition.store import CognitionStore
from sora.inner.inner_life import InnerLifeStore
from sora.ipc.handlers.inner import inner_list
from sora.ports.model import ModelChunk
from sora.protocol import CommandType, Envelope
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


class _SayingModel:
    """A model that says exactly one sentence.

    The reply is the ONLY place a private cue can come from now, so the test
    can put the cue in one side of the turn and prove the other side is empty.
    """

    profile_id = "saying"

    def __init__(self, reply: str) -> None:
        self.reply = reply

    async def stream(self, *, system, history, user_text, tools=None, **kwargs):
        yield ModelChunk(text=self.reply, done=False)
        yield ModelChunk(text="", done=True)


class _Ctx:
    def __init__(self, inner: InnerLifeStore) -> None:
        self.inner = inner


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "inner-voice.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def inner(engine) -> InnerLifeStore:
    return InnerLifeStore(engine)


@pytest_asyncio.fixture
async def rig(tmp_path: Path):
    eng = await create_engine(tmp_path / "turn.db")
    await apply_migrations(eng)
    conversations = ConversationStore(eng)
    await conversations.ensure_schema()
    yield conversations, eng
    await dispose_engine(eng)


@pytest.fixture
def events():
    out: list[tuple[str, dict]] = []

    async def emit(type_: str, payload: dict) -> None:
        out.append((type_, payload))

    return out, emit


def _make_runs(conversations, engine, emit, inner, model, unified: bool):
    """Both write paths, because production uses one and the fallback uses
    the other -- and a test that only exercises one of them would have let
    the user-side capture survive (it did, once)."""
    if unified:
        return RunController(
            conversations,
            model,
            emit=emit,
            cognition=CognitionStore(engine),
            inner=inner,
            committer=CognitiveCommitter(engine),
        )
    # The legacy path still needs a cognition store: without one the turn
    # dies inside the ingest and the owner never runs -- and the test would
    # pass VACUOUSLY (it did, once: the mutation survived the first check).
    return RunController(
        conversations,
        model,
        emit=emit,
        cognition=CognitionStore(engine),
        inner=inner,
    )


async def _settle(runs, run_id: str) -> None:
    active = runs._active.get(run_id)
    if active is not None:
        await asyncio.gather(active.task, return_exceptions=True)


async def _assistant_replies(engine) -> list[str]:
    """The assistant's own lines in the transcript.

    Read before asserting the private space: a turn that died early writes no
    reply, and "no private thought" would then be true for the wrong reason.
    """
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT content FROM messages WHERE role = 'assistant' "
                    "ORDER BY created_at, rowid"
                )
            )
        ).all()
    return [row[0] for row in rows]


@pytest.mark.parametrize("unified", [True, False], ids=["unified-commit", "legacy-writes"])
async def test_her_own_words_become_a_private_thought(rig, events, unified) -> None:
    """What SHE said is what lands in her private space."""
    conversations, engine = rig
    _out, emit = events
    store = InnerLifeStore(engine)
    runs = _make_runs(
        conversations,
        engine,
        emit,
        store,
        _SayingModel("阳台那盆花我先记一下，回头再浇。"),
        unified,
    )

    result = await runs.send(conversation_id=None, text="今天怎么样")
    await _settle(runs, result["run_id"])
    assert await _assistant_replies(engine) == ["阳台那盆花我先记一下，回头再浇。"], (
        "precondition: the turn really happened and she really said it"
    )

    thoughts = await store.list_private()
    assert [t["content"] for t in thoughts] == ["阳台那盆花我先记一下，回头再浇"], (
        "her own line belongs in her private space"
    )


@pytest.mark.parametrize("unified", [True, False], ids=["unified-commit", "legacy-writes"])
async def test_the_users_words_are_not_her_thoughts(rig, events, unified) -> None:
    """The user's own business must not be filed in her drawer.

    This is the defect the call site had: the capture ran on the USER's
    message, so 「我先记一下」 in a user turn became one of HER private
    thoughts. The inner-life spec names that shape as a failure mode (§9:
    the private space becoming a back door for hidden user facts).
    """
    conversations, engine = rig
    _out, emit = events
    store = InnerLifeStore(engine)
    runs = _make_runs(
        conversations,
        engine,
        emit,
        store,
        _SayingModel("好，记下了。"),
        unified,
    )

    result = await runs.send(conversation_id=None, text="我先记一下：周三要交报告")
    await _settle(runs, result["run_id"])
    assert await _assistant_replies(engine) == ["好，记下了。"], (
        "precondition: the turn really happened, so 'nothing was captured' "
        "cannot be true because the turn died"
    )

    assert await store.list_private() == [], (
        "the user's own note is not her private thought"
    )


def test_the_capture_returns_the_line_that_holds_back(inner) -> None:
    """A thought is a LINE, not the whole reply."""
    line = inner.capture_private_thought(
        "今天有点累。我先记一下这周的事，回头再聊。你先说你的。"
    )
    assert line == "我先记一下这周的事，回头再聊"
    assert inner.capture_private_thought("今天天气不错。") is None
    assert inner.capture_private_thought("") is None


async def test_a_shared_thought_is_readable_and_a_later_hide_reseals_it(inner) -> None:
    """She said she would tell you; there is now a reader for that."""
    thought = await inner.add_thought(content="我先不说这个")
    assert await inner.list_shared() == []

    await inner.decide_share(thought["thought_id"], share=True)
    shared = await inner.list_shared()
    assert [t["thought_id"] for t in shared] == [thought["thought_id"]]
    assert shared[0]["content"] == "我先不说这个"

    # share -> hide -> regret must not resurrect the consent.
    await inner.decide_share(thought["thought_id"], share=False)
    assert await inner.list_shared() == []
    assert await inner.public_export(thought["thought_id"]) is None
    assert [
        t["thought_id"] for t in await inner.list_private()
    ] == [thought["thought_id"]]


async def test_the_list_command_carries_both_halves(inner) -> None:
    """One read, two halves: what she holds back and what she let out."""
    thought = await inner.add_thought(content="我先记一下")
    envelope = await inner_list(
        _Ctx(inner), Envelope(type=CommandType.INNER_LIST, payload={})
    )
    assert envelope.type == "inner.state"
    assert [t["thought_id"] for t in envelope.payload["thoughts"]] == [
        thought["thought_id"]
    ]
    assert envelope.payload["shared"] == []

    await inner.decide_share(thought["thought_id"], share=True)
    envelope = await inner_list(
        _Ctx(inner), Envelope(type=CommandType.INNER_LIST, payload={})
    )
    assert envelope.payload["thoughts"] == []
    assert [t["thought_id"] for t in envelope.payload["shared"]] == [
        thought["thought_id"]
    ]
