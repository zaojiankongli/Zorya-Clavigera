# 触发式记忆通道（SillyTavern world info 借题，调研 §3 第 3 条）。
#
# 查询驱动检索回答「此刻问了什么」；本通道回答「最近聊到的事里哪些事实
# 值得留在上下文」。窗口即 sticky、深度即 delay、每轮 2 条上限。
# 全部测试用真实 SQLite 与真实 CognitionStore；runs 级用 CapturingModel 端口。

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.capability.tools import ToolRuntime
from sora.cognition.store import CognitionStore
from sora.cognition.triggers import TRIGGER_LIMIT
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]


@pytest_asyncio.fixture
async def cog(tmp_path: Path):
    engine = await create_engine(tmp_path / "triggers.db")
    await apply_migrations(engine)
    store = CognitionStore(engine)
    yield store
    await dispose_engine(engine)


async def _fact(cog: CognitionStore, predicate: str, object_value: str, **kwargs):
    evidence = await cog.append_evidence(content=f"用户{predicate}{object_value}", source="test")
    return await cog.upsert_assertion(
        subject="user",
        predicate=predicate,
        object=object_value,
        source_evidence_id=str(evidence),
        confidence=1.0,
        **kwargs,
    )


async def test_a_keyword_in_recent_dialogue_triggers_the_fact(cog) -> None:
    await _fact(cog, "likes", "咖啡")
    hits = await cog.triggered_by_context("周末我去喝了咖啡，那家店不错。", exclude_ids=set())
    assert [a.object for a in hits] == ["咖啡"]


async def test_dialogue_without_the_keyword_triggers_nothing(cog) -> None:
    await _fact(cog, "likes", "咖啡")
    assert await cog.triggered_by_context("今天天气怎么样", exclude_ids=set()) == []
    assert await cog.triggered_by_context("", exclude_ids=set()) == []


async def test_already_selected_facts_are_not_triggered_again(cog) -> None:
    fact = await _fact(cog, "likes", "咖啡")
    assert fact is not None
    hits = await cog.triggered_by_context("聊到咖啡", exclude_ids={fact.id})
    assert hits == []


async def test_the_channel_is_bounded(cog) -> None:
    for value in ("咖啡", "咖啡店", "咖啡杯"):
        await _fact(cog, "likes", value)
    hits = await cog.triggered_by_context("咖啡", exclude_ids=set())
    assert len(hits) == TRIGGER_LIMIT


async def test_a_superseded_fact_does_not_trigger(cog) -> None:
    await _fact(cog, "name", "旧名字")
    await _fact(cog, "name", "新名字")
    # 「旧名字」与「新名字」共享分词 token，新事实被匹配是合法的；
    # 被替代的旧事实本身不得经触发通道复活。
    hits = await cog.triggered_by_context("旧名字", exclude_ids=set())
    assert all(a.object != "旧名字" for a in hits), "被替代的事实经触发通道复活"
    hits = await cog.triggered_by_context("新名字", exclude_ids=set())
    assert [a.object for a in hits] == ["新名字"]


async def test_a_forgotten_fact_does_not_trigger(cog) -> None:
    fact = await _fact(cog, "likes", "咖啡")
    assert fact is not None
    assert await cog.forget_assertion(fact.id, reason="user_forget")
    assert await cog.triggered_by_context("聊到咖啡", exclude_ids=set()) == []


async def test_salient_facts_trigger_first(cog) -> None:
    from sora.cognition.salience import ImportanceBasis, ImportanceLevel, ImportanceSignal

    await _fact(cog, "likes", "咖啡")
    await _fact(
        cog,
        "likes",
        "咖啡店",
        importance=ImportanceSignal(
            level=ImportanceLevel.IMPORTANT, basis=ImportanceBasis.EXPLICIT_IMPORTANCE
        ),
    )
    hits = await cog.triggered_by_context("咖啡", exclude_ids=set(), limit=1)
    assert [a.object for a in hits] == ["咖啡店"]


# --- runs 级：历史消息触发，当前消息不触发 --------------------------------------


class CapturingModel:
    profile_id = "configured-test-model"
    supports_tools = False

    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        self.calls.append(dict(kwargs))
        yield ModelChunk(text="收到。", done=True)


@pytest_asyncio.fixture
async def runs_rig(tmp_path: Path):
    engine = await create_engine(tmp_path / "triggers-runs.db")
    await apply_migrations(engine)
    events: list = []

    async def emit(kind, payload):
        events.append((kind, payload))

    store = ConversationStore(engine)
    cog = CognitionStore(engine)
    tools = ToolRuntime(store, emit, data_dir=tmp_path)
    model = CapturingModel()
    runs = RunController(store, model, emit, cognition=cog, tools=tools)
    yield store, cog, model, runs
    for rid in list(runs._active):
        await runs.cancel(rid)
    await dispose_engine(engine)


async def _turn(runs, conversation_id, text):
    started = await runs.send(conversation_id=conversation_id, text=text)
    active = runs._active.get(started["run_id"])
    if active:
        await asyncio.wait_for(active.task, timeout=10)
    return started


async def test_history_mentions_reach_the_next_turns_context(runs_rig) -> None:
    """上一轮聊到咖啡，这一轮问无关问题，咖啡事实仍经触发通道进入上下文。"""

    store, cog, model, runs = runs_rig
    await _fact(cog, "likes", "咖啡")
    first = await _turn(runs, None, "周末我去喝了咖啡，那家店不错。")
    await _turn(runs, first["conversation_id"], "今天天气怎么样")
    system = str(model.calls[-1]["system"])
    assert '"o":"咖啡"' in system, "历史里聊到的事实没有进入本轮上下文"


async def test_a_triggered_fact_carries_its_evidence_quote(runs_rig) -> None:
    """触发事实经同一条 quote 管线：上下文行带 q 字段（来源原话引文）。

    quote 循环遍历的是 merged 全体（含触发事实），这里钉住的是行为：
    触发进入上下文的那一行必须与查询检索的事实同形——引文让「她为什么
    记得这个」可核验，触发通道不能是二等公民。
    """

    store, cog, model, runs = runs_rig
    await _fact(cog, "likes", "咖啡")
    first = await _turn(runs, None, "周末我去喝了咖啡，那家店不错。")
    await _turn(runs, first["conversation_id"], "今天天气怎么样")
    system = str(model.calls[-1]["system"])
    assert '"o":"咖啡"' in system
    # 事实行与引文同在：q 的值来自 evidence 原话（append_evidence 的内容）。
    assert '"q":"用户likes咖啡"' in system, (
        "触发事实进入上下文但没有携带来源引文——quote 管线没有覆盖触发通道"
    )


async def test_the_current_message_alone_does_not_use_the_trigger_channel(runs_rig) -> None:
    """对照：没有历史提及时，无关查询的上下文里没有这条事实。"""

    store, cog, model, runs = runs_rig
    await _fact(cog, "likes", "咖啡")
    await _turn(runs, None, "今天天气怎么样")
    system = str(model.calls[-1]["system"])
    assert '"o":"咖啡"' not in system