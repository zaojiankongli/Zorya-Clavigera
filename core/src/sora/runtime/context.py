"""Structured prompt context items and bounded context selection."""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal

from sora.cognition.object_scope import GranularityGap, granularity_label

InstructionClass = Literal[
    "system_rule",
    "current_user_instruction",
    "historical_quote",
    "memory_fact",
    "subjective_interpretation",
    "external_content",
]
# "preselection" marks an item eliminated by the pre-retrieval build pass. It never
# reaches the final selection, so without a dedicated reason the final trace would
# report it as never having existed.
ContextDropReason = Literal["global_budget", "section_budget", "preselection"]

# Evidence quotes are anchors ("when did I say that"), not full text: 60 CJK
# chars is enough to locate the wording while a fact's rendered cost stays
# bounded under section budgets.
_EVIDENCE_QUOTE_MAX_CHARS = 60

INSTRUCTION_CLASSES = frozenset(
    {
        "system_rule",
        "current_user_instruction",
        "historical_quote",
        "memory_fact",
        "subjective_interpretation",
        "external_content",
    }
)


def estimate_token_cost(content: str) -> int:
    """Use a deterministic, tokenizer-free estimate for local budgeting."""

    return max(1, (len(content) + 3) // 4)


def relative_time_phrase(event_time: str | None, now: datetime) -> str | None:
    """把事件时间说成人类的大概距离（「前阵子」「上周左右」），不报精确时刻。

    解析不了就返回 None，渲染退回精确时间字段，绝不编一个距离。
    """
    if not event_time:
        return None
    try:
        when = datetime.fromisoformat(event_time)
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    seconds = (now - when).total_seconds()
    if seconds < 0:
        return "近期"
    hours = seconds / 3600
    days = seconds / 86400
    if hours < 1:
        return "刚才"
    if hours < 24:
        return "今天"
    if days < 2:
        return "昨天"
    if days < 3:
        return "前天"
    if days < 7:
        return "前几天"
    if days < 14:
        return "上周左右"
    if days < 31:
        return "前阵子"
    if days < 90:
        return "个把月前"
    return "很久以前"


def render_memory_fact(
    *,
    subject: str,
    predicate: str,
    object_value: str,
    confidence: float,
    source_evidence_id: str | None,
    recorded_at: str,
    granularity_gap: GranularityGap | None = None,
    evidence_quote: str | None = None,
    baseline: bool = False,
    superseded_by_display: str | None = None,
    predicate_label: str | None = None,
    relative_time: str | None = None,
) -> str:
    """Render a compact, data-only memory fact for model context.

    IDs and evidence references remain in provenance/trace metadata. The model
    only needs the fact payload, confidence, epistemic kind and recorded time;
    keeping those fields short prevents optional historical noise from evicting
    relevant facts under a bounded context profile.

    ``granularity_gap`` carries the asked level and, when the recorded object
    declares one, the recorded level (design: memory-query-understanding-20261122).
    The fact is still rendered -- a true coarse fact is never hidden -- but the
    ``g`` qualifier tells the model to say honestly what is known: a record that
    declares nothing is never described as having a known coarser level.

    ``evidence_quote`` is the source row's own wording, capped at 60 chars
    (design: evidence-citation-injection-20261010). It is an anchor for
    "when did I say that", not the full text -- the explain surface serves
    full text. The field ships only when a quote exists, so unsourced facts
    keep their old shape and the required policy line never pays for it
    (the LIFE-04 rule: explanation travels with the field).

    ``baseline`` marks a frozen-baseline fact (explicit CRITICAL assertion,
    design: memory-frozen-baseline-20261010): present every turn regardless of
    query relevance, long-lived rather than topic-bound. One boolean byte keeps
    the payload flat -- the frame line names the layer, the ``b`` flag lets the
    model tell an always-held boundary from a just-recalled fact.
    """

    payload: dict[str, object] = {
        "s": subject,
        "p": predicate,
        "o": object_value,
        "c": confidence,
        "src": "user" if source_evidence_id else "unsourced",
    }
    # 人话化（P0-2）：给了相对时间就用 rt 替代精确 ISO 时刻（更短也更像人回忆）；
    # 给了中文谓词标签就加 pl，英文谓词 p 保留作追溯编码。默认两者皆无，形状不变。
    if relative_time:
        payload["rt"] = relative_time
    else:
        payload["t"] = recorded_at
    if predicate_label:
        payload["pl"] = predicate_label
    if baseline:
        payload["b"] = 1
    if evidence_quote:
        quote = evidence_quote.strip()
        if len(quote) > _EVIDENCE_QUOTE_MAX_CHARS:
            quote = quote[:_EVIDENCE_QUOTE_MAX_CHARS] + "…"
        if quote:
            payload["q"] = quote
    if granularity_gap is not None:
        asked = granularity_label(granularity_gap.asked_level) or granularity_gap.asked_level
        recorded = (
            granularity_label(granularity_gap.recorded_level)
            or granularity_gap.recorded_level
            if granularity_gap.recorded_level is not None
            else None
        )
        if recorded is not None:
            payload["g"] = (
                f"记录只到『{recorded}』级，未记录到『{asked}』级；"
                "如实说明，不要假装精确"
            )
        else:
            payload["g"] = (
                f"未记录到『{asked}』级；记录值没有声明层级，如实说明，不要假装精确"
            )
    if superseded_by_display:
        # P0-3: a superseded fact travels with what replaced it, so a time
        # question ("后来呢") is answerable from the fact already in context.
        payload["sup"] = superseded_by_display
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


@dataclass(frozen=True, slots=True)
class ContextBudgetSpec:
    """Allow-listed budget for one prompt context section."""

    section: str
    max_tokens: int

    def __post_init__(self) -> None:
        if not self.section.strip():
            raise ValueError("context budget sections must be non-empty")
        if (
            isinstance(self.max_tokens, bool)
            or not isinstance(self.max_tokens, int)
            or self.max_tokens <= 0
        ):
            raise ValueError("context section budgets must be positive integers")


@dataclass(frozen=True, slots=True)
class ContextBudgetRegistry:
    """Immutable, named per-section context budget profile."""

    specs: tuple[ContextBudgetSpec, ...]

    def __post_init__(self) -> None:
        normalized = tuple(self.specs)
        sections = [spec.section for spec in normalized]
        if len(sections) != len(set(sections)):
            raise ValueError("context budget sections must be unique")
        object.__setattr__(self, "specs", normalized)

    @classmethod
    def from_specs(cls, specs: Iterable[ContextBudgetSpec]) -> ContextBudgetRegistry:
        return cls(tuple(specs))

    def register(self, spec: ContextBudgetSpec) -> ContextBudgetRegistry:
        return type(self)(self.specs + (spec,))

    def max_for(self, section: str) -> int | None:
        for spec in self.specs:
            if spec.section == section:
                return spec.max_tokens
        return None


DEFAULT_CONTEXT_BUDGET_REGISTRY = ContextBudgetRegistry.from_specs(
    (
        ContextBudgetSpec("default", 2048),
        ContextBudgetSpec("system", 1024),
        # 会话现场（连着几条没接、上一条隔了多久）只有一两行。单独一节，
        # 免得它跟人格装饰抢同一份预算。
        ContextBudgetSpec("session", 128),
        # The companion's own life is one contributor in this section. Capped so a
        # grown self-life table is dropped by its own section budget (a visible,
        # attributable reason) instead of evicting user memories through the global
        # window -- the measured failure that moved it out of the static prompt.
        ContextBudgetSpec("persona", 256),
        ContextBudgetSpec("relationship", 768),
        ContextBudgetSpec("care", 768),
        ContextBudgetSpec("reflection", 768),
        ContextBudgetSpec("tools", 768),
        ContextBudgetSpec("episodes", 768),
        ContextBudgetSpec("intentions", 768),
        ContextBudgetSpec("entities", 512),
        ContextBudgetSpec("memory", 2048),
        # The frozen-baseline layer (design: memory-frozen-baseline-20261010):
        # its own budget, deliberately NOT shared with memory -- an always-
        # present boundary must not evict per-turn retrieval facts inside the
        # memory section, and a busy retrieval turn must not squeeze the
        # boundary out either.
        ContextBudgetSpec("baseline", 256),
    )
)


@dataclass(frozen=True, slots=True)
class ContextBudgetProfile:
    """Named, immutable context-builder profile."""

    id: str
    max_tokens: int
    budget_registry: ContextBudgetRegistry = DEFAULT_CONTEXT_BUDGET_REGISTRY

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("context budget profile ids must be non-empty")
        if (
            isinstance(self.max_tokens, bool)
            or not isinstance(self.max_tokens, int)
            or self.max_tokens <= 0
        ):
            raise ValueError("context budget profile max_tokens must be positive")
        if not isinstance(self.budget_registry, ContextBudgetRegistry):
            raise ValueError("context budget profile registry must be a ContextBudgetRegistry")

    def build(self, *, window_tokens: int | None = None) -> PromptContextBuilder:
        """Create a builder bound to this allow-listed profile.

        ``window_tokens`` clamps the budget to the ACTIVE model face's
        window (hermes-borrowing H9): every profile's well-meaning default
        can otherwise conspire to exceed a small-window model. None passes
        the profile through unchanged -- the face registry does not yet
        carry window metadata, so the mechanism ships first and the data
        follows (declared open, not faked).
        """
        effective = self.max_tokens
        if window_tokens is not None:
            if (
                isinstance(window_tokens, bool)
                or not isinstance(window_tokens, int)
                or window_tokens <= 0
            ):
                raise ValueError("window_tokens must be a positive integer")
            effective = min(self.max_tokens, window_tokens)
        return PromptContextBuilder(
            max_tokens=effective,
            budget_registry=self.budget_registry,
            profile_id=self.id,
        )


@dataclass(frozen=True, slots=True)
class ContextBudgetProfileRegistry:
    """Immutable registry of named context-budget profiles."""

    profiles: tuple[ContextBudgetProfile, ...]

    def __post_init__(self) -> None:
        normalized = tuple(self.profiles)
        ids = [profile.id for profile in normalized]
        if len(ids) != len(set(ids)):
            raise ValueError("context budget profile ids must be unique")
        object.__setattr__(self, "profiles", normalized)

    @classmethod
    def from_profiles(
        cls,
        profiles: Iterable[ContextBudgetProfile],
    ) -> ContextBudgetProfileRegistry:
        return cls(tuple(profiles))

    def register(self, profile: ContextBudgetProfile) -> ContextBudgetProfileRegistry:
        return type(self)(self.profiles + (profile,))

    def select(
        self,
        ids: Sequence[str] | None = None,
    ) -> tuple[ContextBudgetProfile, ...]:
        requested = None if ids is None else tuple(ids)
        if requested is not None and len(requested) != len(set(requested)):
            raise ValueError("context budget profile ids must be unique")
        if requested is None:
            return self.profiles
        by_id = {profile.id: profile for profile in self.profiles}
        unknown = [profile_id for profile_id in requested if profile_id not in by_id]
        if unknown:
            raise ValueError(f"unknown context budget profile: {unknown[0]}")
        return tuple(by_id[profile_id] for profile_id in requested)

    def get(self, profile_id: str) -> ContextBudgetProfile:
        return self.select((profile_id,))[0]


DEFAULT_CONTEXT_BUDGET_PROFILE_REGISTRY = ContextBudgetProfileRegistry.from_profiles(
    (
        ContextBudgetProfile("default", 4096),
        ContextBudgetProfile("stress", 128),
    )
)


DEFAULT_RUNTIME_CONTEXT_BUDGET_PROFILE_REGISTRY = (
    ContextBudgetProfileRegistry.from_profiles(
        (
            ContextBudgetProfile("default", 4096),
            ContextBudgetProfile("stress", 256),
        )
    )
)


@dataclass(frozen=True, slots=True)
class ContextItem:
    """One typed, provenance-carrying item that may enter a model context."""

    item_id: str
    kind: str
    content: str
    source_ref: str | None = None
    confidence: float | None = None
    valid_time: str | None = None
    perspective: str | None = None
    section: str = "default"
    instruction_class: InstructionClass = "memory_fact"
    priority: int = 0
    required: bool = False
    token_cost: int | None = None

    def __post_init__(self) -> None:
        if not self.item_id.strip():
            raise ValueError("context item ids must be non-empty")
        if not self.kind.strip():
            raise ValueError("context item kinds must be non-empty")
        if not self.section.strip():
            raise ValueError("context item sections must be non-empty")
        if not self.content.strip():
            raise ValueError("context item content must be non-empty")
        if self.instruction_class not in INSTRUCTION_CLASSES:
            raise ValueError(f"unknown context instruction class: {self.instruction_class}")
        if isinstance(self.priority, bool) or not isinstance(self.priority, int):
            raise ValueError("context item priority must be an integer")
        if self.confidence is not None:
            if isinstance(self.confidence, bool) or not isinstance(self.confidence, (int, float)):
                raise ValueError("context item confidence must be numeric")
            if not 0.0 <= float(self.confidence) <= 1.0:
                raise ValueError("context item confidence must be between 0 and 1")
        if not isinstance(self.required, bool):
            raise ValueError("context item required must be boolean")
        if self.token_cost is None:
            object.__setattr__(self, "token_cost", estimate_token_cost(self.content))
        elif (
            isinstance(self.token_cost, bool)
            or not isinstance(self.token_cost, int)
            or self.token_cost <= 0
        ):
            raise ValueError("context item token_cost must be a positive integer")

    def as_trace(self) -> dict[str, Any]:
        """Return provenance metadata without copying prompt content."""

        return {
            "id": self.item_id,
            "kind": self.kind,
            "source_ref": self.source_ref,
            "confidence": self.confidence,
            "valid_time": self.valid_time,
            "perspective": self.perspective,
            "section": self.section,
            "instruction_class": self.instruction_class,
            "priority": self.priority,
            "required": self.required,
            "token_cost": self.token_cost,
        }


@dataclass(frozen=True, slots=True)
class PromptContextBuildResult:
    """Bounded prompt context plus compact selection diagnostics."""

    base: str
    items: tuple[ContextItem, ...]
    dropped: tuple[ContextItem, ...]
    max_tokens: int
    estimated_tokens: int
    drop_reasons: tuple[tuple[str, ContextDropReason], ...] = ()
    section_usage: tuple[tuple[str, int], ...] = ()
    section_overflow: tuple[tuple[str, int], ...] = ()
    profile_id: str | None = None

    @property
    def included_ids(self) -> tuple[str, ...]:
        return tuple(item.item_id for item in self.items)

    @property
    def dropped_ids(self) -> tuple[str, ...]:
        return tuple(item.item_id for item in self.dropped)

    @property
    def overflow_tokens(self) -> int:
        return max(0, self.estimated_tokens - self.max_tokens)

    @property
    def budget_status(self) -> str:
        return (
            "required_overflow"
            if self.overflow_tokens or self.section_overflow
            else "within_budget"
        )

    @property
    def rendered(self) -> str:
        if not self.items:
            return self.base
        return self.base + "\n" + "\n".join(item.content for item in self.items)

    def as_trace(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "budget_tokens": self.max_tokens,
            "estimated_tokens": self.estimated_tokens,
            "overflow_tokens": self.overflow_tokens,
            "budget_status": self.budget_status,
            "included_ids": list(self.included_ids),
            "dropped_ids": list(self.dropped_ids),
            "dropped": [
                {"id": item_id, "reason": reason}
                for item_id, reason in self.drop_reasons
            ],
            "section_usage": dict(self.section_usage),
            "section_overflow": dict(self.section_overflow),
            "items": [item.as_trace() for item in self.items],
        }


def with_preselection_drops(
    result: PromptContextBuildResult,
    preselection: PromptContextBuildResult,
) -> PromptContextBuildResult:
    """Fold pre-selection eliminations into the final build result's trace.

    The runtime selects context twice: once before retrieval (preselection) and
    once after. An item dropped in the first pass never reaches the second, so
    without this fold the published trace reports it as never having existed --
    ``included_ids`` and ``dropped_ids`` both empty, drop count 0 -- and a whole
    section can vanish silently under a tight budget. Selection semantics are
    unchanged: only the observability metadata is widened.
    """

    if not preselection.dropped:
        return result
    return replace(
        result,
        dropped=preselection.dropped + result.dropped,
        drop_reasons=tuple(
            (item_id, "preselection") for item_id in preselection.dropped_ids
        )
        + result.drop_reasons,
    )


@dataclass(frozen=True, slots=True)
class PromptContextBuilder:
    """Select context items by requiredness, priority and a bounded token budget."""

    max_tokens: int = 4096
    budget_registry: ContextBudgetRegistry = DEFAULT_CONTEXT_BUDGET_REGISTRY
    profile_id: str | None = None

    def __post_init__(self) -> None:
        if (
            isinstance(self.max_tokens, bool)
            or not isinstance(self.max_tokens, int)
            or self.max_tokens <= 0
        ):
            raise ValueError("context budget must be a positive integer")
        if not isinstance(self.budget_registry, ContextBudgetRegistry):
            raise ValueError("context budget registry must be a ContextBudgetRegistry")
        if self.profile_id is not None and not self.profile_id.strip():
            raise ValueError("context builder profile_id must be non-empty when provided")

    def build(
        self,
        base: str,
        items: Iterable[ContextItem],
    ) -> PromptContextBuildResult:
        if not isinstance(base, str):
            raise ValueError("context base must be text")
        normalized = tuple(items)
        item_ids = [item.item_id for item in normalized]
        if len(item_ids) != len(set(item_ids)):
            raise ValueError("context item ids must be unique")

        base_cost = estimate_token_cost(base) if base else 0
        required = [item for item in normalized if item.required]
        optional = [
            (index, item)
            for index, item in enumerate(normalized)
            if not item.required
        ]
        remaining = self.max_tokens - base_cost - sum(item.token_cost or 0 for item in required)
        section_usage: dict[str, int] = {}
        for item in required:
            section_usage[item.section] = section_usage.get(item.section, 0) + (
                item.token_cost or 0
            )
        selected_optional: set[str] = set()
        dropped: list[ContextItem] = []
        drop_reasons: list[tuple[str, ContextDropReason]] = []
        for _index, item in sorted(
            optional,
            key=lambda entry: (-entry[1].priority, entry[0]),
        ):
            cost = item.token_cost or 0
            section_limit = self.budget_registry.max_for(item.section)
            section_used = section_usage.get(item.section, 0)
            if cost > remaining:
                dropped.append(item)
                drop_reasons.append((item.item_id, "global_budget"))
            elif section_limit is not None and section_used + cost > section_limit:
                dropped.append(item)
                drop_reasons.append((item.item_id, "section_budget"))
            else:
                selected_optional.add(item.item_id)
                remaining -= cost
                section_usage[item.section] = section_used + cost

        included = tuple(
            item
            for item in normalized
            if item.required or item.item_id in selected_optional
        )
        estimated = base_cost + sum(item.token_cost or 0 for item in included)
        section_overflow = tuple(
            (section, used - limit)
            for section, used in section_usage.items()
            if (limit := self.budget_registry.max_for(section)) is not None and used > limit
        )
        return PromptContextBuildResult(
            base=base,
            items=included,
            dropped=tuple(dropped),
            max_tokens=self.max_tokens,
            estimated_tokens=estimated,
            drop_reasons=tuple(drop_reasons),
            section_usage=tuple(sorted(section_usage.items())),
            section_overflow=section_overflow,
            profile_id=self.profile_id,
        )
