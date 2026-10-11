"""Stable-prefix invariants for the system prompt (Hermes ch16 adoption).

Design: docs/compose/spec/hermes-inspired-tool-registry-20261010.md §6.1.

Hermes splits its system prompt into stable / context / volatile layers and
treats "the stable prefix is byte-identical across turns" as a prompt-cache
invariant: whatever a provider can match byte-for-byte from the start of the
system message is cacheable, and every volatile byte that leaks into the
prefix silently taxes every turn.

Sora's shape: base = static persona profile (+ nickname/offline runtime
suffixes), dynamic context items are appended after it under budget
selection. These tests pin the three properties that make the prefix
cache-friendly, so a future contributor cannot accidentally move volatile
data into the stable layer without a red test:

1. the persona base is deterministic and contains no wall-clock readings;
2. every rendered prompt starts with the full base bytes (items only append);
3. two turns with different dynamic content still share the base as a common
   prefix (the divergence point never moves before the end of the base).

H1 acceptance (survey §H1, design
docs/compose/spec/sp-stable-prefix-invariants-20261011.md) adds the runtime
half: the base segment that reaches the model is byte-stable across real
turns of one conversation, the invalidation events are enumerated (nickname
value change, offline bit flip) with divergence pinned to the volatile tail
slots, and the tool schema the model sees is byte-stable across calls.
"""

from __future__ import annotations

import hashlib
import inspect
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.capability.tools import ToolRuntime
from sora.cognition.store import CognitionStore
from sora.runtime.context import ContextItem, PromptContextBuilder
from sora.runtime.runs import RunController, assemble_system_prompt
from sora.store import apply_migrations, create_engine, dispose_engine


def _item(item_id: str, content: str, *, required: bool = False) -> ContextItem:
    return ContextItem(
        item_id=item_id,
        kind="test",
        content=content,
        source_ref="test:stable",
        section="default",
        instruction_class="memory_fact",
        required=required,
    )


def test_persona_base_is_deterministic_across_calls() -> None:
    a = assemble_system_prompt(nickname="阿策", offline=True)
    b = assemble_system_prompt(nickname="阿策", offline=True)
    assert a == b
    # Online mode is likewise stable for identical inputs.
    c = assemble_system_prompt(nickname="阿策", offline=False)
    d = assemble_system_prompt(nickname="阿策", offline=False)
    assert c == d
    assert c != a  # the mode suffix is the only intended difference


def test_persona_base_carries_no_wall_clock_readings() -> None:
    """A timestamp in the stable layer would invalidate every provider cache.

    Pin the absence of the current date/time in every common rendering, so
    "just add datetime.now() to the persona" fails here first.
    """
    now = datetime.now()
    volatile_needles = (
        now.strftime("%Y-%m-%d"),
        now.strftime("%Y/%m/%d"),
        now.strftime("%H:%M"),
        now.strftime("%Y年%m月%d日"),
    )
    for kwargs in (
        {"nickname": None, "offline": True},
        {"nickname": "阿策", "offline": False},
    ):
        base = assemble_system_prompt(**kwargs)
        for needle in volatile_needles:
            assert needle not in base, f"volatile reading {needle!r} leaked into persona base"


def test_rendered_prompt_keeps_base_as_exact_prefix() -> None:
    base = assemble_system_prompt(nickname="阿策", offline=True)
    builder = PromptContextBuilder(max_tokens=4096)
    items = (
        _item("t.one", "第一条动态内容"),
        _item("t.two", "第二条动态内容"),
    )
    result = builder.build(base, items)
    assert result.rendered.startswith(base)
    # Structure pin: after the base, the rendering is exactly the selected
    # items joined by newlines -- nothing interleaved into the stable layer.
    tail = result.rendered[len(base) :]
    assert tail == "\n" + "\n".join(item.content for item in result.items)


def test_two_turns_diverge_only_after_the_stable_base() -> None:
    base = assemble_system_prompt(nickname="阿策", offline=True)
    builder = PromptContextBuilder(max_tokens=4096)
    turn_a = builder.build(base, (_item("t.a", "回合A的记忆"),)).rendered
    turn_b = builder.build(base, (_item("t.b", "回合B完全不同的记忆"),)).rendered
    assert turn_a != turn_b
    common = 0
    for ca, cb in zip(turn_a, turn_b, strict=False):
        if ca != cb:
            break
        common += 1
    assert common >= len(base), (
        "dynamic content changed the shared prefix before the end of the stable base; "
        "provider prompt caching would miss from that byte onward"
    )


