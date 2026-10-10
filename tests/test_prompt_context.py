from __future__ import annotations

import json

import pytest

from sora.runtime.context import (
    DEFAULT_CONTEXT_BUDGET_REGISTRY,
    ContextBudgetProfile,
    ContextBudgetProfileRegistry,
    ContextBudgetRegistry,
    ContextBudgetSpec,
    ContextItem,
    PromptContextBuilder,
    render_memory_fact,
    with_preselection_drops,
)


def _item(
    item_id: str,
    content: str,
    *,
    priority: int,
    required: bool = False,
) -> ContextItem:
    return ContextItem(
        item_id=item_id,
        kind="test",
        content=content,
        source_ref=f"test:{item_id}",
        instruction_class="memory_fact",
        priority=priority,
        required=required,
    )


def test_prompt_context_builder_keeps_required_items_and_drops_low_priority_items() -> None:
    required = _item("required", "R" * 40, priority=100, required=True)
    high = _item("high", "H" * 40, priority=80)
    low = _item("low", "L" * 40, priority=1)

    result = PromptContextBuilder(max_tokens=19).build(
        "base",
        (low, required, high),
    )

    assert result.included_ids == ("required",)
    assert result.dropped_ids == ("high", "low")
    assert result.rendered == "base\n" + required.content
    assert result.estimated_tokens > 0
    assert result.overflow_tokens == 0
    assert result.budget_status == "within_budget"
    assert result.as_trace()["dropped_ids"] == ["high", "low"]
    assert "content" not in result.as_trace()["items"][0]


def test_prompt_context_builder_restores_source_order_after_priority_selection() -> None:
    first = _item("first", "a", priority=1)
    second = _item("second", "b", priority=100)
    result = PromptContextBuilder(max_tokens=100).build("base", (first, second))

    assert result.included_ids == ("first", "second")
    assert result.rendered == "base\na\nb"


def test_context_item_rejects_invalid_confidence_and_duplicate_ids() -> None:
    with pytest.raises(ValueError, match="confidence"):
        ContextItem(
            item_id="bad",
            kind="test",
            content="x",
            instruction_class="memory_fact",
            confidence=2.0,
            priority=1,
        )

    first = _item("same", "a", priority=1)
    second = _item("same", "b", priority=1)
    with pytest.raises(ValueError, match="unique"):
        PromptContextBuilder(max_tokens=100).build("base", (first, second))


def test_memory_fact_renderer_keeps_provenance_out_of_compact_model_payload() -> None:
    rendered = render_memory_fact(
        subject="user",
        predicate="likes",
        object_value="咖啡",
        confidence=0.95,
        source_evidence_id="evidence-1",
        recorded_at="2026-01-01T00:00:00+00:00",
    )

    assert rendered == (
        '{"s":"user","p":"likes","o":"咖啡","c":0.95,'
        '"src":"user","t":"2026-01-01T00:00:00+00:00"}'
    )
    assert "evidence-1" not in rendered
    assert len(rendered) < 100


def test_memory_fact_renderer_ships_the_evidence_quote_with_the_field() -> None:
    """E6: a sourced fact carries its source's own wording as the q anchor."""

    rendered = render_memory_fact(
        subject="user",
        predicate="likes",
        object_value="爬山",
        confidence=0.9,
        source_evidence_id="ev-1",
        recorded_at="2026-01-01T00:00:00+00:00",
        evidence_quote="我周末喜欢去爬山，最好是大清早出发",
    )
    payload = json.loads(rendered)
    assert payload["q"] == "我周末喜欢去爬山，最好是大清早出发"


def test_memory_fact_renderer_keeps_the_old_shape_without_a_quote() -> None:
    """The q key travels with the quote only: unsourced facts keep their shape."""

    rendered = render_memory_fact(
        subject="user",
        predicate="likes",
        object_value="咖啡",
        confidence=0.95,
        source_evidence_id=None,
        recorded_at="2026-01-01T00:00:00+00:00",
        evidence_quote=None,
    )
    assert "q" not in json.loads(rendered)
    # A blank quote is the same as no quote, never an empty field.
    blank = render_memory_fact(
        subject="user",
        predicate="likes",
        object_value="咖啡",
        confidence=0.95,
        source_evidence_id="ev-2",
        recorded_at="2026-01-01T00:00:00+00:00",
        evidence_quote="   ",
    )
    assert "q" not in json.loads(blank)


