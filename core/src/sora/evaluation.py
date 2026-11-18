"""Static evaluation catalog and runner for repeatable local quality checks.

Evaluations are explicitly registered here; this module never imports Python code
from user-writable directories. Provider-backed evaluations require both an explicit
CLI opt-in and complete configuration.
"""

from __future__ import annotations

import base64
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from sora import __version__
from sora.config import provider_env_file_settings
from sora.scratch import remove_leftover

CORE_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = CORE_ROOT.parent


@dataclass(frozen=True, slots=True)
class EvaluationSpec:
    id: str
    title: str
    version: str
    component: str
    script: str | None = None
    output_parser: str | None = None
    test_files: tuple[str, ...] = ()
    external_provider: bool = False
    required_env: tuple[str, ...] = ()
    required_any_env: tuple[tuple[str, ...], ...] = ()
    timeout_s: int = 300
    expected_cases: int | None = None
    # ``script`` keeps the original convention: a filename below core/scripts.
    # ``script_path`` is a repository-relative escape hatch for static scripts
    # owned by another top-level area. Keeping both makes new evaluators
    # explicit without changing existing catalog entries.
    script_path: str | None = None
    #: Extra command-line arguments for a script evaluation. A provider
    #: evaluator needs a flag to say "opt into the network" (the persona A/B
    #: takes --provider): without it the script ran its OFFLINE arm, printed
    #: the offline metrics, and the provider metrics parser refused the result
    #: -- so the arm that was supposed to answer "像不像人" had never actually
    #: run, and the failure looked like a metrics problem rather than a
    #: missing flag.
    script_args: tuple[str, ...] = ()
    metrics_parser: str | None = None
    required_metrics: tuple[str, ...] = ()
    dataset_id: str | None = None
    dataset_version: str | int | None = None
    dataset_case_count: int | None = None
    dataset_case_field: str | None = None
    diagnostic_metrics: tuple[str, ...] = ()
    diagnostic_only: bool = False

    def __post_init__(self) -> None:
        has_script = self.script is not None or self.script_path is not None
        if has_script == bool(self.test_files):
            raise ValueError("an evaluation must declare exactly one of script or test_files")
        if self.script is not None and self.script_path is not None:
            raise ValueError("an evaluation cannot declare both script and script_path")
        if has_script and not self.output_parser:
            raise ValueError("script evaluations must declare an output_parser")
        if self.test_files and self.output_parser is not None:
            raise ValueError("pytest evaluations use the built-in JUnit parser")
        if self.metrics_parser is not None and not has_script:
            raise ValueError("metrics_parser is only valid for script evaluations")
        if self.required_metrics and self.metrics_parser is None:
            raise ValueError("required_metrics requires a metrics_parser")
        if (self.dataset_id is None) != (self.dataset_version is None):
            raise ValueError("dataset_id and dataset_version must be declared together")
        if self.dataset_case_count is not None and self.dataset_id is None:
            raise ValueError("dataset_case_count requires dataset identity")
        if self.dataset_case_count is not None and self.dataset_case_count < 1:
            raise ValueError("dataset_case_count must be positive")
        if self.dataset_case_field is not None and (
            not self.dataset_case_field.strip()
            or self.dataset_id is None
            or self.dataset_case_count is None
        ):
            raise ValueError(
                "dataset_case_field requires dataset identity and dataset_case_count"
            )


@dataclass(frozen=True, slots=True)
class EvaluationRegistry:
    """Immutable, named quality-evaluation catalog."""

    specs: tuple[EvaluationSpec, ...]

    def __post_init__(self) -> None:
        normalized = tuple(self.specs)
        ids = [spec.id for spec in normalized]
        if len(ids) != len(set(ids)):
            raise ValueError("evaluation ids must be unique")
        if any(not spec.component.strip() for spec in normalized):
            raise ValueError("evaluation components must be non-empty")
        object.__setattr__(self, "specs", normalized)

    @classmethod
    def from_specs(cls, specs: Iterable[EvaluationSpec]) -> EvaluationRegistry:
        return cls(tuple(specs))

    def register(self, spec: EvaluationSpec) -> EvaluationRegistry:
        return type(self)(self.specs + (spec,))

    def select(
        self,
        ids: Sequence[str] | None = None,
        *,
        component: str | None = None,
    ) -> tuple[EvaluationSpec, ...]:
        requested = None if ids is None else tuple(ids)
        if requested is not None and len(requested) != len(set(requested)):
            raise ValueError("evaluation ids must be unique")
        by_id = {spec.id: spec for spec in self.specs}
        if requested is None:
            selected = self.specs
        else:
            unknown = [evaluation_id for evaluation_id in requested if evaluation_id not in by_id]
            if unknown:
                raise ValueError(f"unknown evaluation id: {unknown[0]}")
            selected = tuple(by_id[evaluation_id] for evaluation_id in requested)
        if component is None:
            return selected
        if not component.strip():
            raise ValueError("evaluation component must be non-empty")
        return tuple(spec for spec in selected if spec.component == component)

    @property
    def components(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(spec.component for spec in self.specs))


