"""Measure how much of a person's life the fact extractor can actually catch.

Usage: uv run python scripts/eval_extractor_generality.py [--json-out PATH]

Why this exists. The extractor's own unit tests were written from shapes the rule
table matches, so they reported a complete implementation while a probe over
ordinary personal-life Chinese (interests, habits, work, body, pets) recalled a
quarter of what a person meant. This dataset is labelled the other way round: each
expectation comes from asking what a human means by the sentence, and the dataset
records that provenance so nobody re-derives it from the rules.

It separates three things on purpose, because collapsing them is how a gap becomes
invisible:
  capture  - a durable self-statement the schema HAS a slot for. A miss is an
             extractor defect.
  abstain  - producing anything here invents a user fact. This is the expensive
             direction and always fails the run.
  gap      - a durable self-statement the schema has NO slot for. Producing
             nothing is correct today; these cases measure how much of a persona
             the storage vocabulary cannot hold, which is a design question rather
             than a bug.

The script polices its own premises: a case whose label contradicts its kind
aborts rather than silently moving between buckets, and every expectation must
name a predicate the product actually declares.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from sora.cognition.extractors import ExtractionPipeline, semantic_strategy_from_env
from sora.cognition.retrieval import _PREDICATE_EMBED

REPO_ROOT = Path(__file__).resolve().parents[2]
DATASET = REPO_ROOT / "evals" / "extractor_generality_cn_v1.json"
DATASET_ID = "sora-extractor-generality-cn-v1"
DATASET_VERSION = 2
EVALUATOR_VERSION = "1"
# Characterisation floor, not an endorsement: it exists so a regression in what the
# extractor catches turns red. Raise it only together with the dataset notes and the
# slice doc that records why.
BASELINE_CAPTURE_RECALL = 0.23
KINDS = ("capture", "abstain", "gap")


class DatasetError(ValueError):
    """The dataset contradicts itself; a measurement over it would mean nothing."""


def _validate(case: dict[str, Any], seen_ids: set[str]) -> None:
    case_id = str(case.get("id", ""))
    kind = str(case.get("kind", ""))
    if not case_id or case_id in seen_ids:
        raise DatasetError(f"case id missing or duplicated: {case_id!r}")
    if kind not in KINDS:
        raise DatasetError(f"{case_id}: unknown kind {kind!r}")
    if not str(case.get("sentence", "")).strip():
        raise DatasetError(f"{case_id}: empty sentence")
    expected = case.get("expected")
    if not isinstance(expected, list):
        raise DatasetError(f"{case_id}: expected must be a list")
    # A mislabelled case silently changes the meaning of every rate below, which is
    # exactly how an earlier probe reported a clean must-not-set it never was.
    if kind == "abstain" and expected:
        raise DatasetError(f"{case_id}: an abstain case cannot expect triples")
    if kind == "capture" and not expected:
        raise DatasetError(f"{case_id}: a capture case must expect at least one triple")
    for want in expected:
        predicate = want.get("predicate")
        if kind == "gap":
            if predicate is not None:
                raise DatasetError(f"{case_id}: a gap case cannot name a predicate")
            continue
        if predicate not in _PREDICATE_EMBED:
            raise DatasetError(f"{case_id}: expected predicate {predicate!r} is not declared")
    seen_ids.add(case_id)


def _pipeline() -> ExtractionPipeline:
    """The same seam the runtime uses, so the gate scores what actually writes memory.

    Scoring ``extract_user_assertions`` directly would keep reporting a clean abstain set
    after a second strategy is calibrated and wired, while the companion stores facts the
    user never claimed. Unconfigured stays rules-only: no client is built, no call made.
    """
    from sora.ports.embedding import build_embedding, embedding_settings_from_env

    embedding = build_embedding() if embedding_settings_from_env() is not None else None
    strategy = semantic_strategy_from_env(embedding)
    return ExtractionPipeline(tuple(item for item in (strategy,) if item is not None))


async def _produced(pipeline: ExtractionPipeline, sentence: str) -> list[tuple[str, str]]:
    return [
        (str(item["predicate"]), str(item["object"]))
        for item in await pipeline.extract(sentence)
    ]


async def _judge(pipeline: ExtractionPipeline, case: dict[str, Any]) -> dict[str, Any]:
    kind = str(case["kind"])
    got = await _produced(pipeline, str(case["sentence"]))
    wanted = case["expected"]
    if kind == "abstain":
        passed = not got
        detail = "" if passed else "over-capture " + ", ".join(f"{p}/{o}" for p, o in got)
        return {"passed": passed, "strict": passed, "predicate_only": passed, "detail": detail}
    if kind == "gap":
        return {
            "passed": not got,
            "strict": not got,
            "predicate_only": not got,
            "detail": "" if not got else "captured " + ", ".join(f"{p}/{o}" for p, o in got),
        }
    missing: list[str] = []
    loose = 0
    partial = 0
    for want in wanted:
        predicate = str(want["predicate"])
        object_wanted = want.get("object")
        hits = [value for name, value in got if name == predicate]
        if not hits:
            missing.append(f"{predicate}/{object_wanted}")
            continue
        if object_wanted is not None and str(object_wanted) not in hits:
            # Right fact, wrong span: the value kept a quantifier or swallowed the
            # tail of the clause. Counted as predicate-only credit, never as a miss,
            # so a trimming defect is not misread as a recall defect.
            partial += 1
        loose += 1
    wanted_predicates = {str(want["predicate"]) for want in wanted}
    extra = [f"{p}/{o}" for p, o in got if p not in wanted_predicates]
    passed = not missing and not extra and not partial
    detail = ""
    if missing:
        detail += "missing " + ", ".join(missing)
    if partial:
        detail += ("; " if detail else "") + "object span off (right predicate, wrong value)"
    if extra:
        detail += ("; " if detail else "") + "unexpected " + ", ".join(extra)
    return {
        "passed": passed,
        "strict": passed and loose == len(wanted),
        "predicate_only": loose > 0,
        "detail": detail,
    }


async def run() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--report-out", type=Path, default=None)
    parser.add_argument("--min-capture-recall", type=float, default=BASELINE_CAPTURE_RECALL)
    args = parser.parse_args()
    # The console cannot encode these sentences; the report file is the readable one.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    pipeline = _pipeline()

    raw = json.loads(DATASET.read_text(encoding="utf-8"))
    if raw.get("dataset_id") != DATASET_ID or raw.get("dataset_version") != DATASET_VERSION:
        raise DatasetError(
            f"dataset identity mismatch: {raw.get('dataset_id')} v{raw.get('dataset_version')}"
        )
    cases = raw["cases"]
    seen: set[str] = set()
    for case in cases:
        _validate(case, seen)
    declared = raw.get("case_count")
    if declared is not None and declared != len(cases):
        raise DatasetError(f"case_count declares {declared}, dataset holds {len(cases)}")

    results = [(case, await _judge(pipeline, case)) for case in cases]
    capture = [(c, r) for c, r in results if c["kind"] == "capture"]
    abstain = [(c, r) for c, r in results if c["kind"] == "abstain"]
    gaps = [(c, r) for c, r in results if c["kind"] == "gap"]

    capture_strict = sum(1 for _c, r in capture if r["passed"])
    capture_predicate = sum(1 for _c, r in capture if r["predicate_only"])
    over_capture = sum(1 for _c, r in abstain if not r["passed"])
    gap_hit = sum(1 for _c, r in gaps if not r["passed"])
    capture_recall = capture_strict / len(capture)
    predicate_recall = capture_predicate / len(capture)
    slot_coverage = len(capture) / (len(capture) + len(gaps))

    report: list[str] = [
        "Extractor generality over personal-life Chinese",
        f"dataset {DATASET_ID} v{DATASET_VERSION}  cases {len(cases)}",
        f"labels: {raw.get('label_provenance', '')}",
        "",
        f"capture cases {len(capture)}   exact-triple recall {capture_strict}/{len(capture)}"
        f" = {capture_recall:.0%}   predicate-only {capture_predicate}/{len(capture)}"
        f" = {predicate_recall:.0%}",
        f"abstain cases {len(abstain)}   clean {len(abstain) - over_capture}/{len(abstain)}",
        f"gap cases {len(gaps)}   slot coverage {slot_coverage:.0%}"
        " (share of durable self-statements the predicate inventory can hold)",
        "",
    ]
    open_known = sum(
        1 for case, verdict in results if not case.get("gating", True) and not verdict["passed"]
    )
    report.append(
        f"gating cases {sum(1 for case in cases if case.get('gating', True))} of {len(cases)}"
        f"; reported-not-gating still open: {open_known}"
    )
    for case, verdict in results:
        # A reported-not-gating case is a named, measured limitation, not a pass. It
        # keeps its own status so the harness does not fold it into the gate.
        gating = case.get("gating", True)
        mark = "PASS" if verdict["passed"] else ("FAIL" if gating else "KNOWN")
        line = f"{mark} {case['id']} [{case['kind']}/{case['group']}] {case['sentence']}"
        if mark != "PASS" and verdict["detail"]:
            produced = await _produced(pipeline, str(case["sentence"]))
            line += f"\n       {verdict['detail']}   produced={produced}"
        report.append(line)
        print(line.encode("ascii", "backslashreplace").decode("ascii"))

    metrics = {
        "dataset_id": DATASET_ID,
        "dataset_version": DATASET_VERSION,
        "dataset_case_count": len(cases),
        "evaluator_version": EVALUATOR_VERSION,
        "extractor": "rules" if not pipeline.strategies else "+".join(
            ("rules", *pipeline.strategies)
        ),
        "capture_cases": len(capture),
        "capture_recall": round(capture_recall, 4),
        "capture_recall_predicate_only": round(predicate_recall, 4),
        "abstain_cases": len(abstain),
        "abstain_clean": len(abstain) - over_capture,
        "over_capture": over_capture,
        "gap_cases": len(gaps),
        "gap_captured": gap_hit,
        "slot_coverage": round(slot_coverage, 4),
        "gating_cases": sum(1 for case in cases if case.get("gating", True)),
        "known_limitation_open": open_known,
        "missing_slots": sorted({str(case["group"]) for case, _r in gaps}),
    }
    print("EXTRACTOR_GENERALITY_METRICS " + json.dumps(metrics, ensure_ascii=True))

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        payload = {"metrics": metrics, "cases": [case["id"] for case in cases]}
        args.json_out.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    if args.report_out is not None:
        args.report_out.parent.mkdir(parents=True, exist_ok=True)
        args.report_out.write_text("\n".join(report) + "\n", encoding="utf-8")

    failures: list[str] = []
    if over_capture:
        failures.append(f"{over_capture} abstain case(s) produced user facts")
    if capture_recall < args.min_capture_recall:
        failures.append(
            f"capture recall {capture_recall:.0%} below floor {args.min_capture_recall:.0%}"
        )
    for line in failures:
        print("EXTRACTOR_GENERALITY_FAIL " + line)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
