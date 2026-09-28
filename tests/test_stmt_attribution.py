from __future__ import annotations

import importlib.util
import inspect
import sys
from collections import Counter
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "core" / "scripts" / "stmt_attribution.py"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("sora_stmt_attribution_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # The script declares a slots=True dataclass. Recreating a class with __slots__
    # resolves the owning module through sys.modules, so the module has to be
    # registered before exec_module rather than after.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_attribution_report_separates_components_coverage_and_scenario_delta() -> None:
    module = _load_script()
    report = module.build_attribution_report(
        turns=2,
        statement_counts={
            "sora.cognition.retrieval:search": 6,
            "sora.unknown:query": 2,
            "<unknown>": 1,
        },
        plain_preference=Counter({"sora.cognition.retrieval:search": 3}),
        explicit_importance=Counter(
            {
                "sora.cognition.retrieval:search": 4,
                "sora.cognition.store:write": 1,
            }
        ),
    )

    baseline = report["baseline"]
    assert report["measurement"]["performance_component"] == "cognition"
    assert baseline["statements_total"] == 9
    assert baseline["components"]["C1"]["statements_total"] == 6
    assert baseline["components"]["OTHER"]["statements_total"] == 3
    assert baseline["coverage"] == {
        "attributed_statements": 6,
        "unmapped_module_statements": 2,
        "unknown_owner_statements": 1,
        "coverage_rate": 0.666667,
    }
    assert baseline["callers"][0]["owner"] == "sora.cognition.retrieval:search"
    assert report["matched_one_fact"]["delta"]["statements_total"] == 2


def test_empty_attribution_report_is_valid_and_keeps_full_caller_inventory() -> None:
    module = _load_script()
    report = module.build_attribution_report(
        turns=1,
        statement_counts={},
        plain_preference={},
        explicit_importance={},
    )

    assert report["baseline"]["statements_total"] == 0
    assert report["baseline"]["coverage"]["coverage_rate"] == 1.0
    assert report["baseline"]["callers"] == []
    assert report["matched_one_fact"]["delta"]["callers"] == []


def _scenario(**overrides: object) -> object:
    module = _load_script()
    fields = {"id": "shape", "prompt": "一句话。", "fires": "nothing"}
    fields.update(overrides)
    return module.TurnScenario(**fields)


def test_scenario_report_splits_cold_start_from_steady_state() -> None:
    module = _load_script()
    report = module.build_scenario_report(
        scenario=_scenario(),
        per_turn=[
            {"sora.cognition.retrieval:search": 10, "sora.runtime.runs:apply": 6},
            {"sora.cognition.retrieval:search": 10},
            {"sora.cognition.retrieval:search": 10},
        ],
    )

    assert report["first_turn"]["statements_total"] == 16
    assert report["first_turn"]["components"] == {"C1": 10, "M1": 6}
    assert report["steady_state"]["statements_total"] == 10
    assert report["steady_state"]["turns"] == 2
    assert report["cold_start_delta"] == 6
    assert report["fires"] == "nothing"


def test_scenario_report_refuses_to_invent_a_steady_state_from_one_turn() -> None:
    module = _load_script()
    report = module.build_scenario_report(
        scenario=_scenario(),
        per_turn=[{"sora.cognition.retrieval:search": 10}],
    )

    # Back-filling steady state from turn 1 would report the cold start twice and
    # hide the very distinction this split exists to show.
    assert report["steady_state"] is None
    assert report["cold_start_delta"] is None


def test_scenario_report_rejects_an_empty_measurement() -> None:
    module = _load_script()
    with pytest.raises(ValueError, match="at least one turn"):
        module.build_scenario_report(scenario=_scenario(), per_turn=[])


def test_steady_state_averages_rather_than_floors_a_half_statement() -> None:
    module = _load_script()
    report = module.build_scenario_report(
        scenario=_scenario(),
        per_turn=[
            {"sora.cognition.retrieval:search": 1},
            {"sora.cognition.retrieval:search": 5},
            {"sora.cognition.retrieval:search": 6},
        ],
    )

    assert report["steady_state"]["statements_total"] == 5.5
    assert report["steady_state"]["callers"] == [
        {"owner": "sora.cognition.retrieval:search", "statements": 5.5}
    ]


def test_declared_scenarios_have_unique_ids_and_no_blank_fields() -> None:
    module = _load_script()
    ids = [scenario.id for scenario in module.TURN_SCENARIOS]

    assert len(set(ids)) == len(ids)
    assert all(
        scenario.prompt.strip() and scenario.fires.strip()
        for scenario in module.TURN_SCENARIOS
    )
    assert module.SCENARIO_TURNS >= 2


def test_the_measurer_reads_the_declared_table_and_no_prompt_literal() -> None:
    """A new turn shape must be a new table row, not an edit to the measurer.

    The positive control matters: without it, "no prompt literal appears" passes
    vacuously the moment a prompt is reworded, and the fence goes quiet instead of
    failing. A name-only fence is also not enough -- asserting the table is merely
    *mentioned* is satisfied by a dead reference.
    """

    module = _load_script()
    sources = {
        name: inspect.getsource(getattr(module, name))
        for name in ("measure_scenarios", "scenario_turn")
    }

    for name, source in sources.items():
        assert "TURN_SCENARIOS" in source, name
    for scenario in module.TURN_SCENARIOS:
        # Control: the prompt really is in the module, just not in these functions.
        assert scenario.prompt in inspect.getsource(module)
        for name, source in sources.items():
            assert scenario.prompt not in source, f"{scenario.id} hard-coded in {name}"
    # MAXIMAL_TURN_PROMPT is an implicit concatenation of three source lines, so
    # its runtime value is not a substring of the source; the reference is checked
    # by name instead, and its value is pinned by the test below.
    assert "MAXIMAL_TURN_PROMPT" in sources["scenario_turn"]
    assert "MAXIMAL_TURN_PROMPT" not in sources["measure_scenarios"]


def test_maximal_turn_prompt_is_pinned_because_the_headline_depends_on_it() -> None:
    """The quoted statements-per-turn figure is only comparable against this input.

    This is deliberately a change detector: every number in the performance docs
    is a ratio against this exact prompt, so rewording it silently invalidates all
    of them. Changing it should mean re-measuring and re-recording those figures.
    """

    module = _load_script()
    assert module.MAXIMAL_TURN_PROMPT == (
        "我今天有点焦虑，喜欢咖啡。我对机器人很感兴趣。"
        "我们一起写故事；提醒我明天复习。以后就这么说，记住这个梗；"
        "我心里想今天要休息；我对噪音比较敏感。"
    )