EVALUATIONS: tuple[EvaluationSpec, ...] = (
    EvaluationSpec(
        id="c0-chinese-offline",
        title="C0 deterministic Chinese memory evaluation",
        script="eval_c0_chinese.py",
        output_parser="c0-lines",
        version="2",
        component="C0",
        expected_cases=8,
    ),
    EvaluationSpec(
        id="c1-memory-retrieval-contract",
        title="C1 offline memory retrieval contracts",
        # A guard file that no spec references is invisible to `eval_all.py`, so
        # a `--component C1` run can be green while the only test for a bug class
        # never executes. These three are the sole guards for, respectively,
        # assertion extraction, interpretation-prototype keying, and the
        # importance cue table.
        test_files=(
            "../tests/test_memory_retrieval.py",
            "../tests/test_candidate_scope.py",
            "../tests/test_memory_encoding.py",
            "../tests/test_query_interpretation.py",
            "../tests/test_salience_cues.py",
        ),
        version="2",
        component="C1",
    ),
    EvaluationSpec(
        id="c1-memory-retrieval-quality",
        title="C1 offline labeled Chinese memory retrieval quality",
        script_path="scripts/eval_memory_quality.py",
        output_parser="memory-quality-lines",
        metrics_parser="quality-metrics-json",
        required_metrics=(
            "dataset_id",
            "dataset_version",
            "cases",
            "strict_accuracy",
            "hit_at_1",
            "recall_at_5",
            "mrr",
            "abstain_accuracy",
            "importance_k",
            "importance_recall_at_k",
            "importance_pairwise_precedence",
            "salience_contract_version",
            "salience_contract",
            "salience_scale",
            "retrieval_stages",
        ),
        version="22",
        component="C1",
        expected_cases=15,
        dataset_id="sora-memory-retrieval-cn-v1",
        dataset_version=11,
        dataset_case_count=15,
        dataset_case_field="cases",
        diagnostic_metrics=(
            "importance_k",
            "importance_recall_at_k",
            "importance_pairwise_precedence",
            "retrieval_stages",
            "context_budget",
            "runtime_context_budget",
        ),
    ),
    EvaluationSpec(
        id="c1-open-memory-retrieval-quality",
        title="C1 held-out open-memory retrieval quality",
        script_path="core/scripts/eval_open_memory_quality.py",
        output_parser="open-retrieval-lines",
        metrics_parser="open-retrieval-metrics-json",
        required_metrics=(
            "metric_mode",
            "dataset_id",
            "dataset_version",
            "dataset_case_count",
            "evaluator_version",
            "cases",
            "passed",
            "failed",
            "accuracy",
            "by_cohort",
            "final_recall_at_5",
            "false_answer_rate",
            "temporal_consistency",
            "importance_pairwise",
            "trace_completeness",
            "acceptance",
            "accepted",
        ),
        version="1",
        component="C1",
        # Promoted from diagnostic_only once the zero-Provider lexical path met every
        # pre-registered threshold. The offline path is what a fresh user actually
        # gets, so a silent regression back to it must turn the report red.
        expected_cases=36,
        dataset_id="sora-memory-retrieval-open-cn-v1",
        dataset_version=1,
        dataset_case_count=36,
        dataset_case_field="dataset_case_count",
        diagnostic_metrics=(
            "open.final_recall_at_5",
            "open.false_answer_rate",
            "open.temporal_consistency",
            "open.importance_business_accuracy",
            "open.importance_eligible_pair_coverage",
            "open.trace_completeness",
        ),
    ),
    EvaluationSpec(
        id="c1-runtime-memory-lifecycle",
        title="C1 real runtime memory lifecycle",
        script_path="core/scripts/eval_runtime_memory_lifecycle.py",
        output_parser="runtime-lifecycle-lines",
        metrics_parser="runtime-lifecycle-metrics-json",
        required_metrics=(
            "dataset_id",
            "dataset_version",
            "dataset_case_count",
        "metric_mode",
            "cases",
            "passed",
            "failed",
            "accuracy",
            "by_scenario",
            "checks",
            "case_diagnostics",
        ),
        version="1",
        component="C1",
        expected_cases=5,
        dataset_id="sora-runtime-memory-lifecycle-v1",
        dataset_version=3,
        dataset_case_count=5,
        dataset_case_field="cases",
        diagnostic_metrics=("runtime_memory_lifecycle",),
    ),
    EvaluationSpec(
        id="c1-vector-rerank-contract",
        title="C1 offline bounded vector rerank and salience precedence",
        script_path="core/scripts/eval_vector_rerank.py",
        output_parser="vector-rerank-lines",
        metrics_parser="vector-rerank-metrics-json",
        required_metrics=(
            "dataset_id",
            "dataset_version",
            "dataset_case_count",
            "cases",
            "candidate_scope",
            "vector_rerank",
            "salience_precedence",
        ),
        version="1",
        component="C1",
        expected_cases=5,
        dataset_id="sora-vector-rerank-scope-cn-v1",
        dataset_version=1,
        dataset_case_count=5,
        dataset_case_field="dataset_case_count",
        diagnostic_metrics=("candidate_scope", "vector_rerank", "salience_precedence"),
    ),
    EvaluationSpec(
        id="c1-open-memory-retrieval-provider",
        title="C1 held-out open-memory semantic retrieval provider profile",
        script_path="core/scripts/eval_open_embedding_retrieval.py",
        output_parser="open-retrieval-lines",
        metrics_parser="open-embedding-metrics-json",
        required_metrics=(
            "metric_mode",
            "dataset_id",
            "dataset_version",
            "dataset_case_count",
            "evaluator_version",
            "cases",
            "passed",
            "failed",
            "accuracy",
            "by_cohort",
            "final_recall_at_5",
            "false_answer_rate",
            "temporal_consistency",
            "importance_pairwise",
            "trace_completeness",
            "acceptance",
            "accepted",
            "provider_profile",
            "embedding_model",
            "embedding_dim",
            "embedding_inputs",
            "embedding_batches",
            "request_upper_bound",
            "requests_total",
            "embedding_requests",
            "failed_requests",
        ),
        version="1",
        component="C1",
        external_provider=True,
        required_env=(
            "SORA_EMBEDDING_API_KEY",
            "SORA_EMBEDDING_BASE_URL",
            "SORA_EMBEDDING_MODEL",
        ),
        expected_cases=36,
        dataset_id="sora-memory-retrieval-open-cn-v1",
        dataset_version=1,
        dataset_case_count=36,
        dataset_case_field="dataset_case_count",
        diagnostic_metrics=("open_memory_retrieval", "provider_telemetry"),
    ),
    EvaluationSpec(
        id="c1-memory-subjective-provider",
        title="C1 real-dialogue memory use with a configured chat provider",
        script_path="core/scripts/eval_memory_subjective.py",
        output_parser="memory-subjective-lines",
        metrics_parser="memory-subjective-metrics-json",
        required_metrics=(
            "cases",
            "passed",
            "failed",
            "results",
        ),
        version="1",
        component="C1",
        external_provider=True,
        required_env=(
            "SORA_OPENAI_API_KEY",
            "SORA_OPENAI_BASE_URL",
            "SORA_OPENAI_MODEL",
        ),
        expected_cases=3,
        diagnostic_metrics=("memory_subjective",),
    ),
    EvaluationSpec(
        id="c2-offline-contracts",
        title="C2 cognitive commit, emotion, and relationship contracts",
        test_files=(
            "../tests/test_cognitive_commit.py",
            "../tests/test_emotion.py",
            "../tests/test_relationship.py",
        ),
        version="1",
        component="C2",
    ),
    EvaluationSpec(
        id="c3-offline-contracts",
        title="C3 episodes, goals, intentions, and temporal contracts",
        test_files=(
            "../tests/test_episode_shared_history.py",
            "../tests/test_goals_decision.py",
            "../tests/test_prospective_intent.py",
            "../tests/test_temporal.py",
        ),
        version="1",
        component="C3",
    ),
    EvaluationSpec(
        id="c3-shared-project-lifecycle",
        title="C3 real typed shared-project lifecycle",
        script_path="core/scripts/eval_shared_project_lifecycle.py",
        output_parser="shared-project-lines",
        metrics_parser="shared-project-metrics-json",
        required_metrics=(
            "metric_mode",
            "dataset_id",
            "dataset_version",
            "dataset_case_count",
            "cases",
            "passed",
            "failed",
            "accuracy",
            "by_scenario",
            "checks",
            "case_diagnostics",
        ),
        version="5",
        component="C3",
        expected_cases=13,
        dataset_id="sora-shared-project-lifecycle-v1",
        dataset_version=5,
        dataset_case_count=13,
        dataset_case_field="dataset_case_count",
        diagnostic_metrics=("shared_project_lifecycle",),
    ),
    EvaluationSpec(
        id="c4-offline-contracts",
        title="C4 inner-life, culture, and world-learning contracts",
        test_files=(
            "../tests/test_inner_life.py",
            "../tests/test_culture.py",
            "../tests/test_world_learning.py",
        ),
        version="1",
        component="C4",
    ),
    EvaluationSpec(
        id="c5-offline-contracts",
        title="C5 care, reflection, identity, and retention contracts",
        test_files=(
            "../tests/test_care_identity.py",
            "../tests/test_reflection.py",
            "../tests/test_retention_maintenance.py",
        ),
        version="1",
        component="C5",
    ),
    EvaluationSpec(
        id="c0-extractor-generality",
        title="C0 extractor generality over personal-life Chinese",
        script="eval_extractor_generality.py",
        output_parser="generality-lines",
        metrics_parser="extractor-generality-metrics-json",
        required_metrics=(
            "dataset_id",
            "dataset_version",
            "dataset_case_count",
            "extractor",
            "capture_cases",
            "capture_recall",
            "capture_recall_predicate_only",
            "abstain_cases",
            "abstain_clean",
            "over_capture",
            "gap_cases",
            "slot_coverage",
            "missing_slots",
            "gating_cases",
            "known_limitation_open",
            "evaluator_version",
        ),
        version="1",
        component="C0",
        expected_cases=56,
        dataset_id="sora-extractor-generality-cn-v1",
        dataset_version=4,
        dataset_case_count=56,
        dataset_case_field="dataset_case_count",
        diagnostic_metrics=("extractor_generality",),
    ),
    EvaluationSpec(
        id="embedding-chinese-provider",
        title="Chinese embedding and fused retrieval evaluation",
        script="eval_embedding_chinese.py",
        output_parser="embedding-gates",
        metrics_parser="embedding-metrics-json",
        required_metrics=(
            "dataset_id",
            "dataset_version",
            "dataset_case_count",
            "provider_profile",
            "embedding_model",
            "requests_total",
            "embedding_requests",
            "embedding_dim",
            "quality_cases",
        ),
        version="4",
        component="C1",
        external_provider=True,
        required_env=(
            "SORA_EMBEDDING_API_KEY",
            "SORA_EMBEDDING_BASE_URL",
            "SORA_EMBEDDING_MODEL",
        ),
        expected_cases=7,
        dataset_id="sora-embedding-retrieval-cn-v1",
        dataset_version=3,
        dataset_case_count=32,
        dataset_case_field="dataset_case_count",
        diagnostic_metrics=("provider_telemetry",),
    ),
    EvaluationSpec(
        id="m1-persona-dialogue-contract",
        title="M1 persona dialogue contract (content-free structure and boundaries)",
        script_path="core/scripts/eval_persona_dialogue.py",
        output_parser="persona-dialogue-lines",
        metrics_parser="persona-dialogue-metrics-json",
        required_metrics=(
            "dataset_id",
            "dataset_version",
            "dataset_case_count",
            "shape_accuracy",
            "boilerplate_rate",
            "truth_boundary_accuracy",
            "own_life_accuracy",
            "manual_review_required",
            "evaluator_version",
            "model_profile",
            "persona_profile",
        ),
        # 3: the metrics contract changed (audit G-08) -- coverage_accuracy is
        # gone (a constant about the dataset) and the style contract is a
        # one-time boolean, not a per-case verdict. An old reading and this one
        # are not the same measurement.
        version="3",
        component="M1",
        expected_cases=10,
        dataset_id="sora-persona-dialogue-v1",
        dataset_version=2,
        dataset_case_count=10,
        dataset_case_field="dataset_case_count",
        diagnostic_metrics=("persona_dialogue",),
    ),
    EvaluationSpec(
        id="m1-persona-dialogue-provider",
        title="M1 persona dialogue provider A/B (old vs new persona, opt-in)",
        script_path="core/scripts/eval_persona_dialogue.py",
        # Without this flag the script runs its OFFLINE arm and the provider
        # metrics parser refuses the result -- the A/B never ran, and it looked
        # like a metrics problem.
        script_args=("--provider",),
        output_parser="persona-dialogue-lines",
        metrics_parser="persona-dialogue-provider-metrics-json",
        required_metrics=(
            "dataset_id",
            "dataset_version",
            "dataset_case_count",
            "requests_total",
            "failed_requests",
            "boilerplate_hits",
            "manual_review_required",
            "profile_ids",
            "chat_model",
            "evaluator_version",
        ),
        version="1",
        component="M1",
        external_provider=True,
        required_any_env=(("SORA_OPENAI_API_KEY", "OPENAI_API_KEY"),),
        expected_cases=10,
        dataset_id="sora-persona-dialogue-v1",
        dataset_version=2,
        dataset_case_count=10,
        dataset_case_field="dataset_case_count",
        diagnostic_metrics=("persona_dialogue_provider",),
    ),
    EvaluationSpec(
        id="mimo-tts-chinese-provider",
        title="MiMo TTS Chinese audio evaluation",
        script="mimo_tts_eval.py",
        output_parser="mimo-json",
        version="1",
        component="M3",
        external_provider=True,
        required_any_env=(("SORA_MIMO_API_KEY", "MIMO_API_KEY"),),
        expected_cases=5,
    ),
)

EVALUATION_REGISTRY = EvaluationRegistry.from_specs(EVALUATIONS)


def _configuration_missing(spec: EvaluationSpec, env: dict[str, str]) -> list[str]:
    missing = [name for name in spec.required_env if not env.get(name)]
    for alternatives in spec.required_any_env:
        if not any(env.get(name) for name in alternatives):
            missing.append("one of " + ", ".join(alternatives))
    return missing


