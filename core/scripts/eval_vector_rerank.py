"""CLI wrapper for the offline bounded vector-rerank evaluator."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parent
DATASET_PATH = REPO_ROOT / "evals" / "vector_rerank_scope_v1.json"
sys.path.insert(0, str(ROOT / "src"))


async def _run() -> int:
    from sora.cognition.vector_eval import run_vector_rerank_evaluation

    report = await run_vector_rerank_evaluation(DATASET_PATH)
    results = report["results"]
    for item in results:
        print(
            f"{'PASS' if item['passed'] else 'FAIL'} "
            f"{item['id']} {item['name']}"
        )
    metrics = report["metrics"]
    print("VECTOR_RERANK_METRICS " + json.dumps(metrics, ensure_ascii=False, sort_keys=True))
    return 0 if not metrics["failed_case_ids"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_run()))
