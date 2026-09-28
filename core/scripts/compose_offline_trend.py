"""Build a local JSON/HTML trend view from offline profile artifacts.

Example:
    uv run python scripts/compose_offline_trend.py `
      --profile dist/offline-profile.json `
      --profile dist/offline-profile.previous.json `
      --label current --label previous `
      --json-out dist/offline-trend.json `
      --html-out dist/offline-trend.html

The output is local-only and never contacts a Provider.
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sora.quality_diagnostics import build_offline_trend  # noqa: E402


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read profile {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"profile must be a JSON object: {path}")
    return value


def _write_html(path: Path, trend: dict[str, Any]) -> None:
    ids = trend["diagnostic_ids"]
    rows: list[str] = []
    for diagnostic_id in ids:
        cells = []
        for series in trend["series"]:
            item = series["diagnostics"][diagnostic_id]
            value = item["value"]
            if value is None:
                rendered = "—"
            elif isinstance(value, dict):
                rendered = html.escape(
                    " · ".join(f"{key}: {metric}" for key, metric in value.items())
                )
            else:
                rendered = html.escape(str(value))
            cells.append(f"<td data-status='{html.escape(item['status'])}'>{rendered}</td>")
        rows.append(
            "<tr><th>"
            + html.escape(diagnostic_id)
            + "</th>"
            + "".join(cells)
            + "</tr>"
        )
    headers = "".join(
        f"<th>{html.escape(str(series['label']))}</th>" for series in trend["series"]
    )
    document = f"""<!doctype html>
<meta charset="utf-8">
<title>Sora offline quality trend</title>
<style>
body {{ font: 14px system-ui, sans-serif; margin: 2rem; color: #172033; }}
table {{ border-collapse: collapse; min-width: 720px; }}
th, td {{ border: 1px solid #ccd3df; padding: .45rem .65rem; text-align: right; }}
th:first-child {{ text-align: left; }}
td[data-status="missing"] {{ color: #8a4b08; background: #fff4d6; }}
caption {{ text-align: left; font-size: 1.2rem; font-weight: 700; margin-bottom: .7rem; }}
</style>
<table>
<caption>Retrieval / salience diagnostics</caption>
<thead><tr><th>diagnostic</th>{headers}</tr></thead>
<tbody>{''.join(rows)}</tbody>
</table>
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(document, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", type=Path, action="append", required=True)
    parser.add_argument("--label", action="append")
    parser.add_argument(
        "--json-out",
        type=Path,
        default=ROOT / "dist" / "offline-trend.json",
    )
    parser.add_argument("--html-out", type=Path)
    parser.add_argument(
        "--fail-on-gate",
        action="store_true",
        help="exit non-zero when an allow-listed gate diagnostic regresses",
    )
    args = parser.parse_args()
    if args.label is not None and len(args.label) != len(args.profile):
        parser.error("--label must be supplied once per --profile")

    try:
        trend = build_offline_trend(
            [_read_json(path) for path in args.profile],
            labels=args.label,
        )
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(trend, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        if args.html_out is not None:
            _write_html(args.html_out, trend)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    print(f"JSON {args.json_out.resolve()}")
    if args.html_out is not None:
        print(f"HTML {args.html_out.resolve()}")
    print(
        "OFFLINE_TREND_OK "
        f"series={len(trend['series'])} diagnostics={len(trend['diagnostic_ids'])} "
        f"regressions={sum(item['regression_count'] for item in trend['comparisons'])} "
        f"gate_failures={len(trend['gate_failures'])}"
    )
    if args.fail_on_gate and trend["gate_failures"]:
        print("OFFLINE_TREND_GATE_FAILED")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
