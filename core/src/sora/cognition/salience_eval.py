"""Pure summaries for explicit-salience contract evaluations."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

SALIENCE_STEP_OPERATIONS = frozenset({"evidence", "upsert", "forget"})
SALIENCE_CHECK_TYPES = frozenset(
    {
        "salience_history",
        "assertion_statuses",
        "source_count",
        "salience_status",
        "source_occurred_at",
        "operation",
    }
)
SALIENCE_SCALE_ROUTES = frozenset({"user_predicate"})
_SALIENCE_BASES = frozenset(
    {"explicit_importance", "explicit_boundary", "explicit_deemphasis"}
)


def _confidence(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        normalized = float(value)
    except (OverflowError, ValueError):
        return None
    return (
        normalized
        if math.isfinite(normalized) and 0.0 <= normalized <= 1.0
        else None
    )


@dataclass(frozen=True, slots=True)
class SalienceContractCase:
    """One deterministic salience behavior check.

    ``expected`` and ``actual`` are intentionally compact labels rather than
    source text, so a failed report cannot echo private fixture content.
    """

    case_id: str
    passed: bool
    expected: str
    actual: str
    category: str = "general"
    detail: str | None = None

    def __post_init__(self) -> None:
        if not self.case_id:
            raise ValueError("salience contract case id cannot be empty")
        if not self.expected:
            raise ValueError("salience contract expected label cannot be empty")
        if not self.actual:
            raise ValueError("salience contract actual label cannot be empty")
        if not self.category:
            raise ValueError("salience contract category cannot be empty")


@dataclass(frozen=True, slots=True)
class SalienceExtractionSpec:
    """Versioned, data-backed extractor probe."""

    case_id: str
    text: str
    expected: str
    category: str
    expected_assertions: tuple[SalienceAssertionExpectation, ...] | None = None


@dataclass(frozen=True, slots=True)
class SalienceAssertionExpectation:
    """Expected fact identity and its evidence-bound importance label."""

    subject: str
    predicate: str
    object: str
    importance: str


@dataclass(frozen=True, slots=True)
class SalienceScenarioSpec:
    """Versioned sequence of evidence/assertion operations and compact checks."""

    scenario_id: str
    category: str
    steps: tuple[dict[str, object], ...]
    checks: tuple[dict[str, object], ...]


@dataclass(frozen=True, slots=True)
class SalienceSignalSpec:
    """Typed importance payload used by generated scale fixtures."""

    level: int
    basis: str


@dataclass(frozen=True, slots=True)
class SalienceScaleProfile:
    """One generated profile in a bounded, data-backed salience corpus."""

    profile_id: str
    count: int
    object_prefix: str
    confidence: float
    importance: SalienceSignalSpec | None


@dataclass(frozen=True, slots=True)
class SalienceScaleExpectation:
    """Expected route-pool and salience-row facts for one scale corpus."""

    neutral_candidate: bool
    salience_candidate: bool
    neutral_selected: bool
    salience_selected: bool
    salience_route_rank: int
    assertion_count: int
    target_level: int
    salience_rows_by_profile: tuple[tuple[str, int], ...]


@dataclass(frozen=True, slots=True)
class SalienceScaleCaseSpec:
    """Declarative large-corpus comparison for registered prefetch policies."""

    case_id: str
    category: str
    query: str
    route: str
    candidate_limit: int
    select_limit: int
    target_object: str
    target_confidence: float
    target_importance: SalienceSignalSpec
    profiles: tuple[SalienceScaleProfile, ...]
    expectation: SalienceScaleExpectation


@dataclass(frozen=True, slots=True)
class SalienceContractSpec:
    """Validated salience fixture definition owned by the C1 dataset."""

    version: int
    extraction_cases: tuple[SalienceExtractionSpec, ...]
    scenarios: tuple[SalienceScenarioSpec, ...]
    scale_cases: tuple[SalienceScaleCaseSpec, ...] = ()


def _mapping(value: object, *, label: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{label} must be an object")
    return value


def _required_text(mapping: Mapping[str, object], key: str, *, label: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label}.{key} must be a non-empty string")
    return value


def _positive_int(value: object, *, label: str) -> int:
    if type(value) is not int or value < 1:
        raise ValueError(f"{label} must be a positive integer")
    return value


def _nonnegative_int(value: object, *, label: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{label} must be a non-negative integer")
    return value


def _required_bool(mapping: Mapping[str, object], key: str, *, label: str) -> bool:
    value = mapping.get(key)
    if type(value) is not bool:
        raise ValueError(f"{label}.{key} must be a boolean")
    return value


def _finite_confidence(value: object, *, label: str) -> float:
    confidence = _confidence(value)
    if confidence is None:
        raise ValueError(f"{label} must be a finite number from 0 to 1")
    return confidence


def _salience_signal(
    value: object,
    *,
    label: str,
    allow_none: bool,
) -> SalienceSignalSpec | None:
    if value is None:
        if allow_none:
            return None
        raise ValueError(f"{label} is required")
    signal = _mapping(value, label=label)
    level = signal.get("level")
    if type(level) is not int or level not in (0, 1, 2):
        raise ValueError(f"{label}.level must be 0, 1, or 2")
    basis = _required_text(signal, "basis", label=label)
    if basis not in _SALIENCE_BASES:
        raise ValueError(f"unsupported salience importance basis: {basis}")
    return SalienceSignalSpec(level=level, basis=basis)


def _validate_scenario_program(
    *,
    scenario_id: str,
    scenario_version: int,
    steps: tuple[dict[str, object], ...],
    checks: tuple[dict[str, object], ...],
) -> None:
    """Validate the static salience fixture program before a DB is created."""

    evidence_aliases: set[str] = set()
    assertion_aliases: set[str] = set()
    outcome_aliases: set[str] = set()
    for index, step in enumerate(steps):
        label = f"scenarios[{scenario_id}].steps[{index}]"
        operation = _required_text(step, "op", label=label)
        if operation not in SALIENCE_STEP_OPERATIONS:
            raise ValueError(f"unsupported salience step operation: {operation}")
        alias = _required_text(step, "alias", label=label)
        if operation == "evidence":
            if alias in evidence_aliases:
                raise ValueError(f"duplicate salience evidence alias: {alias}")
            evidence_aliases.add(alias)
            _required_text(step, "content", label=label)
            _required_text(step, "source", label=label)
            for optional in ("kind", "occurred_at"):
                if optional in step:
                    _required_text(step, optional, label=label)
        elif operation == "upsert":
            if alias in assertion_aliases or alias in outcome_aliases:
                raise ValueError(f"duplicate salience result alias: {alias}")
            assertion_aliases.add(alias)
            outcome_aliases.add(alias)
            for required in ("subject", "predicate", "object"):
                _required_text(step, required, label=label)
            evidence_ref = step.get("evidence_ref")
            if evidence_ref is not None and (
                not isinstance(evidence_ref, str) or evidence_ref not in evidence_aliases
            ):
                raise ValueError(f"salience upsert references unknown evidence: {evidence_ref}")
            confidence = _confidence(step.get("confidence", 1.0))
            if confidence is None:
                raise ValueError(f"{label}.confidence must be a finite number from 0 to 1")
            importance = step.get("importance")
            if importance is not None:
                importance_row = _mapping(importance, label=f"{label}.importance")
                level = importance_row.get("level")
                if type(level) is not int or level not in (0, 1, 2):
                    raise ValueError(f"{label}.importance.level must be 0, 1, or 2")
                basis = _required_text(
                    importance_row,
                    "basis",
                    label=f"{label}.importance",
                )
                if basis not in _SALIENCE_BASES:
                    raise ValueError(f"unsupported salience importance basis: {basis}")
        else:
            if alias in outcome_aliases:
                raise ValueError(f"duplicate salience result alias: {alias}")
            assertion_ref = _required_text(step, "assertion_ref", label=label)
            if assertion_ref not in assertion_aliases:
                raise ValueError(
                    f"salience forget references unknown assertion: {assertion_ref}"
                )
            outcome_aliases.add(alias)

    check_ids: set[str] = set()
    for index, check in enumerate(checks):
        label = f"scenarios[{scenario_id}].checks[{index}]"
        check_id = _required_text(check, "id", label=label)
        if check_id in check_ids:
            raise ValueError(f"duplicate salience contract case id: {check_id}")
        check_ids.add(check_id)
        check_type = _required_text(check, "type", label=label)
        if check_type not in SALIENCE_CHECK_TYPES:
            raise ValueError(f"unsupported salience check type: {check_type}")
        if scenario_version == 1 and check_type == "source_occurred_at":
            raise ValueError(
                f"{label}.type source_occurred_at requires salience contract version 2"
            )
        _required_text(check, "expected", label=label)
        if check_type in {
            "salience_history",
            "source_count",
            "salience_status",
            "source_occurred_at",
        }:
            assertion_ref = _required_text(check, "assertion_ref", label=label)
            if assertion_ref not in assertion_aliases:
                raise ValueError(
                    f"{label}.assertion_ref references unknown assertion: {assertion_ref}"
                )
        elif check_type == "assertion_statuses":
            assertion_refs = check.get("assertions")
            if (
                not isinstance(assertion_refs, list)
                or not assertion_refs
                or any(
                    not isinstance(ref, str)
                    or not ref.strip()
                    or ref not in assertion_aliases
                    for ref in assertion_refs
                )
            ):
                raise ValueError(
                    f"{label}.assertions must reference existing assertion aliases"
                )
        else:
            result_ref = _required_text(check, "result_ref", label=label)
            if result_ref not in outcome_aliases:
                raise ValueError(
                    f"{label}.result_ref references unknown operation: {result_ref}"
                )


def _parse_scale_cases(
    value: object,
    *,
    reserved_ids: set[str],
) -> tuple[SalienceScaleCaseSpec, ...]:
    if value is None:
        return ()
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise ValueError("salience_contract.scale_cases must be an array")

    cases: list[SalienceScaleCaseSpec] = []
    for index, item in enumerate(value):
        label = f"salience_contract.scale_cases[{index}]"
        entry = _mapping(item, label=label)
        case_id = _required_text(entry, "id", label=label)
        if case_id in reserved_ids:
            raise ValueError(f"duplicate salience contract case id: {case_id}")
        reserved_ids.add(case_id)
        category = _required_text(entry, "category", label=label)
        route = _required_text(entry, "route", label=label)
        if route not in SALIENCE_SCALE_ROUTES:
            raise ValueError(f"unsupported salience scale route: {route}")
        query = _required_text(entry, "query", label=label)
        candidate_limit = _positive_int(
            entry.get("candidate_limit"),
            label=f"{label}.candidate_limit",
        )
        select_limit = _positive_int(
            entry.get("select_limit"),
            label=f"{label}.select_limit",
        )

        target = _mapping(entry.get("target"), label=f"{label}.target")
        target_object = _required_text(target, "object", label=f"{label}.target")
        target_confidence = _finite_confidence(
            target.get("confidence"),
            label=f"{label}.target.confidence",
        )
        target_importance = _salience_signal(
            target.get("importance"),
            label=f"{label}.target.importance",
            allow_none=False,
        )
        assert target_importance is not None

        profiles_raw = entry.get("control_profiles")
        if (
            not isinstance(profiles_raw, Sequence)
            or isinstance(profiles_raw, (str, bytes))
            or not profiles_raw
        ):
            raise ValueError(f"{label}.control_profiles must be a non-empty array")
        profiles: list[SalienceScaleProfile] = []
        profile_ids: set[str] = set()
        object_prefixes: set[str] = set()
        control_count = 0
        for profile_index, raw_profile in enumerate(profiles_raw):
            profile_label = f"{label}.control_profiles[{profile_index}]"
            profile = _mapping(raw_profile, label=profile_label)
            profile_id = _required_text(profile, "id", label=profile_label)
            if profile_id in profile_ids:
                raise ValueError(f"duplicate salience scale profile id: {profile_id}")
            profile_ids.add(profile_id)
            object_prefix = _required_text(
                profile,
                "object_prefix",
                label=profile_label,
            )
            if object_prefix in object_prefixes:
                raise ValueError(
                    f"duplicate salience scale object prefix: {object_prefix}"
                )
            object_prefixes.add(object_prefix)
            count = _positive_int(
                profile.get("count"),
                label=f"{profile_label}.count",
            )
            control_count += count
            profiles.append(
                SalienceScaleProfile(
                    profile_id=profile_id,
                    count=count,
                    object_prefix=object_prefix,
                    confidence=_finite_confidence(
                        profile.get("confidence"),
                        label=f"{profile_label}.confidence",
                    ),
                    importance=_salience_signal(
                        profile.get("importance"),
                        label=f"{profile_label}.importance",
                        allow_none=True,
                    ),
                )
            )
        if control_count <= candidate_limit:
            raise ValueError(
                f"{label}.control_profiles must contain more rows than candidate_limit"
            )

        expectation = _mapping(entry.get("expected"), label=f"{label}.expected")
        expected_rows = _mapping(
            expectation.get("salience_rows_by_profile"),
            label=f"{label}.expected.salience_rows_by_profile",
        )
        if set(expected_rows) != profile_ids:
            raise ValueError(
                f"{label}.expected.salience_rows_by_profile must cover each profile exactly"
            )
        salience_rows_by_profile = tuple(
            (
                profile_id,
                _nonnegative_int(
                    expected_rows[profile_id],
                    label=(
                        f"{label}.expected.salience_rows_by_profile.{profile_id}"
                    ),
                ),
            )
            for profile_id in sorted(profile_ids)
        )
        profile_by_id = {profile.profile_id: profile for profile in profiles}
        for profile_id, expected_count in salience_rows_by_profile:
            expected_profile_count = (
                profile_by_id[profile_id].count
                if profile_by_id[profile_id].importance is not None
                else 0
            )
            if expected_count != expected_profile_count:
                raise ValueError(
                    f"{label}.expected.salience_rows_by_profile.{profile_id} "
                    f"must equal generated active salience rows {expected_profile_count}"
                )
        expectation_value = SalienceScaleExpectation(
            neutral_candidate=_required_bool(
                expectation,
                "neutral_candidate",
                label=f"{label}.expected",
            ),
            salience_candidate=_required_bool(
                expectation,
                "salience_candidate",
                label=f"{label}.expected",
            ),
            neutral_selected=_required_bool(
                expectation,
                "neutral_selected",
                label=f"{label}.expected",
            ),
            salience_selected=_required_bool(
                expectation,
                "salience_selected",
                label=f"{label}.expected",
            ),
            salience_route_rank=_positive_int(
                expectation.get("salience_route_rank"),
                label=f"{label}.expected.salience_route_rank",
            ),
            assertion_count=_positive_int(
                expectation.get("assertion_count"),
                label=f"{label}.expected.assertion_count",
            ),
            target_level=_nonnegative_int(
                expectation.get("target_level"),
                label=f"{label}.expected.target_level",
            ),
            salience_rows_by_profile=salience_rows_by_profile,
        )
        expected_assertion_count = control_count + 1
        if expectation_value.assertion_count != expected_assertion_count:
            raise ValueError(
                f"{label}.expected.assertion_count must equal generated row count "
                f"{expected_assertion_count}"
            )
        if expectation_value.target_level != target_importance.level:
            raise ValueError(
                f"{label}.expected.target_level must match target importance level"
            )
        if expectation_value.salience_route_rank > candidate_limit:
            raise ValueError(
                f"{label}.expected.salience_route_rank cannot exceed candidate_limit"
            )
        cases.append(
            SalienceScaleCaseSpec(
                case_id=case_id,
                category=category,
                query=query,
                route=route,
                candidate_limit=candidate_limit,
                select_limit=select_limit,
                target_object=target_object,
                target_confidence=target_confidence,
                target_importance=target_importance,
                profiles=tuple(profiles),
                expectation=expectation_value,
            )
        )
    return tuple(cases)


def parse_salience_contract(value: object) -> SalienceContractSpec:
    """Validate and normalize the extensible salience fixture section.

    The parser allows optional payload fields to evolve, but validates operation
    names, compact check types, and their references before evaluation creates a DB.
    """

    raw = _mapping(value, label="salience_contract")
    version = raw.get("version")
    if type(version) is not int:
        raise ValueError("salience_contract.version must be an integer")
    if version not in (1, 2, 3):
        raise ValueError(f"unsupported salience contract version: {version}")

    extraction_raw = raw.get("extraction_cases")
    if (
        not isinstance(extraction_raw, Sequence)
        or isinstance(extraction_raw, (str, bytes))
        or not extraction_raw
    ):
        raise ValueError("salience_contract.extraction_cases must be a non-empty array")
    extraction_cases: list[SalienceExtractionSpec] = []
    ids: set[str] = set()
    for index, item in enumerate(extraction_raw):
        entry = _mapping(item, label=f"salience_contract.extraction_cases[{index}]")
        case_id = _required_text(entry, "id", label=f"extraction_cases[{index}]")
        if case_id in ids:
            raise ValueError(f"duplicate salience contract case id: {case_id}")
        ids.add(case_id)
        expected_assertions: tuple[SalienceAssertionExpectation, ...] | None = None
        if "expected_assertions" in entry:
            if version < 3:
                raise ValueError(
                    f"extraction_cases[{index}].expected_assertions requires "
                    "salience contract version 3"
                )
            expected_raw = entry["expected_assertions"]
            if (
                not isinstance(expected_raw, Sequence)
                or isinstance(expected_raw, (str, bytes))
            ):
                raise ValueError(
                    f"extraction_cases[{index}].expected_assertions must be an array"
                )
            expected_rows: list[SalienceAssertionExpectation] = []
            seen_assertions: set[tuple[str, str, str]] = set()
            for assertion_index, expected_item in enumerate(expected_raw):
                assertion_label = (
                    f"extraction_cases[{index}].expected_assertions[{assertion_index}]"
                )
                assertion_row = _mapping(expected_item, label=assertion_label)
                subject = _required_text(assertion_row, "subject", label=assertion_label)
                predicate = _required_text(assertion_row, "predicate", label=assertion_label)
                object_value = _required_text(assertion_row, "object", label=assertion_label)
                importance = _required_text(assertion_row, "importance", label=assertion_label)
                if importance not in {
                    "none",
                    "0:explicit_deemphasis",
                    "1:explicit_importance",
                    "2:explicit_boundary",
                }:
                    raise ValueError(
                        f"{assertion_label}.importance is not a registered compact label"
                    )
                identity = (subject, predicate, object_value)
                if identity in seen_assertions:
                    raise ValueError(
                        f"{assertion_label} duplicates an expected assertion"
                    )
                seen_assertions.add(identity)
                expected_rows.append(
                    SalienceAssertionExpectation(
                        subject=subject,
                        predicate=predicate,
                        object=object_value,
                        importance=importance,
                    )
                )
            expected_assertions = tuple(expected_rows)
        extraction_cases.append(
            SalienceExtractionSpec(
                case_id=case_id,
                text=_required_text(entry, "text", label=f"extraction_cases[{index}]"),
                expected=_required_text(entry, "expected", label=f"extraction_cases[{index}]"),
                category=_required_text(entry, "category", label=f"extraction_cases[{index}]"),
                expected_assertions=expected_assertions,
            )
        )

    scenarios_raw = raw.get("scenarios")
    if (
        not isinstance(scenarios_raw, Sequence)
        or isinstance(scenarios_raw, (str, bytes))
        or not scenarios_raw
    ):
        raise ValueError("salience_contract.scenarios must be a non-empty array")
    scenarios: list[SalienceScenarioSpec] = []
    for index, item in enumerate(scenarios_raw):
        entry = _mapping(item, label=f"salience_contract.scenarios[{index}]")
        scenario_id = _required_text(entry, "id", label=f"scenarios[{index}]")
        if scenario_id in ids:
            raise ValueError(f"duplicate salience contract id: {scenario_id}")
        ids.add(scenario_id)
        category = _required_text(entry, "category", label=f"scenarios[{index}]")
        steps_raw = entry.get("steps")
        checks_raw = entry.get("checks")
        if (
            not isinstance(steps_raw, Sequence)
            or isinstance(steps_raw, (str, bytes))
            or not steps_raw
        ):
            raise ValueError(f"scenarios[{index}].steps must be a non-empty array")
        if (
            not isinstance(checks_raw, Sequence)
            or isinstance(checks_raw, (str, bytes))
            or not checks_raw
        ):
            raise ValueError(f"scenarios[{index}].checks must be a non-empty array")
        steps = tuple(
            dict(_mapping(step, label=f"scenarios[{index}].steps[{step_index}]"))
            for step_index, step in enumerate(steps_raw)
        )
        checks: list[dict[str, object]] = []
        for check_index, check in enumerate(checks_raw):
            check_mapping = _mapping(
                check, label=f"scenarios[{index}].checks[{check_index}]"
            )
            check_id = _required_text(
                check_mapping,
                "id",
                label=f"scenarios[{index}].checks[{check_index}]",
            )
            if check_id in ids:
                raise ValueError(f"duplicate salience contract case id: {check_id}")
            ids.add(check_id)
            checks.append(dict(check_mapping))
        _validate_scenario_program(
            scenario_id=scenario_id,
            scenario_version=version,
            steps=steps,
            checks=tuple(checks),
        )
        scenarios.append(
            SalienceScenarioSpec(
                scenario_id=scenario_id,
                category=category,
                steps=steps,
                checks=tuple(checks),
            )
        )

    if version == 1 and "scale_cases" in raw:
        raise ValueError("salience_contract.scale_cases requires version 2")
    scale_cases = _parse_scale_cases(raw.get("scale_cases"), reserved_ids=ids)
    return SalienceContractSpec(
        version=version,
        extraction_cases=tuple(extraction_cases),
        scenarios=tuple(scenarios),
        scale_cases=scale_cases,
    )


def summarize_salience_contract(
    cases: Sequence[SalienceContractCase],
) -> dict[str, object]:
    """Return stable counts and compact failure details for salience checks."""

    passed = sum(case.passed for case in cases)
    failures = [
        {
            "case_id": case.case_id,
            "expected": case.expected,
            "actual": case.actual,
            "detail": case.detail,
        }
        for case in cases
        if not case.passed
    ]
    by_category: dict[str, dict[str, int | float]] = {}
    for case in cases:
        category = by_category.setdefault(
            case.category,
            {"cases": 0, "passed": 0, "failed": 0},
        )
        category["cases"] += 1
        category["passed"] += int(case.passed)
        category["failed"] += int(not case.passed)
    for category in by_category.values():
        category["accuracy"] = round(
            int(category["passed"]) / max(1, int(category["cases"])),
            4,
        )
    failed_case_ids = [case["case_id"] for case in failures]
    return {
        "cases": len(cases),
        "passed": passed,
        "failed": len(failures),
        "accuracy": round(passed / max(1, len(cases)), 4),
        "case_ids": [case.case_id for case in cases],
        "failed_case_ids": failed_case_ids,
        "by_category": by_category,
        "errors": failures,
    }
