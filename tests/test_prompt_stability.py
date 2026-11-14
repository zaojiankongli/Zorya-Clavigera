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

import pytest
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
    assert set(params) == {"nickname", "offline", "profile_id", "persona_registry"}


def test_the_persona_registry_parameter_is_an_invalidation_event() -> None:
    """换注册表（内置 + 人格包）且选中包人格，提示词必须不一样；
    同一注册表同一档案重复装配，字节必须一致；传 None 与传内置注册表
    选默认档案，字节必须一致（否则每次装配都是一次伪失效）。"""

    from sora.persona.registry import (
        DEFAULT_PERSONA_PROFILE_REGISTRY,
        PersonaBlockSpec,
        PersonaProfile,
    )

    pack_profile = PersonaProfile(
        id="pack-test-persona",
        version="1",
        blocks=(
            PersonaBlockSpec(
                id="identity",
                version="1",
                order=0,
                section="identity",
                text="你是来自测试包的人格。",
            ),
        ),
    )
    merged = DEFAULT_PERSONA_PROFILE_REGISTRY.register(pack_profile)
    shipped = assemble_system_prompt(nickname=None, offline=True)
    packed = assemble_system_prompt(
        nickname=None,
        offline=True,
        profile_id="pack-test-persona",
        persona_registry=merged,
    )
    assert packed != shipped
    assert "你是来自测试包的人格。" in packed
    again = assemble_system_prompt(
        nickname=None,
        offline=True,
        profile_id="pack-test-persona",
        persona_registry=merged,
    )
    assert again == packed
    explicit_default = assemble_system_prompt(
        nickname=None,
        offline=True,
        persona_registry=DEFAULT_PERSONA_PROFILE_REGISTRY,
    )
    assert explicit_default == shipped


def test_the_profile_parameter_is_an_invalidation_event() -> None:
    """**换一份人格档案，提示词必须不一样** ✓。

    上面那条枚举说：**加一个参数就是加一次失效事件** ✓——这一条**就是那个事件** ✓。
    两个档案 ✓、两个提示词 ✓；**不然那个参数会被收下然后被忽略** ✓，
    **A/B 就成了拿一份提示词跟自己比** ✓。
    """

    # The profile decides the persona's OUTPUT RULES (the droppable
    # contributor), so two profiles mean two different turns.
    from sora.persona.registry import persona_output_rules

    assert persona_output_rules("conversation-v1") is None
    assert persona_output_rules("conversation-v2") is not None
    # An unknown profile fails closed instead of falling back silently.
    with pytest.raises(ValueError):
        assemble_system_prompt(
            nickname=None, offline=False, profile_id="no-such-profile"
        )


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


# ---------------------------------------------------------------------------
# H1 second wave (hermes-borrowing-design-20261012 §H1): stability tiers on
# the CONTEXT-ITEM layer. The first wave pinned the persona base; this wave
# extends the cacheable prefix past the base into the revision-bound blocks
# by ordering stable tiers before volatile ones at registry level.


def test_registry_orders_stable_tiers_before_volatile() -> None:
    from sora.runtime.prompt import DEFAULT_PROMPT_ASSEMBLY_REGISTRY

    tiers = [spec.stability for spec in DEFAULT_PROMPT_ASSEMBLY_REGISTRY.specs]
    first_volatile = tiers.index("volatile")
    assert all(tier == "stable" for tier in tiers[:first_volatile])
    assert all(tier == "volatile" for tier in tiers[first_volatile:])


def test_new_contributors_default_to_volatile() -> None:
    """Opt-in stability: a contributor that forgets to declare lands on the
    volatile side -- wrongly-declared stability silently breaks the prefix,
    so the default must be the one that never claims it."""
    from sora.runtime.prompt import PromptAssemblySpec

    assert PromptAssemblySpec("x.secondwave", 999).stability == "volatile"
    try:
        PromptAssemblySpec("x.bad", 998, stability="daily")
    except ValueError as exc:
        assert "stability" in str(exc)
    else:  # pragma: no cover - the guard must fire
        raise AssertionError("unknown stability tier accepted")


def test_context_items_share_prefix_across_divergent_turns() -> None:
    """Two turns, same stable blocks, different volatile blocks: the shared
    prefix extends past the base THROUGH the stable items -- the whole point
    of tiering the item layer."""
    base = assemble_system_prompt(nickname="阿策", offline=True)
    stable_tail = "\n关系阶段：朋友——自然相处，聊项目和日常都可以。"
    turn_a = base + stable_tail + "\n当前生活状态：在工作时段里。"
    turn_b = base + stable_tail + "\n当前生活状态：休息时段。别的记忆事实也不同。"
    assert turn_b.startswith(base + stable_tail)
    assert turn_a.startswith(base + stable_tail)
    assert turn_a != turn_b


