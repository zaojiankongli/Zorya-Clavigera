from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.ports.model import ModelChunk
from sora.runtime.prompt import (
    DEFAULT_PROMPT_ASSEMBLY_REGISTRY,
    PromptAssemblyRegistry,
    PromptAssemblySpec,
)
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


def test_prompt_assembly_registry_is_ordered_and_immutable() -> None:
    # Stability ordering (hermes-borrowing H1, second wave): the five
    # stable/revision-bound blocks render first, then volatile blocks in
    # declared order -- the stable prefix is what provider caching matches.
    assert [spec.id for spec in DEFAULT_PROMPT_ASSEMBLY_REGISTRY.specs] == [
        "committer.snapshot",
        "relationship.prompt_snippet",
        "care.prompt_context",
        "memory.critical_baseline",
        "activity.active_agreements",
        # 她说话的样子：规则说的是不要什么，示例说的是像这样。
        "persona.exemplars",
        # 这一段对话的位置：对方连着发了几条还没人接、上一条隔了多久。逐字
        # 历史模型看得到，看不到的是「这是第几条」与「隔了多久才又开口」。
        "session.context",
        # The local clock and weekday (audit G-10): a fact about the machine,
        # in the prompt every turn, as the ruler's assembly order asks.
        "time.context",
        # Her current mood (audit G-01): the state the voice path and the IPC
        # surface already read, finally reaching the words she uses. Volatile
        # and droppable like every other subjective line.
        "persona.mood",
        "persona.self_life",
        "needs.signal",
        "energy.load",
        # The persona's output rules and its one negative example. Persona, but
        # not the persona's identity: style notes, so they are droppable and a
        # tight window gives them up before it gives up the user's facts.
        "persona.output_rules",
        # What you two have actually done together (audit G-03): the three
        # countable things the persona ruler names.
        "relationship.address",
        "relationship.history",
        "reflection.list_active",
        # The moments the person recorded as shared history
        # (temporal-rituals §7). Volatile like the rest of this tier: a
        # landmark is a record of the past, not a standing fact about now.
        "temporal.landmarks",
        # The memes the person established (shared-culture §2). Volatile like
        # the rest of this tier: a meme that is taken back must not stay in a
        # cached prefix.
        "culture.memes",
        # The rituals you agreed on (temporal-rituals §8). When one is due --
        # or was missed -- she asks, she does not accuse (§15/§13).
        "temporal.rituals",
        # How long the app was not running (temporal-rituals §6): a reunion is
        # a moment, and it says the time that passed -- as a fact, never as a
        # debt and never as "I was waiting for you".
        "temporal.absence",
        "recent_tool_evidence",
        "episodes.list_open",
        "intentions.propose",
        # 她记着、还没定下来的事：与上面那条互补，那条只在对方提到 cue 时
        # 才开口，一条约定如果对方一直不提就永远不会被接回来。
        "intentions.open_loops",
        "life.recent",
        "life.today",
        "inner.questions",
        "skills.index",
        # 节目单（G9）：stage 下每个回合都要知道自己处在哪一段，于是
        # 「这一段一次最多几句」对回复本身也成立。companion 下贡献 None。
        "programme.segment",
        # 话题线（G9）：她这一段在讲什么、讲过哪些要点、还有什么没问完。
        # 写入面是 topic_note 工具，读取面只有这一项。
        "topic.thread",
        # 画面感知（G1）：她自己抓到的屏幕观察。只在打开感知并真的描述过一帧
        # 时才有值；屏幕内容是最容易被误当成事实的一类输入。
        "perception.screen",
    ]
    extra = PromptAssemblySpec("custom.context", 100)
    extended = DEFAULT_PROMPT_ASSEMBLY_REGISTRY.register(extra)
    assert all(spec.id != extra.id for spec in DEFAULT_PROMPT_ASSEMBLY_REGISTRY.specs)
    assert extended.specs[-1] is extra
    assert [spec.id for spec in extended.select(("custom.context",))] == [
        "custom.context"
    ]
    with pytest.raises(ValueError, match="unknown prompt assembly step"):
        extended.select(("missing",))
    with pytest.raises(ValueError, match="step ids must be unique"):
        extended.select(("custom.context", "custom.context"))


def test_prompt_assembly_registry_rejects_duplicate_order() -> None:
    with pytest.raises(ValueError, match="orders must be unique"):
        PromptAssemblyRegistry.from_specs(
            (
                PromptAssemblySpec("one", 1),
                PromptAssemblySpec("two", 1),
            )
        )


class _CapturingModel:
    profile_id = "configured-test-model"
    supports_tools = False

    def __init__(self) -> None:
        self.systems: list[str] = []

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        self.systems.append(str(kwargs["system"]))
        yield ModelChunk(text="收到。", done=True)


@pytest_asyncio.fixture
async def prompt_runtime(tmp_path: Path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    model = _CapturingModel()
    events: list[tuple[str, dict]] = []

    async def emit(kind: str, payload: dict) -> None:
        events.append((kind, payload))

    async def custom_handler(_user_text: str) -> str:
        return "扩展上下文已接入。"

    async def broken_handler(_user_text: str) -> str:
        raise RuntimeError("optional context failed")

    registry = PromptAssemblyRegistry.from_specs(
        (
            PromptAssemblySpec("custom.context", 90),
            PromptAssemblySpec("broken.context", 100),
        )
    )
    runs = RunController(
        store,
        model,
        emit,
        prompt_registry=registry,
        prompt_handlers={
            "custom.context": custom_handler,
            "broken.context": broken_handler,
        },
    )
    try:
        yield runs, model
    finally:
        for run_id in list(runs._active):
            await runs.cancel(run_id)
        await dispose_engine(engine)


@pytest.mark.asyncio
async def test_run_controller_uses_injected_prompt_extension(prompt_runtime) -> None:
    runs, model = prompt_runtime
    started = await runs.send(conversation_id=None, text="你好")
    active = runs._active.get(started["run_id"])
    if active is not None:
        await asyncio.wait_for(active.task, timeout=5)
    assert model.systems and "扩展上下文已接入。" in model.systems[-1]