#: Shortest value that may be substring-replaced out of an evaluation report.
#:
#: Redaction here is a literal substring replace, so a value of length 1 cannot be
#: removed without removing every occurrence of that character from the whole
#: report. That is not a theoretical concern: an environment flag named
#: ``*_API_KEY_HELPER_DISABLED=1`` matches the secret-name pattern below, and
#: redacting its value turned every ``RET-01`` into ``RET-0[REDACTED]`` -- which
#: then failed the case parser and made 7 of 15 passing cases invisible.
#:
#: The trade-off is explicit: a credential shorter than this is no longer masked
#: in the report. A value that short is not a usable credential, and the report
#: is a local artifact written next to the process that already holds the value.
#: Raise this floor rather than lower it if a real short secret ever appears.
_MIN_REDACT_LEN = 8


def _redact(text: str, env: dict[str, str]) -> str:
    secrets = {
        value
        for name, value in env.items()
        if value
        and len(value) >= _MIN_REDACT_LEN
        and re.search(r"(KEY|TOKEN|SECRET|PASSWORD)", name, re.IGNORECASE)
    }
    variants: set[str] = set()
    for secret in secrets:
        variants.update(
            {
                secret,
                quote(secret, safe=""),
                base64.b64encode(secret.encode("utf-8")).decode("ascii"),
                base64.urlsafe_b64encode(secret.encode("utf-8")).decode("ascii"),
            }
        )
    for secret in sorted(variants, key=len, reverse=True):
        text = text.replace(secret, "[REDACTED]")
    return text


def _parse_junit_cases(report_path: Path) -> list[dict[str, Any]]:
    try:
        root = ET.parse(report_path).getroot()
    except (ET.ParseError, OSError):
        return []

    cases: list[dict[str, Any]] = []
    for testcase in root.iter("testcase"):
        failure = testcase.find("failure")
        error = testcase.find("error")
        skipped = testcase.find("skipped")
        issue = failure if failure is not None else error
        status = "FAIL" if issue is not None else "SKIP" if skipped is not None else "PASS"
        detail = None
        if issue is not None:
            detail = issue.get("message") or (issue.text or "").strip() or "test failed"
        elif skipped is not None:
            detail = skipped.get("message") or (skipped.text or "").strip() or "skipped"
        class_name = testcase.get("classname", "")
        test_name = testcase.get("name", "unnamed")
        cases.append(
            {
                "id": f"{class_name}::{test_name}" if class_name else test_name,
                "status": status,
                "detail": detail,
            }
        )
    return cases


def _command_for(spec: EvaluationSpec, junit_path: Path | None) -> list[str]:
    if spec.script is not None or spec.script_path is not None:
        if spec.script_path is not None:
            registered_path = Path(spec.script_path)
            if registered_path.is_absolute():
                raise ValueError("registered script_path must be relative to the repository")
            script_path = (REPO_ROOT / registered_path).resolve()
            label = spec.script_path
            if not script_path.is_relative_to(REPO_ROOT):
                raise ValueError(f"registered script is outside the repository: {label}")
        else:
            script_path = (CORE_ROOT / "scripts" / str(spec.script)).resolve()
            label = spec.script
        if not script_path.is_file():
            raise FileNotFoundError(f"registered script is missing: {label}")
        return [sys.executable, str(script_path), *spec.script_args]

    test_paths: list[str] = []
    for item in spec.test_files:
        path = (CORE_ROOT / item).resolve()
        if not path.is_relative_to(REPO_ROOT) or not path.is_file():
            raise FileNotFoundError(f"registered test file is missing or outside repo: {item}")
        test_paths.append(str(path))
    if not test_paths or junit_path is None:
        raise ValueError("pytest evaluation requires test files and a JUnit report path")
    return [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-c",
        str(CORE_ROOT / "pyproject.toml"),
        *test_paths,
        f"--junitxml={junit_path}",
    ]


def _parse_c0_lines(output: str) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for line in output.splitlines():
        match = re.match(r"^(PASS|FAIL)\s+(CN-\d+)\s+(.*)$", line.strip())
        if match:
            mark, case_id, detail = match.groups()
            cases.append(
                {
                    "id": case_id,
                    "status": mark,
                    "name": detail.split("  ", 1)[0].strip(),
                    "detail": detail.strip() if mark == "FAIL" else None,
                }
            )
    return cases


def _parse_embedding_gates(output: str) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    pattern = r"^([A-Z][A-Z0-9_]*_GATE)\s+(pass|fail|not_run)(?:\s+reason=(.*))?$"
    for line in output.splitlines():
        budget_match = re.match(r"^PROVIDER_BUDGET_FAIL\s+(.*)$", line.strip())
        if budget_match:
            cases.append(
                {
                    "id": "PROVIDER_BUDGET",
                    "status": "SKIP",
                    "detail": budget_match.group(1),
                }
            )
            continue
        match = re.match(pattern, line.strip())
        if match:
            case_id, mark, detail = match.groups()
            cases.append(
                {
                    "id": case_id,
                    "status": "SKIP" if mark == "not_run" else mark.upper(),
                    "detail": detail,
                }
            )
    return cases


def _parse_mimo_json(output: str) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for line in output.splitlines():
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict) and "case" in value:
            cases.append(
                {
                    "id": str(value["case"]),
                    "status": (
                        "PASS"
                        if value.get("pcm_bytes", 0) and not value.get("error")
                        else "FAIL"
                    ),
                    "detail": value.get("error"),
                }
            )
    return cases


def _parse_memory_quality_lines(output: str) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for line in output.splitlines():
        match = re.match(r"^(PASS|FAIL)\s+(RET-\d+)\s+(.*)$", line.strip())
        if match:
            mark, case_id, detail = match.groups()
            cases.append(
                {
                    "id": case_id,
                    "status": mark,
                    "name": detail.split(" expected=", 1)[0].strip(),
                    "detail": detail if mark == "FAIL" else None,
                }
            )
    return cases


def _parse_memory_subjective_lines(output: str) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for line in output.splitlines():
        match = re.match(r"^(PASS|FAIL)\s+(SUBJ-\d+)$", line.strip())
        if match is None:
            continue
        mark, case_id = match.groups()
        cases.append({"id": case_id, "status": mark, "name": case_id})
    return cases


def _parse_memory_subjective_metrics_json(
    output: str,
) -> dict[str, Any] | None:
    metrics: dict[str, Any] | None = None
    for line in output.splitlines():
        if not line.startswith("MEMORY_SUBJECTIVE_METRICS "):
            continue
        try:
            value = json.loads(line.split(" ", 1)[1])
        except json.JSONDecodeError:
            return None
        if not isinstance(value, dict):
            return None
        results = value.get("results")
        if not isinstance(results, list) or not results:
            return None
        counts = (value.get("cases"), value.get("passed"), value.get("failed"))
        if any(type(count) is not int or count < 0 for count in counts):
            return None
        if counts[1] + counts[2] != counts[0] or counts[0] != len(results):
            return None
        metrics = value
    return metrics


def _parse_runtime_lifecycle_lines(output: str) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for line in output.splitlines():
        match = re.match(r"^(PASS|FAIL)\s+(LIFE-\d+)\s+(.*)$", line.strip())
        if match:
            mark, case_id, detail = match.groups()
            cases.append(
                {
                    "id": case_id,
                    "status": mark,
                    "name": detail.split(" checks=", 1)[0].strip(),
                    "detail": detail if mark == "FAIL" else None,
                }
            )
    return cases


def _parse_shared_project_lines(output: str) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for line in output.splitlines():
        match = re.match(r"^(PASS|FAIL)\s+(SP-\d+)\s+(.*)$", line.strip())
        if match:
            mark, case_id, detail = match.groups()
            cases.append(
                {
                    "id": case_id,
                    "status": mark,
                    "name": detail.split(" checks=", 1)[0].strip(),
                    "detail": detail if mark == "FAIL" else None,
                }
            )
    return cases


def _parse_vector_rerank_lines(output: str) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for line in output.splitlines():
        match = re.match(r"^(PASS|FAIL)\s+(VR-\d+)\s+(.*)$", line.strip())
        if match:
            mark, case_id, detail = match.groups()
            cases.append(
                {
                    "id": case_id,
                    "status": mark,
                    "name": detail.strip(),
                    "detail": detail if mark == "FAIL" else None,
                }
            )
    return cases


def _parse_persona_dialogue_lines(output: str) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for line in output.splitlines():
        match = re.match(r"^(PASS|FAIL)\s+(PERS-\d+)\s*(.*)$", line.strip())
        if match:
            mark, case_id, detail = match.groups()
            cases.append(
                {
                    "id": case_id,
                    "status": mark,
                    "name": detail.strip() or "persona dialogue contract",
                    "detail": detail if mark == "FAIL" else None,
                }
            )
    return cases


def _parse_persona_dialogue_metrics_json(output: str) -> dict[str, Any] | None:
    metrics: dict[str, Any] | None = None
    for line in output.splitlines():
        if line.startswith("PERSONA_DIALOGUE_METRICS "):
            try:
                metrics = json.loads(line.split(" ", 1)[1])
            except json.JSONDecodeError:
                return None
    if not isinstance(metrics, dict):
        return None
    # dataset_id/version/case_count consistency is enforced separately by
    # _dataset_metric_mismatches against the spec; here only structure.
    required = (
        "shape_accuracy",
        "boilerplate_rate",
        "truth_boundary_accuracy",
        "own_life_accuracy",
        "manual_review_required",
        "evaluator_version",
        "model_profile",
        "persona_profile",
    )
    if any(key not in metrics for key in required):
        return None
    return metrics