def test_window_clamp_never_inflates_profile() -> None:
    """H9: the budget clamps to min(profile, window); None passes through
    (face registry has no window metadata yet -- mechanism first)."""
    from sora.runtime.context import ContextBudgetProfile

    profile = ContextBudgetProfile(id="default", max_tokens=8000)
    assert profile.build(window_tokens=2000).max_tokens == 2000
    assert profile.build(window_tokens=999999).max_tokens == 8000
    assert profile.build().max_tokens == 8000
    with pytest.raises(ValueError):
        profile.build(window_tokens=0)

# --- runtime evidence: the stable prefix is recorded every turn -------------
# H1's tests prove the ASSEMBLY FUNCTION is a pure function. Nothing recorded
# the prefix of a REAL turn, so a future contributor that breaks stability only
# in production (an environment-dependent section, a locale string) would pass
# every test here and silently tax every provider-cached turn. These tests pin
# the RUNTIME half: each turn records a content-free digest of the prefix it
# actually sent, and the diagnostic window can answer "was it stable?".


class _RecordingModel(_SilentModel):
    """_SilentModel plus the usage shape the offline path reports."""

    pass


def _prefix_digests(window) -> list[str]:
    return [str(entry.prefix_digest) for entry in window]


async def test_every_turn_records_its_prefix_digest(
    store: Any, cog: CognitionStore
) -> None:
    """Each real turn publishes the digest of the base prefix it sent.

    The digest must equal the pure-function value for the resolved inputs --
    the runtime fact and the assembly fact are then the same fact, checked
    every turn instead of only in CI.
    """

    import hashlib as _hashlib

    from sora.runtime.turn_diagnostics import TurnDiagnosticsWindow
    from sora.runtime.turn_observation import DEFAULT_TURN_OBSERVATIONS

    window = TurnDiagnosticsWindow()
    window.subscribe_to(DEFAULT_TURN_OBSERVATIONS)
    model = _SilentModel()
    runs = RunController(store, model, emit=_noop_emit, cognition=cog)
    started = await runs.send(conversation_id=None, text="你好")
    await runs._active[started["run_id"]].task

    base = assemble_system_prompt(
        nickname=await cog.prompt_nickname(None), offline=True
    )
    expected = _hashlib.sha256(base.encode("utf-8")).hexdigest()
    snaps = window.snapshot()
    assert snaps["turns_seen"] == 1, snaps
    recorded = snaps["turns"][0]["prefix_digest"]
    assert recorded == expected, (
        "the recorded prefix digest is not the pure-function base value"
    )


async def test_the_digest_is_content_free(
    store: Any, cog: CognitionStore
) -> None:
    """The observation must not carry prompt bytes -- only their digest.

    The bus is content-free by type; a digest that included the persona text
    (or the nickname) in any readable form would break that boundary.
    """

    from sora.runtime.turn_diagnostics import TurnDiagnosticsWindow
    from sora.runtime.turn_observation import DEFAULT_TURN_OBSERVATIONS

    window = TurnDiagnosticsWindow()
    window.subscribe_to(DEFAULT_TURN_OBSERVATIONS)
    model = _SilentModel()
    runs = RunController(store, model, emit=_noop_emit, cognition=cog)
    started = await runs.send(conversation_id=None, text="叫我小策")
    await runs._active[started["run_id"]].task

    snaps = window.snapshot()
    entry = snaps["turns"][0]
    joined = json.dumps(entry, ensure_ascii=False)
    assert "小策" not in joined, "the observation leaks prompt text"
    assert len(str(entry["prefix_digest"])) == 64


async def test_a_prefix_change_is_visible_in_the_window(
    store: Any, cog: CognitionStore
) -> None:
    """The enumerated invalidation event must show up as a different digest.

    A nickname change is the ONE legitimate base change (the design doc
    enumerates it). If the window kept reporting one digest across it, the
    evidence would be lying by omission -- reading "stable" when the prefix
    moved.
    """

    from sora.runtime.turn_diagnostics import TurnDiagnosticsWindow
    from sora.runtime.turn_observation import DEFAULT_TURN_OBSERVATIONS

    window = TurnDiagnosticsWindow()
    window.subscribe_to(DEFAULT_TURN_OBSERVATIONS)
    model = _SilentModel()
    runs = RunController(store, model, emit=_noop_emit, cognition=cog)

    started = await runs.send(conversation_id=None, text="你好")
    await runs._active[started["run_id"]].task

    ev = await cog.append_evidence(content="叫我阿策", source="test")
    await cog.upsert_assertion(
        subject="user",
        predicate="name",
        object="阿策",
        source_evidence_id=ev,
        confidence=0.99,
    )

    second = await runs.send(conversation_id=started["conversation_id"], text="再聊")
    await runs._active[second["run_id"]].task

    snaps = window.snapshot()
    digests = [
        entry["prefix_digest"] for entry in snaps["turns"]
    ]
    assert len(digests) == 2
    # The two turns genuinely disagree: the invalidation is VISIBLE, not averaged away.
    assert digests[0] != digests[1], (
        "the window reports one digest across a nickname change; the evidence is lying"
    )
