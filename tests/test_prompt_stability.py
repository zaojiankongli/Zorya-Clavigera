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
"""

from __future__ import annotations

from datetime import datetime

from sora.runtime.context import ContextItem, PromptContextBuilder
from sora.runtime.runs import assemble_system_prompt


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