def _parse_persona_dialogue_provider_metrics_json(output: str) -> dict[str, Any] | None:
    metrics: dict[str, Any] | None = None
    for line in output.splitlines():
        if line.startswith("PERSONA_DIALOGUE_PROVIDER_METRICS "):
            try:
                metrics = json.loads(line.split(" ", 1)[1])
            except json.JSONDecodeError:
                return None
    if not isinstance(metrics, dict):
        return None
    required = (
        "dataset_id",
        "dataset_version",
        "dataset_case_count",
        "requests_total",
        "failed_requests",
        "boilerplate_hits",
        "manual_review_required",
        "profile_ids",
        "chat_model",
        "evaluator_version",
    )
    if any(key not in metrics for key in required):
        return None
    return metrics


def _parse_open_retrieval_lines(output: str) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for line in output.splitlines():
        budget_match = re.match(r"^PROVIDER_BUDGET_FAIL\s+(.*)$", line.strip())
        if budget_match:
            cases.append(
                {
                    "id": "PROVIDER_BUDGET",
                    "status": "SKIP",
                    "detail": budget_match.group(1),
                }
            )
            continue
        match = re.match(r"^(PASS|FAIL)\s+(OPEN-[A-Z0-9-]+)\s*(.*)$", line.strip())
        if match:
            mark, case_id, detail = match.groups()
            cases.append(
                {
                    "id": case_id,
                    "status": mark,
                    "name": detail.strip() or "open retrieval case",
                    "detail": detail.strip() if mark == "FAIL" else None,
                }
            )
    return cases


def _valid_open_inventory(value: object, *, expected_cases: int | None) -> bool:
    if not isinstance(value, list):
        return False
    if expected_cases is not None and len(value) != expected_cases:
        return False
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, dict):
            return False
        case_id = item.get("id")
        if not isinstance(case_id, str) or not case_id or case_id in seen:
            return False
        seen.add(case_id)
        if type(item.get("passed")) is not bool:
            return False
        if not isinstance(item.get("cohort"), str) or not item["cohort"]:
            return False
        if not isinstance(item.get("failed_stages"), list) or any(
            not isinstance(stage, str) or not stage
            for stage in item["failed_stages"]
        ):
            return False
        checks = item.get("checks")
        if not isinstance(checks, list):
            return False
        for check in checks:
            if (
                not isinstance(check, dict)
                or not isinstance(check.get("id"), str)
                or not check["id"]
                or type(check.get("passed")) is not bool
            ):
                return False
    return True


def _parse_open_embedding_metrics_json(
    output: str,
    *,
    expected_dataset_id: str | None = None,
    expected_dataset_version: str | int | None = None,
    expected_dataset_case_count: int | None = None,
) -> dict[str, Any] | None:
    metrics: dict[str, Any] | None = None
    for line in output.splitlines():
        if not line.startswith("OPEN_EMBED_METRICS "):
            continue
        try:
            value = json.loads(line.removeprefix("OPEN_EMBED_METRICS "))
        except json.JSONDecodeError:
            continue
        if not isinstance(value, dict):
            continue
        if (
            value.get("metric_mode") != "open_memory_retrieval_v1"
            or not isinstance(value.get("dataset_id"), str)
            or type(value.get("dataset_version")) is not int
            or type(value.get("dataset_case_count")) is not int
            or type(value.get("evaluator_version")) is not int
        ):
            continue
        if (
            expected_dataset_id is not None
            and value["dataset_id"] != expected_dataset_id
        ):
            continue
        if (
            expected_dataset_version is not None
            and value["dataset_version"] != expected_dataset_version
        ):
            continue
        if (
            expected_dataset_case_count is not None
            and value["dataset_case_count"] != expected_dataset_case_count
        ):
            continue
        count_fields = (
            "cases",
            "passed",
            "failed",
            "answerable_cases",
            "answerable_targets",
            "embedding_inputs",
            "request_upper_bound",
            "requests_total",
            "embedding_requests",
            "failed_requests",
        )
        if any(
            type(value.get(field)) is not int or value[field] < 0
            for field in count_fields
        ):
            continue
        if (
            value["passed"] + value["failed"] != value["cases"]
            or value["cases"] != value["dataset_case_count"]
            or value["requests_total"] != value["embedding_requests"]
            or value["failed_requests"] > value["requests_total"]
            or value["embedding_requests"] != value["request_upper_bound"]
        ):
            continue
        if (
            not isinstance(value.get("accuracy"), (int, float))
            or not math.isfinite(float(value["accuracy"]))
            or round(float(value["accuracy"]), 4)
            != round(value["passed"] / max(1, value["cases"]), 4)
        ):
            continue
        rate_fields = (
            "candidate_recall_at_5",
            "final_recall_at_5",
            "false_answer_rate",
            "trace_completeness",
        )
        if any(
            type(value.get(field)) not in (int, float)
            or not math.isfinite(float(value[field]))
            or not 0.0 <= float(value[field]) <= 1.0
            for field in rate_fields
        ):
            continue
        temporal = value.get("temporal_consistency")
        if temporal is not None and (
            type(temporal) not in (int, float)
            or not math.isfinite(float(temporal))
            or not 0.0 <= float(temporal) <= 1.0
        ):
            continue
        importance = value.get("importance_pairwise")
        if not isinstance(importance, dict):
            continue
        pair_counts = (
            "requested_pairs",
            "candidate_pairs",
            "eligible_pairs",
            "business_hits",
        )
        if any(
            type(importance.get(field)) is not int or importance[field] < 0
            for field in pair_counts
        ):
            continue
        if not (
            importance["requested_pairs"]
            >= importance["candidate_pairs"]
            >= importance["eligible_pairs"]
            >= importance["business_hits"]
        ):
            continue
        if not isinstance(value.get("by_cohort"), dict):
            continue
        text_fields = (
            "provider_profile",
            "embedding_model",
            "retrieval_profile",
            "provider",
        )
        if any(
            not isinstance(value.get(field), str) or not value[field]
            for field in text_fields
        ):
            continue
        if type(value.get("embedding_dim")) is not int or value["embedding_dim"] < 1:
            continue
        batches = value.get("embedding_batches")
        if (
            not isinstance(batches, list)
            or not batches
            or any(type(size) is not int or size < 1 for size in batches)
            or sum(batches) != value["embedding_inputs"]
            or len(batches) != value["request_upper_bound"]
        ):
            continue
        if not isinstance(value.get("acceptance"), dict) or type(
            value.get("accepted")
        ) is not bool:
            continue
        failed_case_ids = value.get("failed_case_ids")
        if (
            not isinstance(failed_case_ids, list)
            or len(failed_case_ids) != value["failed"]
            or len(set(failed_case_ids)) != len(failed_case_ids)
            or any(not isinstance(case_id, str) or not case_id for case_id in failed_case_ids)
        ):
            continue
        if not _valid_open_inventory(
            value.get("case_diagnostics"),
            expected_cases=value["dataset_case_count"],
        ):
            continue
        metrics = value
    return metrics


def _parse_open_retrieval_metrics_json(
    output: str,
    *,
    expected_dataset_id: str | None = None,
    expected_dataset_version: str | int | None = None,
    expected_dataset_case_count: int | None = None,
) -> dict[str, Any] | None:
    metrics: dict[str, Any] | None = None
    for line in output.splitlines():
        if not line.startswith("OPEN_RETRIEVAL_METRICS "):
            continue
        try:
            value = json.loads(line.removeprefix("OPEN_RETRIEVAL_METRICS "))
        except json.JSONDecodeError:
            continue
        if not isinstance(value, dict):
            continue
        if (
            value.get("metric_mode") != "open_memory_retrieval_v1"
            or not isinstance(value.get("dataset_id"), str)
            or type(value.get("dataset_version")) is not int
            or type(value.get("dataset_case_count")) is not int
            or type(value.get("evaluator_version")) is not int
        ):
            continue
        if (
            expected_dataset_id is not None
            and value["dataset_id"] != expected_dataset_id
        ):
            continue
        if (
            expected_dataset_version is not None
            and value["dataset_version"] != expected_dataset_version
        ):
            continue
        if (
            expected_dataset_case_count is not None
            and value["dataset_case_count"] != expected_dataset_case_count
        ):
            continue
        count_fields = (
            "cases",
            "passed",
            "failed",
            "answerable_cases",
            "answerable_targets",
        )
        if any(
            type(value.get(field)) is not int or value[field] < 0
            for field in count_fields
        ):
            continue
        if (
            value["passed"] + value["failed"] != value["cases"]
            or value["cases"] != value["dataset_case_count"]
            or not isinstance(value.get("accuracy"), (int, float))
            or not math.isfinite(float(value["accuracy"]))
            or round(float(value["accuracy"]), 4)
            != round(value["passed"] / max(1, value["cases"]), 4)
        ):
            continue
        rate_fields = (
            "candidate_recall_at_5",
            "final_recall_at_5",
            "false_answer_rate",
            "trace_completeness",
        )
        if any(
            type(value.get(field)) not in (int, float)
            or not math.isfinite(float(value[field]))
            or not 0.0 <= float(value[field]) <= 1.0
            for field in rate_fields
        ):
            continue
        temporal = value.get("temporal_consistency")
        if temporal is not None and (
            type(temporal) not in (int, float)
            or not math.isfinite(float(temporal))
            or not 0.0 <= float(temporal) <= 1.0
        ):
            continue
        importance = value.get("importance_pairwise")
        if not isinstance(importance, dict):
            continue
        pair_counts = (
            "requested_pairs",
            "candidate_pairs",
            "eligible_pairs",
            "business_hits",
        )
        if any(
            type(importance.get(field)) is not int or importance[field] < 0
            for field in pair_counts
        ):
            continue
        if not (
            importance["requested_pairs"]
            >= importance["candidate_pairs"]
            >= importance["eligible_pairs"]
            >= importance["business_hits"]
        ):
            continue
        if (
            not isinstance(value.get("by_cohort"), dict)
            or not isinstance(value.get("acceptance"), dict)
            or type(value.get("accepted")) is not bool
        ):
            continue
        failed_case_ids = value.get("failed_case_ids")
        if (
            not isinstance(failed_case_ids, list)
            or len(failed_case_ids) != value["failed"]
            or len(set(failed_case_ids)) != len(failed_case_ids)
            or any(not isinstance(case_id, str) or not case_id for case_id in failed_case_ids)
        ):
            continue
        if not _valid_open_inventory(
            value.get("case_diagnostics"),
            expected_cases=value["dataset_case_count"],
        ):
            continue
        metrics = value
    return metrics


