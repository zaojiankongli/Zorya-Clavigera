"""Compose quality and performance artifacts into one local offline profile.

Example:
    uv run python scripts/compose_offline_report.py \
      --quality-report dist/eval-report.json \
      --performance-report dist/stmt-attribution.json \
      --out dist/offline-profile.json

This script only reads local JSON artifacts and never contacts a Provider.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sora.quality_diagnostics import build_offline_trend  # noqa: E402
from sora.reporting import compose_offline_profile  # noqa: E402


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read JSON artifact {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"JSON artifact must be an object: {path}")
    return value


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--quality-report",
        type=Path,
        default=ROOT / "dist" / "eval-report.json",
    )
    parser.add_argument(
        "--performance-report",
        type=Path,
        action="append",
        default=[],
        help="local performance JSON artifact; may be repeated",
    )
    parser.add_argument(
        "--performance-suite",
        type=Path,
        help="optional perf_all.py suite JSON artifact",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "dist" / "offline-profile.json",
    )
    parser.add_argument(
        "--baseline-profile",
        type=Path,
        action="append",
        default=[],
        help="previous offline profile for regression comparison; may be repeated",
    )
    parser.add_argument(
        "--baseline-label",
        action="append",
        help="label for each baseline profile",
    )
    parser.add_argument(
        "--trend-json-out",
        type=Path,
        help="optional regression trend JSON destination",
    )
    parser.add_argument(
        "--fail-on-gate",
        action="store_true",
        help="exit non-zero if an allow-listed diagnostic gate regresses",
    )
    args = parser.parse_args()
    if args.baseline_label is not None and len(args.baseline_label) != len(
        args.baseline_profile
    ):
        parser.error("--baseline-label must be supplied once per --baseline-profile")

    try:
        report = compose_offline_profile(
            _read_json(args.quality_report),
            [_read_json(path) for path in args.performance_report],
            performance_suite=(
                _read_json(args.performance_suite)
                if args.performance_suite is not None
                else None
            ),
        )
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        trend = None
        if args.baseline_profile:
            trend_profiles = [_read_json(path) for path in args.baseline_profile]
            trend_profiles.append(report)
            labels = (
                list(args.baseline_label)
                if args.baseline_label is not None
                else [f"baseline-{index + 1}" for index in range(len(args.baseline_profile))]
            )
            labels.append("current")
            trend = build_offline_trend(trend_profiles, labels=labels)
            trend_path = args.trend_json_out or args.out.with_name("offline-trend.json")
            trend_path.parent.mkdir(parents=True, exist_ok=True)
            trend_path.write_text(
                json.dumps(trend, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
    except ValueError as exc:
        parser.error(str(exc))
    except OSError as exc:
        parser.error(f"cannot write output {args.out}: {exc}")

    print(f"JSON {args.out.resolve()}")
    regression_count = (
        sum(item["regression_count"] for item in trend["comparisons"]) if trend else 0
    )
    gate_failure_count = len(trend["gate_failures"]) if trend else 0
    print(
        "OFFLINE_PROFILE_OK "
        f"quality={len(report['quality']['evaluations'])} "
        f"performance={len(report['performance']['measurements'])} "
        f"suite={'yes' if report['performance']['suite'] is not None else 'no'} "
        f"regressions={regression_count} gate_failures={gate_failure_count}"
    )
    if trend is not None and args.fail_on_gate and trend["gate_failures"]:
        print("OFFLINE_PROFILE_GATE_FAILED")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
