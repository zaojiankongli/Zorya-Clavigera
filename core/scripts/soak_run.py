"""CLI wrapper for the M5 soak drill (see sora.runtime.soak)."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from sora.runtime.soak import SoakConfig, run_soak


def main() -> int:
    parser = argparse.ArgumentParser(description="Sora soak drill (local, offline model)")
    parser.add_argument("--messages", type=int, default=40)
    parser.add_argument("--interval", type=float, default=0.2)
    parser.add_argument("--restart-after", type=int, default=None)
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None, help="write JSON report to file")
    args = parser.parse_args()

    report = asyncio.run(
        run_soak(
            SoakConfig(
                messages=args.messages,
                interval_s=args.interval,
                restart_after=args.restart_after,
                data_dir=args.data_dir,
            )
        )
    )
    payload = json.dumps(report.to_dict(), indent=2, ensure_ascii=False)
    print(payload)
    if args.out:
        args.out.write_text(payload + "\n", encoding="utf-8")
    ok = report.acked == report.sent and not report.errors
    if not ok:
        print("SOAK_FAIL", file=sys.stderr)
        return 1
    print("SOAK_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
