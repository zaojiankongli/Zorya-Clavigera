"""Attribute an offline Core turn's SQL statements to modules and components.

This is a count-based performance probe: it reports how many SQL statements
reach each Core subsystem during a fully wired local turn. It makes no Provider
calls and has no wall-clock threshold.
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import json
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from sora.scratch import pin_scratch_root_or_force

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sora.performance import (  # noqa: E402
    DEFAULT_SQL_ATTRIBUTION_REGISTRY,
    SQL_ATTRIBUTION_OTHER,
    SqlAttributionRegistry,
)

BILLING: collections.Counter[str] = collections.Counter()
_ORIGINAL_METHODS: dict[str, object] = {}


def _attribute() -> None:
    """Bill a statement to the innermost sora.* coroutine frame."""
    frame = sys._getframe(2)
    owner = "<unknown>"
    while frame is not None:
        module = frame.f_globals.get("__name__", "")
        if module.startswith("sora.") or module == "sora":
            owner = f"{module}:{frame.f_code.co_name}"
            break
        frame = frame.f_back
    BILLING[owner] += 1


def install() -> None:
    from sqlalchemy.ext.asyncio.engine import AsyncConnection

    if _ORIGINAL_METHODS:
        return
    for name in ("execute", "exec_driver_sql"):
        original = getattr(AsyncConnection, name)
        _ORIGINAL_METHODS[name] = original

        def make(original_method):
            async def wrapper(self, *args, **kwargs):
                _attribute()
                return await original_method(self, *args, **kwargs)

            return wrapper

        setattr(AsyncConnection, name, make(original))


def _component_for(owner: str) -> str:
    module = owner.partition(":")[0]
    return DEFAULT_SQL_ATTRIBUTION_REGISTRY.component_for(module)


def _classify_owner(
    owner: str,
    *,
    registry: SqlAttributionRegistry = DEFAULT_SQL_ATTRIBUTION_REGISTRY,
) -> tuple[str, str]:
    """Return ``(component, coverage_status)`` for one caller owner."""

    module = owner.partition(":")[0]
    if module == "<unknown>":
        return SQL_ATTRIBUTION_OTHER, "unknown_owner"
    component = registry.component_for(module)
    if component == SQL_ATTRIBUTION_OTHER:
        return component, "unmapped_module"
    return component, "attributed"


def build_attribution_report(
    *,
    turns: int,
    statement_counts: Mapping[str, int],
    plain_preference: Mapping[str, int],
    explicit_importance: Mapping[str, int],
    registry: SqlAttributionRegistry = DEFAULT_SQL_ATTRIBUTION_REGISTRY,
) -> dict[str, object]:
    """Build a stable JSON report without changing the measurement semantics."""

    if turns < 1:
        raise ValueError("turns must be positive")

    total = sum(statement_counts.values())
    component_totals: collections.Counter[str] = collections.Counter()
    coverage_totals: collections.Counter[str] = collections.Counter()
    for owner, count in statement_counts.items():
        component, status = _classify_owner(owner, registry=registry)
        component_totals[component] += count
        coverage_totals[status] += count

    def caller_rows(counts: Mapping[str, int]) -> list[dict[str, object]]:
        return [
            {
                "owner": owner,
                "statements_total": int(count),
                "statements_per_turn": round(count / turns, 6),
            }
            for owner, count in sorted(
                counts.items(),
                key=lambda item: (-item[1], item[0]),
            )
        ]

    def scenario_report(counts: Mapping[str, int]) -> dict[str, object]:
        scenario_total = sum(counts.values())
        return {
            "statements_total": scenario_total,
            "callers": caller_rows(counts),
        }

    all_callers = set(plain_preference) | set(explicit_importance)
    delta_counts = {
        owner: explicit_importance.get(owner, 0) - plain_preference.get(owner, 0)
        for owner in all_callers
    }
    return {
        "schema_version": 1,
        "measurement": {
            "id": "sql-attribution",
            "performance_component": "cognition",
            "provider": "disabled",
            "turns": turns,
            "attribution_scope": "innermost_sora_async_caller",
        },
        "baseline": {
            "statements_total": total,
            "statements_per_turn": round(total / turns, 6),
            "components": {
                component: {
                    "statements_total": int(count),
                    "statements_per_turn": round(count / turns, 6),
                }
                for component, count in sorted(component_totals.items())
            },
            "callers": caller_rows(statement_counts),
            "coverage": {
                "attributed_statements": coverage_totals["attributed"],
                "unmapped_module_statements": coverage_totals["unmapped_module"],
                "unknown_owner_statements": coverage_totals["unknown_owner"],
                "coverage_rate": round(
                    coverage_totals["attributed"] / total,
                    6,
                )
                if total
                else 1.0,
            },
        },
        "matched_one_fact": {
            "turns": 1,
            "plain_preference": scenario_report(plain_preference),
            "explicit_importance": scenario_report(explicit_importance),
            "delta": {
                "statements_total": sum(delta_counts.values()),
                "callers": [
                    {
                        "owner": owner,
                        "statements_total_delta": delta,
                    }
                    for owner, delta in sorted(
                        delta_counts.items(),
                        key=lambda item: (-item[1], item[0]),
                    )
                ],
            },
        },
        "attribution_registry": [
            {
                "id": component.id,
                "module_prefixes": list(component.module_prefixes),
            }
            for component in registry.components
        ],
    }


@dataclass(frozen=True, slots=True)
class TurnScenario:
    """One turn shape whose SQL cost is reported apart from the maximal turn.

    The headline number this script prints comes from a prompt that deliberately
    fires every subsystem at once, so quoting it alone lets a reader believe an
    ordinary turn costs that much. Each scenario here isolates one trigger so the
    spread is visible, and ``fires`` records what the prompt is expected to hit --
    if a scenario stops firing its subsystem, that is the thing to notice.
    """

    id: str
    prompt: str
    fires: str


# Adding a turn shape is a new row here; nothing else needs to change.
TURN_SCENARIOS: tuple[TurnScenario, ...] = (
    TurnScenario(
        id="plain_preference",
        prompt="我喜欢咖啡。",
        fires="one matched fact, no subsystem trigger",
    ),
    TurnScenario(
        id="explicit_importance",
        prompt="我喜欢茶，这对我的日常很重要。",
        fires="salience: _record_assertion_importance",
    ),
    TurnScenario(
        id="co_writing",
        prompt="我们一起写故事。",
        fires="shared project: runs:apply + episode appraisals",
    ),
    TurnScenario(
        id="reminder",
        prompt="提醒我明天复习。",
        fires="prospective: intentions.propose",
    ),
)

SCENARIO_TURNS = 2


def build_scenario_report(
    *,
    scenario: TurnScenario,
    per_turn: Sequence[Mapping[str, int]],
) -> dict[str, object]:
    """Split per-turn caller counts into cold-start and steady-state cost.

    Turn 1 pays for rows that later turns find already present (the shared
    project, the conversation's first evidence), so averaging the two together
    hides both numbers. With fewer than two turns there is no steady state to
    report and it is left as ``None`` rather than back-filled from turn 1.
    """

    if not per_turn:
        raise ValueError("per_turn must contain at least one turn")

    first = collections.Counter(per_turn[0])
    steady_turns = [collections.Counter(counts) for counts in per_turn[1:]]

    def totals(counts: Mapping[str, int]) -> dict[str, object]:
        components: collections.Counter[str] = collections.Counter()
        for owner, count in counts.items():
            components[_component_for(owner)] += count
        return {
            "statements_total": sum(counts.values()),
            "components": dict(sorted(components.items())),
            "callers": [
                # Not int(): the steady-state figures are averages, and casting
                # them would silently floor a half statement per turn.
                {"owner": owner, "statements": count}
                for owner, count in sorted(
                    counts.items(), key=lambda item: (-item[1], item[0])
                )
            ],
        }

    steady: dict[str, object] | None = None
    if steady_turns:
        merged: collections.Counter[str] = collections.Counter()
        for counts in steady_turns:
            merged.update(counts)
        averaged = {owner: count / len(steady_turns) for owner, count in merged.items()}
        steady = totals(averaged)
        steady["turns"] = len(steady_turns)

    first_report = totals(first)
    return {
        "scenario_id": scenario.id,
        "prompt": scenario.prompt,
        "fires": scenario.fires,
        "first_turn": first_report,
        "steady_state": steady,
        "cold_start_delta": (
            round(first_report["statements_total"] - steady["statements_total"], 6)
            if steady is not None
            else None
        ),
    }


async def build_controller(tmp: Path):
    """Wire the full offline C1-C5 stack against a fresh database."""
    from sora.application.activity import ActivityStore
    from sora.application.conversation import ConversationStore
    from sora.capability.tools import ToolRuntime
    from sora.cognition.care_identity import CareStore, IdentityEvolutionStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.cognition.episode import EpisodeStore
    from sora.cognition.indexing import EmbeddingIndexStore
    from sora.cognition.prospective import ProspectiveStore
    from sora.cognition.reflection import ReflectionStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.cognition.store import CognitionStore
    from sora.cognition.world import AttentionStore, EntityRegistry, Metacognition
    from sora.cognition.world_learning import WorldLearningStore
    from sora.inner.culture import SharedCultureStore
    from sora.inner.inner_life import InnerLifeStore
    from sora.ports.model import OfflineModel
    from sora.runtime.runs import RunController
    from sora.store import apply_migrations, create_engine

    engine = await create_engine(tmp / "attribution.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    cognition = CognitionStore(engine)
    indexing = EmbeddingIndexStore(engine, cognition=cognition)
    await indexing.ensure_space()
    activity = ActivityStore(engine)

    async def emit(_kind: str, _payload: dict) -> None:
        return None

    controller = RunController(
        conversations,
        OfflineModel(),
        emit=emit,
        cognition=cognition,
        entities=EntityRegistry(engine),
        attention=AttentionStore(engine),
        metacog=Metacognition(engine),
        activity=activity,
        indexing=indexing,
        emotion=AppraisalEmotionStore(engine),
        relationship=SelfRelationshipStore(engine),
        culture=SharedCultureStore(engine),
        world=WorldLearningStore(engine),
        inner=InnerLifeStore(engine),
        care=CareStore(engine),
        identity=IdentityEvolutionStore(engine),
        reflection=ReflectionStore(engine),
        tools=ToolRuntime(conversations, emit, data_dir=tmp / "data"),
        committer=CognitiveCommitter(engine),
        episodes=EpisodeStore(engine),
        embedding=None,
        intentions=ProspectiveStore(engine),
    )
    conversation_id = await conversations.create_conversation()
    return controller, conversation_id, engine


# The maximal turn: deliberately fires every subsystem at once, so the headline
# number is a ceiling, not the cost of a normal turn. Pinned verbatim by
# tests/test_stmt_attribution.py because that headline depends on this string.
MAXIMAL_TURN_PROMPT = (
    "我今天有点焦虑。我喜欢咖啡。我对机器人很感兴趣。"
    "我们一起写故事。提醒我明天复习。以后就这么说，你要记住这个梗。"
    "我心里想今天要休息。我对噪音比较敏感。"
)


async def send_turn(controller, conversation_id: str, content: str) -> None:
    started = await controller.send(conversation_id=conversation_id, text=content)
    task = controller._active.get(started["run_id"])
    if task is not None:
        await task.task


def _billed_since(before: Mapping[str, int]) -> collections.Counter[str]:
    return collections.Counter(
        {
            owner: count - before.get(owner, 0)
            for owner, count in BILLING.items()
            if count > before.get(owner, 0)
        }
    )


_ASSERTION_WRITE_OWNERS = (
    ":upsert_assertion",
    ":enqueue_from_assertions",
)


def _require_assertion_writes(statement_counts: Mapping[str, int]) -> None:
    """Refuse to publish a headline measured on a turn that wrote no assertions.

    The headline is quoted across the performance docs as "the cost of a turn" and
    is compared against the per-shape figures. The maximal prompt used to say
    "我今天有点焦虑，喜欢咖啡。", which ``encoding._CLAUSES`` splits at the comma into
    a subject-less fragment that no rule matches - so the turn extracted zero
    assertions, never entered the assertion write path, and still printed a number.
    A measurement script has to police its own premise, because a degenerate sample
    is indistinguishable from a cheap workload in the output.
    """

    if not any(
        owner.endswith(suffix) for owner in statement_counts for suffix in _ASSERTION_WRITE_OWNERS
    ):
        raise ValueError(
            "no assertion writes were billed: the maximal turn persisted no "
            "facts, so the statements-per-turn figure describes a different "
            "workload than the per-shape scenarios and is not comparable to them"
        )


async def scenario_turn(
    tmp: Path,
    turns: int,
) -> tuple[collections.Counter[str], collections.Counter[str]]:
    from sora.store import dispose_engine

    controller, conversation_id, engine = await build_controller(tmp)
    BILLING.clear()

    for index in range(turns):
        await send_turn(
            controller, conversation_id, f"{MAXIMAL_TURN_PROMPT}（第 {index + 1} 次）"
        )

    baseline = BILLING.copy()

    async def measure_turn(content: str) -> collections.Counter[str]:
        before = BILLING.copy()
        await send_turn(controller, conversation_id, content)
        return _billed_since(before)

    plain_preference = await measure_turn(TURN_SCENARIOS[0].prompt)
    explicit_importance = await measure_turn(TURN_SCENARIOS[1].prompt)
    BILLING.clear()
    BILLING.update(baseline)
    await dispose_engine(engine)
    return plain_preference, explicit_importance


async def measure_scenarios(turns: int) -> list[dict[str, object]]:
    """Measure every declared turn shape on its own cold database.

    Each scenario gets a fresh database so its turn 1 is a genuine cold start;
    sharing one database would let an earlier scenario's rows make a later
    scenario's first turn look cheap.
    """

    pin_scratch_root_or_force()
    from sora.store import dispose_engine

    reports: list[dict[str, object]] = []
    for scenario in TURN_SCENARIOS:
        with tempfile.TemporaryDirectory(
            prefix="sora-scenario-", ignore_cleanup_errors=True
        ) as raw:
            controller, conversation_id, engine = await build_controller(Path(raw))
            BILLING.clear()
            per_turn: list[collections.Counter[str]] = []
            for _ in range(turns):
                before = BILLING.copy()
                await send_turn(controller, conversation_id, scenario.prompt)
                per_turn.append(_billed_since(before))
            await dispose_engine(engine)
        reports.append(build_scenario_report(scenario=scenario, per_turn=per_turn))
    BILLING.clear()
    return reports


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--turns", type=int, default=10)
    parser.add_argument("--top", type=int, default=30, help="maximum caller rows to print")
    parser.add_argument(
        "--scenario-turns",
        type=int,
        default=SCENARIO_TURNS,
        help="turns per declared turn shape; 2 splits cold start from steady state",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        help="optional machine-readable attribution report destination",
    )
    args = parser.parse_args()
    if args.turns < 1:
        parser.error("--turns must be >= 1")
    if args.top < 1:
        parser.error("--top must be >= 1")
    if args.scenario_turns < 1:
        parser.error("--scenario-turns must be >= 1")

    install()
    # Measured before scenario_turn: that call leaves BILLING holding the maximal
    # turn's baseline, which the headline below is computed from.
    scenarios = await measure_scenarios(args.scenario_turns)
    with tempfile.TemporaryDirectory(prefix="sora-attr-", ignore_cleanup_errors=True) as raw:
        plain_preference, explicit_importance = await scenario_turn(Path(raw), args.turns)

    total = sum(BILLING.values())
    per_owner = {owner: count / args.turns for owner, count in BILLING.items()}
    component_counts: collections.Counter[str] = collections.Counter()
    for owner, count in per_owner.items():
        component_counts[_component_for(owner)] += count

    delta_by_caller = {
        owner: explicit_importance.get(owner, 0) - plain_preference.get(owner, 0)
        for owner in set(plain_preference) | set(explicit_importance)
    }
    plain_total = sum(plain_preference.values())
    importance_total = sum(explicit_importance.values())
    report = build_attribution_report(
        turns=args.turns,
        statement_counts=BILLING,
        plain_preference=plain_preference,
        explicit_importance=explicit_importance,
    )

    report["scenarios"] = scenarios

    _require_assertion_writes(BILLING)

    print(f"statements per offline turn: {total / args.turns:.1f}  (over {args.turns} turns)")
    print(
        "  ^ maximal turn: that prompt fires every subsystem at once, so read it as a"
        " ceiling, not as a typical turn"
    )
    print("\nstatements per turn by turn shape (each measured on its own cold database)")
    print(f"{'scenario':<20}{'turn 1':>8}{'steady':>8}{'delta':>8}  fires")
    for row in scenarios:
        steady = row["steady_state"]
        steady_total = None if steady is None else steady["statements_total"]
        delta = row["cold_start_delta"]
        first_total = row["first_turn"]["statements_total"]
        print(
            f"{row['scenario_id']:<20}{first_total:>8.1f}"
            f"{(f'{steady_total:.1f}' if steady_total is not None else '-'):>8}"
            f"{(f'{delta:+.1f}' if delta is not None else '-'):>8}  {row['fires']}"
        )
    print("\nstatements per component per turn")
    print(f"{'component':<12}{'statements/turn':>17}")
    for component, count in sorted(component_counts.items()):
        print(f"{component:<12}{count:>17.1f}")

    print("\nstatements per caller per turn")
    print(f"{'statements/turn':>15}  caller")
    for owner, count in BILLING.most_common(args.top):
        print(f"{count / args.turns:>15.1f}  {owner}")
    print("\nmatched one-fact offline turn SQL statements")
    print(f"plain preference: {plain_total}")
    print(f"explicit importance: {importance_total}")
    print(f"explicit importance delta: {importance_total - plain_total}")
    print("\nexplicit-importance caller delta")
    delta_rows = report["matched_one_fact"]["delta"]["callers"]
    for row in delta_rows[: args.top]:
        owner = row["owner"]
        delta = delta_by_caller[owner]
        if delta:
            print(f"{delta:>+15}  {owner}")
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"\nJSON {args.json_out.resolve()}")
    print("\nSTMT_ATTRIBUTION_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