def _valid_vector_inventory(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    cases, passed, failed = value.get("cases"), value.get("passed"), value.get("failed")
    accuracy = value.get("accuracy")
    case_ids, failed_case_ids = value.get("case_ids"), value.get("failed_case_ids")
    if any(type(item) is not int or item < 0 for item in (cases, passed, failed)):
        return False
    if passed + failed != cases or cases < 1:
        return False
    if (
        type(accuracy) not in (int, float)
        or not math.isfinite(float(accuracy))
        or round(float(accuracy), 4) != round(passed / cases, 4)
    ):
        return False
    return (
        isinstance(case_ids, list)
        and len(case_ids) == cases
        and len(set(case_ids)) == cases
        and all(isinstance(item, str) and item for item in case_ids)
        and isinstance(failed_case_ids, list)
        and len(failed_case_ids) == failed
        and len(set(failed_case_ids)) == failed
        and all(item in case_ids for item in failed_case_ids)
    )


def _parse_vector_rerank_metrics_json(
    output: str,
    *,
    expected_dataset_id: str | None = None,
    expected_dataset_version: str | int | None = None,
    expected_dataset_case_count: int | None = None,
) -> dict[str, Any] | None:
    metrics: dict[str, Any] | None = None
    for line in output.splitlines():
        if not line.startswith("VECTOR_RERANK_METRICS "):
            continue
        try:
            value = json.loads(line.removeprefix("VECTOR_RERANK_METRICS "))
        except json.JSONDecodeError:
            continue
        if not isinstance(value, dict):
            continue
        if (
            expected_dataset_id is not None
            and value.get("dataset_id") != expected_dataset_id
        ):
            continue
        if (
            expected_dataset_version is not None
            and value.get("dataset_version") != expected_dataset_version
        ):
            continue
        if (
            expected_dataset_case_count is not None
            and value.get("dataset_case_count") != expected_dataset_case_count
        ):
            continue
        if (
            not isinstance(value.get("dataset_id"), str)
            or type(value.get("dataset_version")) is not int
            or type(value.get("dataset_case_count")) is not int
            or not _valid_vector_inventory(value)
            or not all(
                _valid_vector_inventory(value.get(name))
                for name in ("candidate_scope", "vector_rerank", "salience_precedence")
            )
        ):
            continue
        metrics = value
    return metrics


_PAIRWISE_COUNT_FIELDS = (
    "requested_pairs",
    "candidate_pairs",
    "eligible_pairs",
    "signal_ranked_pairs",
    "baseline_hits",
    "signal_hits",
    "business_hits",
)


def _valid_pairwise_counts(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    if any(
        type(value.get(field)) is not int or value[field] < 0
        for field in _PAIRWISE_COUNT_FIELDS
    ):
        return False
    requested = value["requested_pairs"]
    candidate = value["candidate_pairs"]
    eligible = value["eligible_pairs"]
    signal_ranked = value["signal_ranked_pairs"]
    baseline_hits = value["baseline_hits"]
    signal_hits = value["signal_hits"]
    business_hits = value["business_hits"]
    if not requested >= candidate >= eligible >= signal_ranked:
        return False
    if (
        baseline_hits > eligible
        or signal_hits > signal_ranked
        or business_hits > eligible
    ):
        return False
    expected_coverage = (
        "unconfigured"
        if requested == 0
        else "no_candidate_pairs"
        if candidate == 0
        else "no_eligible_pairs"
        if eligible == 0
        else "signal_incomplete"
        if signal_ranked < eligible
        else "measured"
    )
    if value.get("coverage_status") != expected_coverage:
        return False

    rate_fields = (
        ("baseline_accuracy", baseline_hits, eligible),
        ("signal_accuracy", signal_hits, signal_ranked),
        ("business_accuracy", business_hits, eligible),
        ("signal_pair_coverage", signal_ranked, eligible),
    )
    for field, hits, total in rate_fields:
        rate = value.get(field)
        if total == 0:
            if rate is not None:
                return False
            continue
        if (
            type(rate) not in (int, float)
            or not 0.0 <= rate <= 1.0
            or not math.isfinite(float(rate))
            or round(float(rate), 4) != round(hits / total, 4)
        ):
            return False
    return True


def _valid_importance_pairwise_precedence(value: object) -> bool:
    if not isinstance(value, dict) or not _valid_pairwise_counts(value):
        return False
    signal_name = value.get("signal_name")
    by_signal = value.get("by_signal")
    if not isinstance(signal_name, str) or not signal_name:
        return False
    if (
        not isinstance(by_signal, dict)
        or not by_signal
        or any(
            not isinstance(name, str)
            or not name
            or not _valid_pairwise_counts(summary)
            for name, summary in by_signal.items()
        )
    ):
        return False
    signal_names = sorted(by_signal)
    expected_name = signal_names[0] if len(signal_names) == 1 else "mixed"
    if signal_name != expected_name:
        return False
    if not all(
        value[field] == sum(summary[field] for summary in by_signal.values())
        for field in _PAIRWISE_COUNT_FIELDS
    ):
        return False
    by_cohort = value.get("by_cohort")
    if by_cohort is None:
        return True
    if (
        not isinstance(by_cohort, dict)
        or not by_cohort
        or any(
            not isinstance(name, str)
            or not name
            or not _valid_pairwise_counts(summary)
            for name, summary in by_cohort.items()
        )
    ):
        return False
    return all(
        value[field] == sum(summary[field] for summary in by_cohort.values())
        for field in _PAIRWISE_COUNT_FIELDS
    )


def _valid_importance_recall(value: Mapping[str, Any]) -> bool:
    importance_k = value.get("importance_k")
    hits = value.get("importance_hits")
    targets = value.get("importance_targets")
    recall = value.get("importance_recall_at_k")
    if (
        type(importance_k) is not int
        or importance_k < 1
        or type(hits) is not int
        or type(targets) is not int
        or targets < 1
        or not 0 <= hits <= targets
        or type(recall) not in (int, float)
        or not 0.0 <= recall <= 1.0
        or not math.isfinite(float(recall))
    ):
        return False
    return round(float(recall), 4) == round(hits / targets, 4)


def _valid_case_inventory(value: object, *, allow_empty: bool = True) -> bool:
    if not isinstance(value, dict):
        return False
    cases = value.get("cases")
    passed = value.get("passed")
    failed = value.get("failed")
    accuracy = value.get("accuracy")
    case_ids = value.get("case_ids")
    failed_case_ids = value.get("failed_case_ids")
    if any(
        type(count) is not int or count < 0
        for count in (cases, passed, failed)
    ):
        return False
    if not allow_empty and cases < 1:
        return False
    if passed + failed != cases:
        return False
    if (
        type(accuracy) not in (int, float)
        or not math.isfinite(float(accuracy))
        or not 0.0 <= float(accuracy) <= 1.0
        or round(float(accuracy), 4) != round(passed / max(1, cases), 4)
    ):
        return False
    if (
        not isinstance(case_ids, list)
        or len(case_ids) != cases
        or len(set(case_ids)) != len(case_ids)
        or any(not isinstance(case_id, str) or not case_id for case_id in case_ids)
        or not isinstance(failed_case_ids, list)
        or len(failed_case_ids) != failed
        or len(set(failed_case_ids)) != len(failed_case_ids)
        or any(
            not isinstance(case_id, str)
            or case_id not in case_ids
            for case_id in failed_case_ids
        )
    ):
        return False
    return True


_ABSTENTION_COUNT_FIELDS = (
    "cases",
    "expected_abstain_cases",
    "predicted_abstain_cases",
    "true_abstains",
    "false_answers",
    "false_abstains",
    "passed",
    "failed",
)


def _valid_abstention_quality(
    value: object,
    *,
    allow_by_cohort: bool = True,
) -> bool:
    """Validate the binary answer/abstain inventory emitted by Provider evals."""

    if not isinstance(value, dict) or not _valid_case_inventory(value):
        return False
    if any(
        type(value.get(field)) is not int or value[field] < 0
        for field in _ABSTENTION_COUNT_FIELDS
    ):
        return False
    cases = value["cases"]
    if any(
        value[field] > cases
        for field in (
            "expected_abstain_cases",
            "predicted_abstain_cases",
            "true_abstains",
            "false_answers",
            "false_abstains",
        )
    ):
        return False
    if (
        value["expected_abstain_cases"]
        != value["true_abstains"] + value["false_answers"]
        or value["predicted_abstain_cases"]
        != value["true_abstains"] + value["false_abstains"]
        or value["failed"] != value["false_answers"] + value["false_abstains"]
    ):
        return False

    by_cohort = value.get("by_cohort")
    if by_cohort is None:
        return True
    if (
        not allow_by_cohort
        or not isinstance(by_cohort, dict)
        or (cases > 0 and not by_cohort)
    ):
        return False
    if any(
        not isinstance(cohort, str)
        or not cohort
        or cohort != cohort.strip()
        or not _valid_abstention_quality(summary, allow_by_cohort=False)
        for cohort, summary in by_cohort.items()
    ):
        return False
    if any(
        value[field] != sum(summary[field] for summary in by_cohort.values())
        for field in _ABSTENTION_COUNT_FIELDS
    ):
        return False
    cohort_case_ids = [
        case_id
        for summary in by_cohort.values()
        for case_id in summary["case_ids"]
    ]
    return (
        len(cohort_case_ids) == len(set(cohort_case_ids))
        and set(cohort_case_ids) == set(value["case_ids"])
    )


def _parse_quality_metrics_json(output: str) -> dict[str, Any] | None:
    metrics: dict[str, Any] | None = None
    for line in output.splitlines():
        if not line.startswith("QUALITY_METRICS "):
            continue
        try:
            value = json.loads(line.removeprefix("QUALITY_METRICS "))
        except json.JSONDecodeError:
            continue
        if (
            isinstance(value, dict)
            and _valid_importance_recall(value)
            and _valid_importance_pairwise_precedence(
                value.get("importance_pairwise_precedence")
            )
            and _valid_case_inventory(value.get("salience_contract"))
            and _valid_case_inventory(value.get("salience_scale"))
        ):
            metrics = value
    return metrics


def _valid_runtime_lifecycle_metrics(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    if value.get("metric_mode") != "runtime_memory_lifecycle_v1":
        return False
    if not _valid_case_inventory(value):
        return False
    dataset_case_count = value.get("dataset_case_count")
    if type(dataset_case_count) is not int or dataset_case_count != value["cases"]:
        return False
    by_scenario = value.get("by_scenario")
    if (
        not isinstance(by_scenario, dict)
        or not by_scenario
        or any(
            not isinstance(name, str)
            or not name
            or not _valid_case_inventory(summary)
            for name, summary in by_scenario.items()
        )
    ):
        return False
    scenario_case_ids = [
        case_id
        for summary in by_scenario.values()
        for case_id in summary["case_ids"]
    ]
    if (
        len(scenario_case_ids) != value["cases"]
        or len(set(scenario_case_ids)) != value["cases"]
        or set(scenario_case_ids) != set(value["case_ids"])
    ):
        return False
    checks = value.get("checks")
    if (
        not isinstance(checks, dict)
        or not checks
        or any(
            not isinstance(name, str)
            or not name
            or not _valid_case_inventory(summary)
            for name, summary in checks.items()
        )
    ):
        return False
    diagnostics = value.get("case_diagnostics")
    if (
        not isinstance(diagnostics, list)
        or len(diagnostics) != value["cases"]
        or len({item.get("id") for item in diagnostics if isinstance(item, dict)})
        != value["cases"]
    ):
        return False
    diagnostic_ids: list[str] = []
    for diagnostic in diagnostics:
        if (
            not isinstance(diagnostic, dict)
            or not isinstance(diagnostic.get("id"), str)
            or not isinstance(diagnostic.get("scenario"), str)
            or type(diagnostic.get("passed")) is not bool
            or not isinstance(diagnostic.get("failed_check_ids"), list)
            or not isinstance(diagnostic.get("checks"), list)
        ):
            return False
        diagnostic_ids.append(diagnostic["id"])
        check_rows = diagnostic["checks"]
        if not check_rows or any(
            not isinstance(check, dict)
            or not isinstance(check.get("id"), str)
            or not check["id"]
            or type(check.get("passed")) is not bool
            or not isinstance(check.get("expected"), str)
            or not check["expected"]
            or not isinstance(check.get("actual"), str)
            or not check["actual"]
            for check in check_rows
        ):
            return False
        check_ids = [check["id"] for check in check_rows]
        failed_check_ids = diagnostic["failed_check_ids"]
        if (
            len(check_ids) != len(set(check_ids))
            or len(failed_check_ids) != len(set(failed_check_ids))
            or any(
                not isinstance(check_id, str) or check_id not in check_ids
                for check_id in failed_check_ids
            )
            or [
                check["id"] for check in check_rows if not check["passed"]
            ]
            != failed_check_ids
            or diagnostic["passed"] != (not failed_check_ids)
        ):
            return False
    return sorted(diagnostic_ids) == sorted(value["case_ids"])


def _valid_shared_project_metrics(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    if value.get("metric_mode") != "shared_project_lifecycle_v1":
        return False
    if not _valid_case_inventory(value, allow_empty=False):
        return False
    dataset_case_count = value.get("dataset_case_count")
    if type(dataset_case_count) is not int or dataset_case_count != value["cases"]:
        return False
    by_scenario = value.get("by_scenario")
    if (
        not isinstance(by_scenario, dict)
        or not by_scenario
        or any(
            not isinstance(name, str)
            or not name
            or not _valid_case_inventory(summary, allow_empty=False)
            for name, summary in by_scenario.items()
        )
    ):
        return False
    scenario_case_ids = [
        case_id
        for summary in by_scenario.values()
        for case_id in summary["case_ids"]
    ]
    if (
        len(scenario_case_ids) != value["cases"]
        or len(set(scenario_case_ids)) != value["cases"]
        or set(scenario_case_ids) != set(value["case_ids"])
    ):
        return False
    checks = value.get("checks")
    if (
        not isinstance(checks, dict)
        or not checks
        or any(
            not isinstance(name, str)
            or not name
            or not _valid_case_inventory(summary, allow_empty=False)
            for name, summary in checks.items()
        )
    ):
        return False
    diagnostics = value.get("case_diagnostics")
    if (
        not isinstance(diagnostics, list)
        or len(diagnostics) != value["cases"]
        or len({item.get("id") for item in diagnostics if isinstance(item, dict)})
        != value["cases"]
    ):
        return False
    diagnostic_ids: list[str] = []
    for diagnostic in diagnostics:
        if (
            not isinstance(diagnostic, dict)
            or not isinstance(diagnostic.get("id"), str)
            or not isinstance(diagnostic.get("scenario"), str)
            or type(diagnostic.get("passed")) is not bool
            or not isinstance(diagnostic.get("failed_check_ids"), list)
            or not isinstance(diagnostic.get("checks"), list)
        ):
            return False
        diagnostic_ids.append(diagnostic["id"])
        check_rows = diagnostic["checks"]
        if not check_rows or any(
            not isinstance(check, dict)
            or not isinstance(check.get("id"), str)
            or not check["id"]
            or type(check.get("passed")) is not bool
            or not isinstance(check.get("expected"), str)
            or not check["expected"]
            or not isinstance(check.get("actual"), str)
            or not check["actual"]
            for check in check_rows
        ):
            return False
        check_ids = [check["id"] for check in check_rows]
        failed_check_ids = diagnostic["failed_check_ids"]
        if (
            len(check_ids) != len(set(check_ids))
            or len(failed_check_ids) != len(set(failed_check_ids))
            or any(
                not isinstance(check_id, str) or check_id not in check_ids
                for check_id in failed_check_ids
            )
            or [check["id"] for check in check_rows if not check["passed"]]
            != failed_check_ids
            or diagnostic["passed"] != (not failed_check_ids)
        ):
            return False
    return sorted(diagnostic_ids) == sorted(value["case_ids"])


def _parse_runtime_lifecycle_metrics_json(
    output: str,
    *,
    expected_dataset_id: str | None = None,
    expected_dataset_version: str | int | None = None,
    expected_dataset_case_count: int | None = None,
) -> dict[str, Any] | None:
    metrics: dict[str, Any] | None = None
    for line in output.splitlines():
        if not line.startswith("RUNTIME_LIFECYCLE_METRICS "):
            continue
        try:
            value = json.loads(line.removeprefix("RUNTIME_LIFECYCLE_METRICS "))
        except json.JSONDecodeError:
            continue
        if (
            not isinstance(value, dict)
            or (
                expected_dataset_id is not None
                and value.get("dataset_id") != expected_dataset_id
            )
            or (
                expected_dataset_version is not None
                and value.get("dataset_version") != expected_dataset_version
            )
            or (
                expected_dataset_case_count is not None
                and value.get("dataset_case_count") != expected_dataset_case_count
            )
            or not isinstance(value.get("dataset_id"), str)
            or type(value.get("dataset_version")) is not int
            or not _valid_runtime_lifecycle_metrics(value)
        ):
            continue
        metrics = value
    return metrics


def _parse_shared_project_metrics_json(
    output: str,
    *,
    expected_dataset_id: str | None = None,
    expected_dataset_version: str | int | None = None,
    expected_dataset_case_count: int | None = None,
) -> dict[str, Any] | None:
    metrics: dict[str, Any] | None = None
    for line in output.splitlines():
        if not line.startswith("SHARED_PROJECT_METRICS "):
            continue
        try:
            value = json.loads(line.removeprefix("SHARED_PROJECT_METRICS "))
        except json.JSONDecodeError:
            continue
        if (
            not isinstance(value, dict)
            or (
                expected_dataset_id is not None
                and value.get("dataset_id") != expected_dataset_id
            )
            or (
                expected_dataset_version is not None
                and value.get("dataset_version") != expected_dataset_version
            )
            or (
                expected_dataset_case_count is not None
                and value.get("dataset_case_count") != expected_dataset_case_count
            )
            or not isinstance(value.get("dataset_id"), str)
            or type(value.get("dataset_version")) is not int
            or not _valid_shared_project_metrics(value)
        ):
            continue
        metrics = value
    return metrics


def _parse_embedding_metrics_json(
    output: str,
    *,
    expected_dataset_id: str | None = None,
    expected_dataset_version: str | int | None = None,
    expected_dataset_case_count: int | None = None,
) -> dict[str, Any] | None:
    metrics: dict[str, Any] | None = None
    for line in output.splitlines():
        if not line.startswith("EMBED_METRICS "):
            continue
        try:
            value = json.loads(line.removeprefix("EMBED_METRICS "))
        except json.JSONDecodeError:
            continue
        if not isinstance(value, dict):
            continue
        text_fields = ("dataset_id", "provider_profile", "embedding_model")
        if any(not isinstance(value.get(name), str) or not value[name] for name in text_fields):
            continue
        if type(value.get("dataset_version")) is not int or value["dataset_version"] < 1:
            continue
        if expected_dataset_id is not None and value["dataset_id"] != expected_dataset_id:
            continue
        if (
            expected_dataset_version is not None
            and value["dataset_version"] != expected_dataset_version
        ):
            continue
        if (
            expected_dataset_case_count is not None
            and value.get("dataset_case_count") != expected_dataset_case_count
        ):
            continue
        integer_fields = (
            "requests_total",
            "failed_requests",
            "embedding_requests",
            "rerank_requests",
            "embedding_inputs",
            "rerank_documents",
            "dataset_case_count",
        )
        if any(
            type(value.get(name)) is not int or value[name] < 0
            for name in integer_fields
        ):
            continue
        if (
            value["embedding_requests"] < 1
            or value["dataset_case_count"] < 1
            or value["failed_requests"] > value["requests_total"]
            or value["embedding_inputs"] < value["embedding_requests"]
            or value["rerank_documents"] < value["rerank_requests"]
            or value["requests_total"]
            != value["embedding_requests"] + value["rerank_requests"]
        ):
            continue
        dimensions = value.get("embedding_dim")
        if (
            not isinstance(dimensions, list)
            or not dimensions
            or any(type(dimension) is not int or dimension <= 0 for dimension in dimensions)
        ):
            continue
        latency = value.get("latency_ms")
        if not isinstance(latency, dict):
            continue
        valid_latency = True
        for operation, request_count in (
            ("embedding", value["embedding_requests"]),
            ("rerank", value["rerank_requests"]),
        ):
            if request_count == 0:
                continue
            sample = latency.get(operation)
            if not isinstance(sample, dict) or type(sample.get("count")) is not int:
                valid_latency = False
                break
            if sample["count"] != request_count:
                valid_latency = False
                break
            durations = (sample.get("p50_ms"), sample.get("p95_ms"), sample.get("max_ms"))
            if any(
                type(duration) not in (int, float)
                or not math.isfinite(float(duration))
                or duration < 0
                for duration in durations
            ):
                valid_latency = False
                break
        if not valid_latency:
            continue
        quality_cases = value.get("quality_cases")
        required_cohorts = {
            "fts",
            "fused",
            "vector_raw",
            "vector_policy",
            "rewrite",
            "open_rewrite",
            "library_raw",
        }
        if (
            not isinstance(quality_cases, dict)
            or not required_cohorts.issubset(quality_cases)
        ):
            continue
        valid_quality = True
        for summary in quality_cases.values():
            if not isinstance(summary, dict):
                valid_quality = False
                break
            cases, passed, failed = (
                summary.get("cases"),
                summary.get("passed"),
                summary.get("failed"),
            )
            case_ids = summary.get("case_ids")
            failures = summary.get("failed_case_ids")
            accuracy = summary.get("accuracy")
            if (
                any(
                    type(count) is not int or count < 0
                    for count in (cases, passed, failed)
                )
                or cases < 1
                or passed + failed != cases
                or type(accuracy) not in (int, float)
                or not 0.0 <= accuracy <= 1.0
                or round(passed / cases, 4) != round(float(accuracy), 4)
                or not isinstance(case_ids, list)
                or len(case_ids) != cases
                or len(set(case_ids)) != len(case_ids)
                or any(not isinstance(case_id, str) or not case_id for case_id in case_ids)
                or not isinstance(failures, list)
                or len(failures) != failed
                or len(set(failures)) != len(failures)
                or any(
                    not isinstance(case_id, str)
                    or case_id not in case_ids
                    for case_id in failures
                )
            ):
                valid_quality = False
                break
        if not valid_quality:
            continue
        quality_cohorts = value.get("quality_cohorts")
        if quality_cohorts is not None:
            if (
                not isinstance(quality_cohorts, dict)
                or not quality_cohorts
                or any(
                    not isinstance(cohort, str)
                    or not cohort
                    or not _valid_case_inventory(summary, allow_empty=False)
                    for cohort, summary in quality_cohorts.items()
                )
            ):
                continue
        abstention_quality = value.get("abstention_quality")
        if abstention_quality is not None and not _valid_abstention_quality(
            abstention_quality
        ):
            continue
        metrics = value
    return metrics


def _parse_generality_lines(output: str) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for line in output.splitlines():
        match = re.match(
            r"^(PASS|FAIL)\s+(GEN-[ACG]\d{2})\s+\[([a-z]+)/([a-z_]+)\]\s*(.*)$", line.strip()
        )
        if match:
            mark, case_id, kind, group, detail = match.groups()
            cases.append(
                {
                    "id": case_id,
                    "status": mark,
                    "name": f"{kind}/{group}",
                    "detail": detail.strip() if mark == "FAIL" else None,
                }
            )
    return cases


def _parse_generality_metrics_json(output: str) -> dict[str, Any] | None:
    metrics: dict[str, Any] | None = None
    for line in output.splitlines():
        if not line.startswith("EXTRACTOR_GENERALITY_METRICS "):
            continue
        try:
            value = json.loads(line.split(" ", 1)[1])
        except json.JSONDecodeError:
            return None
        if not isinstance(value, dict):
            return None
        if any(key not in value for key in ("capture_cases", "abstain_cases", "gap_cases")):
            return None
        metrics = value
    return metrics


_OUTPUT_PARSERS: dict[str, Callable[[str], list[dict[str, Any]]]] = {
    "c0-lines": _parse_c0_lines,
    "generality-lines": _parse_generality_lines,
    "embedding-gates": _parse_embedding_gates,
    "memory-quality-lines": _parse_memory_quality_lines,
    "memory-subjective-lines": _parse_memory_subjective_lines,
    "open-retrieval-lines": _parse_open_retrieval_lines,
    "persona-dialogue-lines": _parse_persona_dialogue_lines,
    "runtime-lifecycle-lines": _parse_runtime_lifecycle_lines,
    "shared-project-lines": _parse_shared_project_lines,
    "vector-rerank-lines": _parse_vector_rerank_lines,
    "mimo-json": _parse_mimo_json,
}

_METRICS_PARSERS: dict[str, Callable[[str], dict[str, Any] | None]] = {
    "embedding-metrics-json": _parse_embedding_metrics_json,
    "extractor-generality-metrics-json": _parse_generality_metrics_json,
    "open-embedding-metrics-json": _parse_open_embedding_metrics_json,
    "open-retrieval-metrics-json": _parse_open_retrieval_metrics_json,
    "persona-dialogue-metrics-json": _parse_persona_dialogue_metrics_json,
    "persona-dialogue-provider-metrics-json": (
        _parse_persona_dialogue_provider_metrics_json
    ),
    "memory-subjective-metrics-json": _parse_memory_subjective_metrics_json,
    "quality-metrics-json": _parse_quality_metrics_json,
    "runtime-lifecycle-metrics-json": _parse_runtime_lifecycle_metrics_json,
    "shared-project-metrics-json": _parse_shared_project_metrics_json,
    "vector-rerank-metrics-json": _parse_vector_rerank_metrics_json,
}


def _parse_cases(spec: EvaluationSpec, output: str) -> list[dict[str, Any]]:
    parser = _OUTPUT_PARSERS.get(spec.output_parser or "")
    return parser(output) if parser is not None else []


def _parse_metrics(spec: EvaluationSpec, output: str) -> dict[str, Any] | None:
    parser = _METRICS_PARSERS.get(spec.metrics_parser or "")
    if spec.metrics_parser == "embedding-metrics-json":
        return _parse_embedding_metrics_json(
            output,
            expected_dataset_id=spec.dataset_id,
            expected_dataset_version=spec.dataset_version,
            expected_dataset_case_count=spec.dataset_case_count,
        )
    if spec.metrics_parser == "vector-rerank-metrics-json":
        return _parse_vector_rerank_metrics_json(
            output,
            expected_dataset_id=spec.dataset_id,
            expected_dataset_version=spec.dataset_version,
            expected_dataset_case_count=spec.dataset_case_count,
        )
    if spec.metrics_parser == "runtime-lifecycle-metrics-json":
        return _parse_runtime_lifecycle_metrics_json(
            output,
            expected_dataset_id=spec.dataset_id,
            expected_dataset_version=spec.dataset_version,
            expected_dataset_case_count=spec.dataset_case_count,
        )
    if spec.metrics_parser == "shared-project-metrics-json":
        return _parse_shared_project_metrics_json(
            output,
            expected_dataset_id=spec.dataset_id,
            expected_dataset_version=spec.dataset_version,
            expected_dataset_case_count=spec.dataset_case_count,
        )
    if spec.metrics_parser == "open-embedding-metrics-json":
        return _parse_open_embedding_metrics_json(
            output,
            expected_dataset_id=spec.dataset_id,
            expected_dataset_version=spec.dataset_version,
            expected_dataset_case_count=spec.dataset_case_count,
        )
    if spec.metrics_parser == "open-retrieval-metrics-json":
        return _parse_open_retrieval_metrics_json(
            output,
            expected_dataset_id=spec.dataset_id,
            expected_dataset_version=spec.dataset_version,
            expected_dataset_case_count=spec.dataset_case_count,
        )
    return parser(output) if parser is not None else None


def _dataset_metric_mismatches(
    spec: EvaluationSpec, metrics: dict[str, Any] | None
) -> list[str]:
    if not isinstance(metrics, dict) or spec.dataset_id is None:
        return []
    mismatches: list[str] = []
    if metrics.get("dataset_id") != spec.dataset_id:
        mismatches.append(
            f"dataset_id expected {spec.dataset_id!r}, got {metrics.get('dataset_id')!r}"
        )
    actual_version = metrics.get("dataset_version")
    if (
        type(actual_version) is not type(spec.dataset_version)
        or actual_version != spec.dataset_version
    ):
        mismatches.append(
            "dataset_version expected "
            f"{spec.dataset_version!r}, got {actual_version!r}"
        )
    if spec.dataset_case_field is not None:
        actual_count = metrics.get(spec.dataset_case_field)
        if type(actual_count) is not int or actual_count != spec.dataset_case_count:
            mismatches.append(
                f"{spec.dataset_case_field} expected {spec.dataset_case_count!r}, "
                f"got {actual_count!r}"
            )
    return mismatches


def _run_one(
    spec: EvaluationSpec,
    *,
    env: dict[str, str],
    include_providers: bool,
    run=subprocess.run,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "id": spec.id,
        "title": spec.title,
        "version": spec.version,
        "component": spec.component,
        "external_provider": spec.external_provider,
        "status": "SKIP",
        "cases": [],
        "passed": 0,
        "failed": 0,
        "skipped": 0,
        "duration_ms": 0,
        "stdout": "",
        "stderr": "",
        "failure_detail": None,
        "expected_cases": spec.expected_cases,
        "dataset_id": spec.dataset_id,
        "dataset_version": spec.dataset_version,
        "dataset_case_count": spec.dataset_case_count,
        "diagnostic_metrics": list(spec.diagnostic_metrics),
        "diagnostic_only": spec.diagnostic_only,
        "metrics": None,
    }
    if spec.external_provider and not include_providers:
        result["skip_reason"] = "provider evaluation requires explicit --include-provider opt-in"
        result["skipped"] = 1
        return result
    missing = _configuration_missing(spec, env)
    if missing:
        result["skip_reason"] = "missing configuration: " + "; ".join(missing)
        result["skipped"] = 1
        return result

    started = time.perf_counter()
    try:
        with tempfile.TemporaryDirectory(
            prefix="sora-eval-", ignore_cleanup_errors=True
        ) as temporary_dir:
            junit_path = (
                Path(temporary_dir) / "junit.xml" if spec.test_files else None
            )
            command = _command_for(spec, junit_path)
            proc = run(
                command,
                cwd=CORE_ROOT,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=spec.timeout_s,
                check=False,
            )
            stdout = _redact(proc.stdout or "", env)
            stderr = _redact(proc.stderr or "", env)
            cases = (
                _parse_junit_cases(junit_path)
                if junit_path is not None
                else _parse_cases(spec, stdout)
            )
            metrics = _parse_metrics(spec, stdout)
        # The `with` above uses `ignore_cleanup_errors=True` because AGENTS.md
        # requires it; `remove_leftover` is what turns a leftover into a named
        # one instead of a silent directory in the worktree. Shared with
        # `scripts/eval_memory_quality.py`, which has the same shape.
        remove_leftover(Path(temporary_dir))
        result.update(
            stdout=stdout[-20000:],
            stderr=stderr[-20000:],
            cases=cases,
            passed=sum(case["status"] == "PASS" for case in cases),
            failed=sum(case["status"] == "FAIL" for case in cases),
            skipped=sum(case["status"] == "SKIP" for case in cases),
            return_code=proc.returncode,
            metrics=metrics,
        )
        budget_skipped = (
            spec.external_provider
            and proc.returncode == 2
            and any(
                case["id"] == "PROVIDER_BUDGET" and case["status"] == "SKIP"
                for case in cases
            )
        )
        if budget_skipped:
            result.update(
                status="SKIP",
                passed=0,
                failed=0,
                skipped=1,
                skip_reason="provider request budget exceeded before network",
            )
            result["failure_detail"] = None
            result["metrics"] = None
            result["cases"] = [
                case for case in cases if case["id"] == "PROVIDER_BUDGET"
            ]
            # A caller-declared budget is an intentional non-run, not a quality
            # failure and should not make the whole offline report red.
            case_count_ok = True
            metrics_ok = True
        else:
            case_count_ok = bool(cases) and (
                spec.expected_cases is None or len(cases) == spec.expected_cases
            )
            missing_metrics = [
                name
                for name in spec.required_metrics
                if not isinstance(metrics, dict) or name not in metrics
            ]
            dataset_metric_mismatches = _dataset_metric_mismatches(spec, metrics)
            metrics_ok = not missing_metrics and not dataset_metric_mismatches
        success = (
            not budget_skipped
            and proc.returncode == 0
            and result["failed"] == 0
            and case_count_ok
            and metrics_ok
        )
        if not budget_skipped:
            if (
                spec.diagnostic_only
                and proc.returncode == 0
                and case_count_ok
                and metrics_ok
                and result["failed"] > 0
            ):
                result["status"] = "DIAGNOSTIC"
                result["failure_detail"] = (
                    f"diagnostic baseline: {result['failed']} case(s) below "
                    "the pre-registered quality threshold"
                )
            else:
                result["status"] = "PASS" if success else "FAIL"
        if (
            not success
            and result["status"] != "DIAGNOSTIC"
            and not budget_skipped
        ):
            if not case_count_ok:
                if not cases and spec.test_files:
                    failure_detail = f"expected test cases from {spec.test_files}, parsed none"
                elif not cases:
                    failure_detail = "no cases parsed from the registered output parser"
                else:
                    failure_detail = f"expected {spec.expected_cases} cases, parsed {len(cases)}"
            elif not metrics_ok:
                details = []
                if missing_metrics:
                    details.append(
                        "missing required quality metrics: " + ", ".join(missing_metrics)
                    )
                if dataset_metric_mismatches:
                    details.append(
                        "evaluation dataset metadata mismatch: "
                        + "; ".join(dataset_metric_mismatches)
                    )
                failure_detail = "; ".join(details)
            else:
                failure_detail = stderr or stdout or f"exit code {proc.returncode}"
            result["failure_detail"] = failure_detail[-4000:]
    except subprocess.TimeoutExpired as exc:
        stdout = (
            exc.stdout.decode("utf-8", errors="replace")
            if isinstance(exc.stdout, bytes)
            else (exc.stdout or "")
        )
        stderr = (
            exc.stderr.decode("utf-8", errors="replace")
            if isinstance(exc.stderr, bytes)
            else (exc.stderr or "")
        )
        result.update(
            status="FAIL",
            failed=1,
            stdout=_redact(stdout, env)[-20000:],
            stderr=_redact(stderr, env)[-20000:],
            failure_detail=f"timed out after {spec.timeout_s}s",
        )
    except OSError as exc:
        result.update(status="FAIL", failed=1, failure_detail=str(exc))
    result["duration_ms"] = max(0, int((time.perf_counter() - started) * 1000))
    return result


def run_evaluations(
    *,
    selected: tuple[str, ...] | None = None,
    include_providers: bool = False,
    env: dict[str, str] | None = None,
    run=subprocess.run,
) -> dict[str, Any]:
    environment = dict(os.environ if env is None else env)
    # The local provider config file fills environment gaps so provider
    # evaluations resolve the same values the shell injects into Core; real
    # environment variables keep priority, and _redact covers file-sourced
    # secrets because they flow through this same dict.
    for name, value in provider_env_file_settings().items():
        if not environment.get(name):
            environment[name] = value
    ids = selected or tuple(spec.id for spec in EVALUATIONS)
    selected_specs = EVALUATION_REGISTRY.select(ids)
    results = [
        _run_one(
            spec,
            env=environment,
            include_providers=include_providers,
            run=run,
        )
        for spec in selected_specs
    ]
    by_component: dict[str, dict[str, int]] = {}
    for item in results:
        counts = by_component.setdefault(
            item["component"],
            {"total": 0, "passed": 0, "failed": 0, "skipped": 0, "diagnostic": 0},
        )
        counts["total"] += 1
        status_key = {
            "PASS": "passed",
            "FAIL": "failed",
            "SKIP": "skipped",
            "DIAGNOSTIC": "diagnostic",
        }[item["status"]]
        counts[status_key] += 1

    summary = {
        "total": len(results),
        "passed": sum(item["status"] == "PASS" for item in results),
        "failed": sum(item["status"] == "FAIL" for item in results),
        "skipped": sum(item["status"] == "SKIP" for item in results),
        "diagnostic": sum(item["status"] == "DIAGNOSTIC" for item in results),
        "cases_passed": sum(item["passed"] for item in results),
        "cases_failed": sum(item["failed"] for item in results),
        "cases_skipped": sum(item["skipped"] for item in results),
    }
    return {
        "schema_version": 1,
        "application_version": __version__,
        "git_revision": _git_revision(),
        "generated_at": datetime.now(UTC).isoformat(),
        "selection": {
            "selected_ids": [spec.id for spec in selected_specs],
            "components": list(
                dict.fromkeys(spec.component for spec in selected_specs)
            ),
        },
        "summary": summary,
        "by_component": by_component,
        "evaluations": results,
    }


def _git_revision() -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None
