"""Run the registered Sora evaluation suite and emit a JSON report.

运行: cd core && uv run python scripts/eval_all.py
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from sora.evaluation import (  # noqa: E402
    EVALUATION_REGISTRY,
    run_evaluations,
)
from sora.scratch import pin_scratch_root_or_force  # noqa: E402


def _console_safe(value: str) -> str:
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    return value.encode(encoding, errors="replace").decode(encoding, errors="replace")


def _brief_failure(value: str) -> str:
    lines = [line.strip() for line in value.splitlines() if line.strip()]
    summaries = [line for line in lines if line.startswith(("FAILED ", "ERROR "))]
    chosen = summaries[-5:] if summaries else lines[-3:]
    return _console_safe("; ".join(chosen)[-800:])


def main() -> int:
    pinned_scratch = pin_scratch_root_or_force(ROOT.parent)
    if pinned_scratch is not None:
        print(f"scratch root redirected out of the worktree: {pinned_scratch}", flush=True)

    parser = argparse.ArgumentParser(description="Run Sora evaluations")
    parser.add_argument(
        "--only",
        action="append",
        choices=[spec.id for spec in EVALUATION_REGISTRY.specs],
        help="run only this registered evaluation (may be repeated)",
    )
    parser.add_argument(
        "--component",
        choices=EVALUATION_REGISTRY.components,
        help="run only evaluations in this registered component",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="list registered evaluations without running them",
    )
    parser.add_argument(
        "--include-provider",
        action="store_true",
        help="opt in to external-provider evaluations; calls may incur cost",
    )
    parser.add_argument(
        "--max-provider-requests",
        type=int,
        default=None,
        help=(
            "set a conservative request upper bound for Provider evaluators; "
            "the embedding evaluator fails before network if exceeded"
        ),
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=ROOT / "dist" / "eval-report.json",
        help="report destination (default: core/dist/eval-report.json)",
    )
    args = parser.parse_args()
    try:
        selected_specs = EVALUATION_REGISTRY.select(
            tuple(args.only) if args.only else None,
            component=args.component,
        )
    except ValueError as exc:
        parser.error(str(exc))
    if not selected_specs:
        parser.error("the selected evaluation profile contains no evaluations")

    if args.list:
        for spec in selected_specs:
            provider = "provider-backed" if spec.external_provider else "offline"
            entrypoint = (
                spec.script_path
                or (f"core/scripts/{spec.script}" if spec.script is not None else None)
                or ",".join(spec.test_files)
            )
            print(
                f"{spec.id}\t{spec.component}\t{provider}\t{spec.title}\t{entrypoint}"
            )
        return 0

    if args.max_provider_requests is not None and args.max_provider_requests < 1:
        parser.error("--max-provider-requests must be positive")
    evaluation_env = None
    if args.max_provider_requests is not None:
        evaluation_env = dict(os.environ)
        evaluation_env["SORA_EVAL_MAX_PROVIDER_REQUESTS"] = str(
            args.max_provider_requests
        )

    report = run_evaluations(
        selected=(
            tuple(spec.id for spec in selected_specs)
            if args.only or args.component
            else None
        ),
        include_providers=args.include_provider,
        env=evaluation_env,
    )
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    args.json_out.write_text(serialized, encoding="utf-8")

    print("Sora Evaluation Report")
    for evaluation in report["evaluations"]:
        print(
            f"{evaluation['status']:<4} {evaluation['id']}: "
            f"{evaluation['passed']} passed, {evaluation['failed']} failed, "
            f"{evaluation['skipped']} skipped"
        )
        if evaluation.get("skip_reason"):
            print(f"     reason: {evaluation['skip_reason']}")
        if evaluation.get("failure_detail"):
            print(f"     detail: {_brief_failure(str(evaluation['failure_detail']))}")
    print("SUMMARY " + json.dumps(report["summary"], ensure_ascii=False))
    print(f"JSON {args.json_out.resolve()}")
    # P-322: a run where every selected evaluation skipped checked nothing and must not
    # say OK. Measured 2026-10-28:
    #   eval_all.py --only mimo-tts-chinese-provider   (no provider opt-in)
    #     SKIP mimo-tts-chinese-provider: 0 passed, 0 failed, 1 skipped
    #     SUMMARY {"total": 1, "passed": 0, "failed": 0, "skipped": 1, ...}
    #     EVAL_ALL_OK      exit 0
    # The only thing this file looked at was `failed`, so "every evaluation skipped" and
    # "every evaluation passed" printed the same word. perf_all.py already refuses this
    # shape (PERF_ALL_NOTHING_RAN); this is the same rule for the other gate. A
    # DIAGNOSTIC result still counts as having run: it produced measurements, not a
    # verdict, but it did run.
    summary = report["summary"]
    total = summary["total"]
    nothing_ran = total == 0 or summary["skipped"] == total
    if nothing_ran:
        print(
            f"every one of the {total} selected evaluation(s) was skipped "
            "-- nothing was checked"
        )
        print("EVAL_ALL_NOTHING_RAN")
        return 1
    print("EVAL_ALL_FAILED" if summary["failed"] else "EVAL_ALL_OK")
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