def test_budget_drops_never_touch_the_base() -> None:
    """Even when every optional item is dropped, the base survives verbatim."""
    base = assemble_system_prompt(nickname="阿策", offline=True)
    tight = PromptContextBuilder(max_tokens=max(1, len(base) // 4 + 1))
    result = tight.build(base, (_item("t.big", "很长的动态内容" * 200),))
    assert result.rendered.startswith(base)
    assert result.dropped_ids == ("t.big",)


# ---------------------------------------------------------------------------
# H1 acceptance: cross-turn byte stability on the real turn path and the
# enumerated invalidation events (design:
# docs/compose/spec/sp-stable-prefix-invariants-20261011.md). The base is a
# pure function of (nickname, offline) over the static profile registry, so
# per-turn recomputation *is* invalidation -- no snapshot to grow stale, and
# no local freeze is built until F1 gives provider caching a consumer.


class _SilentModel:
    """Records the system prompt each turn receives (H2 harness shape)."""

    profile_id = "offline-v1"
    supports_tools = False

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def stream(self, *, system, history, user_text, tools=None):
        self.calls.append({"system": system})
        yield type("C", (), {"text": "好。", "done": True})()


async def _noop_emit(_type: str, _payload: dict) -> None:
    return None


class _NullStore:
    """Minimal conversation-store double for prompt-level tests."""

    def __getattr__(self, name: str) -> Any:
        raise AttributeError(f"unexpected store call in stability test: {name}")


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def cog(engine: AsyncEngine):
    return CognitionStore(engine)


@pytest_asyncio.fixture
async def store(engine: AsyncEngine):
    from sora.application.conversation import ConversationStore

    cs = ConversationStore(engine)
    await cs.ensure_schema()
    return cs


async def test_system_bytes_stable_across_real_turns(
    store: Any, cog: CognitionStore
) -> None:
    """H1 acceptance: one conversation, four turns, divergent content.

    The base segment of what reaches the model is sha256-stable across all
    turns and equals the pure-function value for the resolved inputs -- the
    survey's 「同一会话 N 轮的 SP 字节哈希稳定」 pinned on the runtime path,
    not just the assembly function.
    """
    model = _SilentModel()
    runs = RunController(store, model, emit=_noop_emit, cognition=cog)
    started = await runs.send(conversation_id=None, text="今天天气如何？")
    await runs._active[started["run_id"]].task
    conversation_id = started["conversation_id"]
    for text in ("我昨晚没睡好", "帮我记一下周三要开会", "随便聊聊别的"):
        nxt = await runs.send(conversation_id=conversation_id, text=text)
        await runs._active[nxt["run_id"]].task

    base = assemble_system_prompt(
        nickname=await cog.prompt_nickname(None), offline=True
    )
    assert len(model.calls) == 4
    base_hashes = {
        hashlib.sha256(str(call["system"])[: len(base)].encode("utf-8")).hexdigest()
        for call in model.calls
    }
    assert len(base_hashes) == 1, "base bytes drifted across turns of one conversation"
    for call in model.calls:
        assert str(call["system"]).startswith(base), (
            "runtime base is not the pure-function value for the resolved inputs"
        )


async def test_nickname_change_is_an_enumerated_invalidation_event(
    store: Any, cog: CognitionStore
) -> None:
    """A nickname value change is the semantic base-invalidation event.

    The correction must land on the very next turn (per-turn recomputation,
    no snapshot to grow stale), and the divergence must start at the nickname
    line: the static identity layer before it stays byte-identical -- volatile
    slots live at the base tail, so a provider prefix cache keeps everything
    up to the slot.
    """
    ev = await cog.append_evidence(content="叫我阿策", source="test")
    await cog.upsert_assertion(
        subject="user",
        predicate="name",
        object="阿策",
        source_evidence_id=ev,
        confidence=0.5,
    )
    model = _SilentModel()
    runs = RunController(store, model, emit=_noop_emit, cognition=cog)
    started = await runs.send(conversation_id=None, text="你好")
    await runs._active[started["run_id"]].task
    first = str(model.calls[-1]["system"])

    ev2 = await cog.append_evidence(content="以后叫我小策", source="test")
    await cog.upsert_assertion(
        subject="user",
        predicate="name",
        object="小策",
        source_evidence_id=ev2,
        confidence=0.9,
    )
    nxt = await runs.send(conversation_id=started["conversation_id"], text="你好")
    await runs._active[nxt["run_id"]].task
    second = str(model.calls[-1]["system"])

    assert await cog.prompt_nickname(None) == "小策", (
        "correction did not outrank the earlier name"
    )
    base_first = assemble_system_prompt(nickname="阿策", offline=True)
    base_second = assemble_system_prompt(nickname="小策", offline=True)
    assert first.startswith(base_first)
    assert second.startswith(base_second)
    assert "对方的称呼：「阿策」" not in second, "stale nickname survived the correction"
    # Divergence starts at the nickname line (second-to-last of the base):
    # every byte of the static identity layer before it is shared.
    assert base_first.splitlines()[:-2] == base_second.splitlines()[:-2]


def test_offline_flip_changes_only_the_mode_line() -> None:
    """The offline bit is the other enumerated event: flipping it rewrites
    exactly the final mode line; every byte before it is shared."""
    offline = assemble_system_prompt(nickname="阿策", offline=True)
    online = assemble_system_prompt(nickname="阿策", offline=False)
    assert offline.splitlines()[:-1] == online.splitlines()[:-1]
    assert offline.splitlines()[-1] != online.splitlines()[-1]


def test_assembly_signature_pins_the_invalidation_enumeration() -> None:
    """The enumeration is executable: base inputs are exactly these two.

    Adding a parameter to assemble_system_prompt is adding an invalidation
    event -- the corresponding event test must land in the same change.
    """
    params = inspect.signature(assemble_system_prompt).parameters
    assert set(params) == {"nickname", "offline"}


async def test_tool_schema_stable_across_calls(tmp_path: Path) -> None:
    """Hermes invariant #2: same registry state -> byte-identical tool defs.

    The model sees tool schemas through ToolRuntime.visible_openai_tool_defs
    every round; any ordering or rendering drift between turns would silently
    tax the provider cache the same way a drifting system prompt does.
    """
    runtime = ToolRuntime(_NullStore(), _noop_emit, data_dir=tmp_path)
    before = json.dumps(
        await runtime.visible_openai_tool_defs(), ensure_ascii=False, sort_keys=True
    )
    again = json.dumps(
        await runtime.visible_openai_tool_defs(), ensure_ascii=False, sort_keys=True
    )
    assert before, "no tool defs registered -- this pin is vacuous"
    assert before == again
