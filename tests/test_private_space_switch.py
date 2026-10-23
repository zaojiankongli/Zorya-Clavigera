"""她可以不保留：用户能关掉她的私密空间（inner-life §11，P-60）。

规格 §11 的验收里有一条一直没有人做：

    用户关闭私密内容后，后续主动和普通对话不再使用它。

**普通对话那半早就是真的**——她的私密内容**进不了提示**（隐私规则在
sora/runtime/context.py），所以对话从来没用过它。**缺的是主动那半**：心跳会读她的
私密空间，提一条「我有一句想跟你说」。

这一片补上的是那个**开关**：用户能关掉它，关了之后——

- 她**不再记新的**（捕捉那一步停）；
- **没有任何东西再用她记下的**（主动那条路停）；
- **已经记下的还在**（§4：查看私密自我不等于改写它的历史；§9 也不许悄悄抹掉）。

本文件钉住：

- 开关默认是**开**的（私密空间是她的，要不要关是用户的决定，不是默认）；
- 关掉之后心跳**不再**从她那里提「我有一句想跟你说」；
- 关掉之后她**不再记新的**（而这一回合**真的发生过**——不然「没记下」可能是因为
  回合早夭，测试会白绿）；
- 关掉**不删**已经记下的；
- IPC 读得到状态、能设置，壳上**看得见**这个开关。

Nothing here runs a Provider.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.application.life_loop import run_inner_share_producer
from sora.cognition.commit import CognitiveCommitter
from sora.cognition.store import CognitionStore
from sora.inner.inner_life import InnerLifeStore
from sora.ipc.handlers.inner import inner_list, inner_space_set
from sora.ports.model import ModelChunk
from sora.protocol import CommandType, Envelope
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]
CARD = REPO / "shell" / "src" / "components" / "InnerThoughtsCard.vue"
COMPOSABLE = REPO / "shell" / "src" / "composables" / "useCompanion.ts"


class _SayingModel:
    """A model that says exactly one sentence (the only source of a private cue)."""

    profile_id = "saying"

    def __init__(self, reply: str) -> None:
        self.reply = reply

    async def stream(self, *, system, history, user_text, tools=None, **kwargs):
        yield ModelChunk(text=self.reply, done=False)
        yield ModelChunk(text="", done=True)


class _Ctx:
    def __init__(self, inner: InnerLifeStore) -> None:
        self.inner = inner
        self.events: list[tuple[str, dict]] = []

    async def emit(self, type_: str, payload: dict) -> None:
        self.events.append((type_, payload))


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "private-space.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def inner(engine):
    return InnerLifeStore(engine)


async def test_the_private_space_is_on_by_default(inner) -> None:
    """Closing it is the person's choice, never the default."""
    assert await inner.private_space_enabled() is True


async def test_the_switch_persists(inner) -> None:
    await inner.set_private_space_enabled(False)
    assert await inner.private_space_enabled() is False
    await inner.set_private_space_enabled(True)
    assert await inner.private_space_enabled() is True


async def test_a_closed_private_space_stops_the_proactive_share(inner, engine) -> None:
    """The proactive path is the one that USED it -- so this is where it bites."""
    initiatives = _FakeInitiatives()
    thought = await inner.add_thought(content="我先记一下这周的事", kind="thought")
    # P-132: she only offers a thought she has HELD for a while. Age it past
    # the gate so this test still measures the switch, not the age rule.
    stamp = (datetime.now(UTC) - timedelta(hours=12)).isoformat()
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE inner_thoughts SET created_at = :ts WHERE thought_id = :id"),
            {"ts": stamp, "id": thought["thought_id"]},
        )

    report = await run_inner_share_producer(
        now=_now(), initiatives=initiatives, inner=inner
    )
    assert report.proposed == 1, "precondition: with the space open she proposes it"

    await inner.set_private_space_enabled(False)
    report = await run_inner_share_producer(
        now=_now(), initiatives=initiatives, inner=inner
    )
    assert report.proposed == 0, (
        "inner-life §11: a closed private space is not used by anything she does"
    )


async def test_a_closed_private_space_stops_the_capture(inner, engine) -> None:
    """She stops keeping things. The turn must really happen, or this is vacuous."""
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    runs = RunController(
        conversations,
        _SayingModel("阳台那盆花我先记一下，回头再浇。"),
        emit=lambda *a, **k: asyncio.sleep(0),
        cognition=CognitionStore(engine),
        inner=inner,
        committer=CognitiveCommitter(engine),
    )
    await inner.set_private_space_enabled(False)

    result = await runs.send(conversation_id=None, text="今天怎么样")
    active = runs._active.get(result["run_id"])
    if active is not None:
        await asyncio.gather(active.task, return_exceptions=True)

    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text("SELECT content FROM messages WHERE role = 'assistant'")
            )
        ).all()
    assert len(rows) == 1, (
        "precondition: the turn really happened and she really said it -- "
        "otherwise 'nothing was kept' could be true because the turn died"
    )
    assert await inner.list_private() == [], (
        "a closed private space keeps nothing new"
    )


async def test_closing_it_does_not_erase_what_she_kept(inner) -> None:
    """Looking at her private self is not the right to rewrite it (§4)."""
    await inner.add_thought(content="我先记一下这周的事", kind="thought")
    await inner.set_private_space_enabled(False)
    thoughts = await inner.list_private()
    assert [t["content"] for t in thoughts] == ["我先记一下这周的事"]


async def test_the_ipc_carries_the_state_and_the_command_sets_it(inner) -> None:
    """A switch the surface cannot read is not a switch."""
    ctx = _Ctx(inner)
    envelope = await inner_list(ctx, Envelope(type=CommandType.INNER_LIST, payload={}))
    assert envelope.type == "inner.state"
    assert envelope.payload["enabled"] is True

    envelope = await inner_space_set(
        ctx, Envelope(type=CommandType.INNER_SPACE_SET, payload={"enabled": False})
    )
    assert envelope.type == "inner.state"
    assert envelope.payload["enabled"] is False
    assert await inner.private_space_enabled() is False


def test_the_shell_offers_the_switch() -> None:
    card = CARD.read_text(encoding="utf-8")
    assert 'data-testid="inner-space-toggle"' in card, (
        "the card must offer the switch"
    )
    assert "保留她的心里话" in card
    composable = COMPOSABLE.read_text(encoding="utf-8")
    assert "inner.space.set" in composable, "the shell must be able to set it"
    assert "innerSpaceEnabled" in composable, "and it must show the state"


class _FakeInitiatives:
    """The initiative store's surface the producer uses."""

    def __init__(self) -> None:
        self.proposed: list[dict] = []

    async def candidate_payloads(self, kind: str) -> list[dict]:
        return list(self.proposed)

    async def propose(self, *, kind: str, reason: str, payload: dict, now) -> dict:
        candidate = {"kind": kind, "reason": reason, "payload": payload}
        self.proposed.append(candidate)
        return candidate


def _now():
    from datetime import UTC, datetime

    return datetime.now(UTC)
