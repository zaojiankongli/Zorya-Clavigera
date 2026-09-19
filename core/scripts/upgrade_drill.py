"""CLI wrapper for the M5 upgrade drill (see sora.store.upgrade)."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from sora.config import resolve_paths
from sora.store.upgrade import run_upgrade_drill


def main() -> int:
    parser = argparse.ArgumentParser(description="Sora upgrade drill (local, offline)")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="data leaf dir; defaults to the app data dir",
    )
    args = parser.parse_args()

    data_dir = args.data_dir if args.data_dir is not None else resolve_paths(None).data
    report = asyncio.run(run_upgrade_drill(data_dir))
    payload = json.dumps(report, indent=2, ensure_ascii=False)
    print(payload)
    if not report.get("overall"):
        print("UPGRADE_DRILL_FAIL", file=sys.stderr)
        return 1
    print("UPGRADE_DRILL_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
