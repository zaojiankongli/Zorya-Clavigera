"""八小时连播的模拟 soak：把长驻结构跑满一段时间，报告结构性增长。

这里量的是结构性指标：观众池的最大持有量、当天回答次数的上限、脉冲计数与轮次
是否对得上、节目单的循环轮次。真实内存读数用 tracemalloc 峰值报告，句柄与 RSS
需要在真机长跑里由外部工具采样，本脚本不伪造那一类读数。

用法：
    cd core
    uv run python scripts/soak.py --hours 8 --json-out dist/soak.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sora.application.soak import run_soak  # noqa: E402


def _positive_finite(raw: str) -> float:
    """argparse 的类型校验：NaN 与 inf 会在后面的整数转换里抛原始 traceback。"""

    value = float(raw)
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError("must be a positive finite number")
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description="simulated long-run soak")
    parser.add_argument("--hours", type=_positive_finite, default=8.0)
    parser.add_argument("--step", type=_positive_finite, default=5.0)
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args()

    tracemalloc.start()
    report = asyncio.run(run_soak(args.hours, step_s=args.step))
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    payload = report.to_dict()
    payload["traced_peak_bytes"] = peak
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    print(
        f"hours={payload['hours']} steps={payload['steps']} "
        f"wall_ms={payload['wall_ms']} traced_peak_bytes={peak}"
    )
    print(
        "audience: "
        f"held_max={payload['audience']['held_max']}/{payload['audience']['capacity']} "
        f"accepted={payload['audience']['counters']['accepted']}"
    )
    print(
        "speaker: "
        f"answered={payload['speaker']['answered']} "
        f"verdicts={sum(payload['speaker']['counters'].values())}"
    )
    print(f"programme: cycles={payload['programme']['cycles']}")
    print("SOAK_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