def test_memory_fact_quote_is_capped_at_sixty_chars_with_an_ellipsis() -> None:
    """The quote is an anchor, not the full text (explain serves full text)."""

    long_text = "我" * 80
    rendered = render_memory_fact(
        subject="user",
        predicate="likes",
        object_value="长篇",
        confidence=0.9,
        source_evidence_id="ev-3",
        recorded_at="2026-01-01T00:00:00+00:00",
        evidence_quote=long_text,
    )
    quote = json.loads(rendered)["q"]
    assert len(quote) == 61  # 60 chars + the ellipsis
    assert quote.endswith("…")


def test_context_budget_profile_registry_is_immutable_and_named() -> None:
    default = ContextBudgetProfile("default", 4096)
    stress = ContextBudgetProfile("stress", 128)
    registry = ContextBudgetProfileRegistry.from_profiles((default, stress))

    assert [profile.id for profile in registry.select()] == ["default", "stress"]
    assert registry.get("stress").build().profile_id == "stress"
    extension = registry.register(ContextBudgetProfile("compact", 256))
    assert [profile.id for profile in registry.profiles] == ["default", "stress"]
    assert extension.get("compact").max_tokens == 256

    with pytest.raises(ValueError, match="unknown context budget profile"):
        registry.get("missing")
    with pytest.raises(ValueError, match="profile ids must be unique"):
        ContextBudgetProfileRegistry.from_profiles((default, default))


def test_prompt_context_builder_enforces_section_budget_and_reports_reason() -> None:
    registry = ContextBudgetRegistry.from_specs(
        (
            ContextBudgetSpec("memory", 5),
            ContextBudgetSpec("reflection", 10),
        )
    )
    first = ContextItem(
        item_id="memory-high",
        kind="memory",
        content="first",
        section="memory",
        priority=10,
        token_cost=5,
    )
    second = ContextItem(
        item_id="memory-low",
        kind="memory",
        content="second",
        section="memory",
        priority=1,
        token_cost=5,
    )
    reflection = ContextItem(
        item_id="reflection",
        kind="reflection",
        content="third",
        section="reflection",
        priority=1,
        token_cost=5,
    )

    result = PromptContextBuilder(
        max_tokens=100,
        budget_registry=registry,
    ).build("base", (second, reflection, first))

    assert result.included_ids == ("reflection", "memory-high")
    assert result.dropped_ids == ("memory-low",)
    assert result.drop_reasons == (("memory-low", "section_budget"),)
    assert result.section_usage == (("memory", 5), ("reflection", 5))
    assert result.as_trace()["dropped"] == [
        {"id": "memory-low", "reason": "section_budget"}
    ]


def test_the_default_budget_registry_caps_the_persona_section() -> None:
    """The self-life contributor's section has its own ceiling.

    Without a per-section budget a grown self-life table is dropped, if at all, by
    the global window -- evicting user memories through a side door instead of by an
    attributable reason.
    """

    persona_budget = DEFAULT_CONTEXT_BUDGET_REGISTRY.max_for("persona")
    assert persona_budget is not None
    assert persona_budget < DEFAULT_CONTEXT_BUDGET_REGISTRY.max_for("memory")  # type: ignore[operator]


def test_preselection_drops_are_folded_into_the_final_trace() -> None:
    """An item dropped before retrieval never reaches the final build.

    The final trace used to report such an item as never having existed -- both
    ``included_ids`` and ``dropped_ids`` empty -- so a whole section could vanish
    silently under a tight budget.
    """

    builder = PromptContextBuilder(max_tokens=30)
    fat = _item("persona.self_life", "我" * 200, priority=40)
    preselection = builder.build("base", (fat,))
    assert preselection.dropped_ids == ("persona.self_life",)

    final = builder.build("base", ())
    merged = with_preselection_drops(final, preselection)

    assert merged.included_ids == ()
    assert merged.dropped_ids == ("persona.self_life",)
    assert merged.drop_reasons == (("persona.self_life", "preselection"),)
    assert merged.as_trace()["dropped"] == [
        {"id": "persona.self_life", "reason": "preselection"}
    ]
    # Observability only: selection results and the rendered prompt are untouched.
    assert merged.rendered == final.rendered
    assert merged.items == final.items


def test_preselection_drops_are_a_noop_when_nothing_was_dropped() -> None:
    builder = PromptContextBuilder(max_tokens=100)
    item = _item("a", "a", priority=1)
    preselection = builder.build("base", (item,))
    final = builder.build("base", (item,))

    assert with_preselection_drops(final, preselection) is final
