"""Offline held-out evaluation for the open-domain retrieval contract.

Run from ``core/``:

    uv run python scripts/eval_open_memory_quality.py

This runner intentionally uses the production lexical retrieval path with
embedding disabled.  It is a baseline/diagnostic profile, not an open-domain
semantic-quality claim.  ``--strict`` turns the pre-registered acceptance
thresholds into a non-zero exit code; the default keeps the gap report usable
while the semantic/provider path is still being implemented.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
from pathlib import Path

from sora.scratch import pin_scratch_root_or_force

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parent
sys.path.insert(0, str(ROOT / "src"))

from sora.cognition.open_retrieval_eval import (  # noqa: E402
    evaluate_open_case,
    summarize_open_retrieval,
)
from sora.cognition.open_retrieval_runner import (  # noqa: E402
    load_open_trace_candidates,
    seed_open_dataset,
)
from sora.cognition.store import CognitionStore  # noqa: E402
from sora.evaluation_data import (  # noqa: E402
    OpenMemoryRetrievalDataset,
    load_open_memory_retrieval_dataset,
)
from sora.store import apply_migrations, create_engine, dispose_engine  # noqa: E402

DATASET_PATH = REPO_ROOT / "evals" / "memory_retrieval_open_cn_v1.json"


async def run_offline(dataset: OpenMemoryRetrievalDataset) -> dict[str, object]:
    pin_scratch_root_or_force()
    with tempfile.TemporaryDirectory(
        prefix="sora-open-retrieval-", ignore_cleanup_errors=True
    ) as raw_directory:
        engine = await create_engine(Path(raw_directory) / "open-retrieval.db")
        await apply_migrations(engine)
        cognition = CognitionStore(engine)
        key_to_id, fact_predicates = await seed_open_dataset(cognition, dataset)
        id_to_key = {value: key for key, value in key_to_id.items()}
        results = []
        try:
            for case in dataset.cases:
                selected, trace_id = await cognition.search_active_with_trace(
                    case.query,
                    limit=5,
                )
                candidates = await load_open_trace_candidates(
                    engine,
                    trace_id,
                    id_to_key=id_to_key,
                )
                selected_keys = tuple(
                    id_to_key[item.id]
                    for item in selected
                    if item.id in id_to_key
                )
                results.append(
                    evaluate_open_case(
                        case,
                        candidates=candidates,
                        selected_keys=selected_keys,
                        fact_predicates=fact_predicates,
                        trace_present=trace_id is not None,
                    )
                )
        finally:
            await dispose_engine(engine)

    metrics = summarize_open_retrieval(
        results,
        dataset_id=dataset.dataset_id,
        dataset_version=dataset.version,
        dataset_case_count=dataset.case_count,
    )
    metrics["retrieval_profile"] = "offline-lexical"
    metrics["provider"] = "disabled"
    return metrics


def _write_json(path: Path, metrics: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate held-out open retrieval quality")
    parser.add_argument("--dataset", type=Path, default=DATASET_PATH)
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument(
        "--strict",
        action="store_true",
        help="return non-zero when the pre-registered acceptance thresholds are not met",
    )
    args = parser.parse_args(argv)

    dataset = load_open_memory_retrieval_dataset(args.dataset)
    metrics = asyncio.run(run_offline(dataset))
    for diagnostic in metrics["case_diagnostics"]:
        case_id = str(diagnostic["id"])
        if diagnostic["passed"]:
            print(f"PASS {case_id}")
        else:
            stages = ",".join(str(item) for item in diagnostic["failed_stages"])
            print(f"FAIL {case_id} stages={stages}")
    print("OPEN_RETRIEVAL_METRICS " + json.dumps(metrics, ensure_ascii=False, sort_keys=True))
    if args.json_out is not None:
        _write_json(args.json_out, metrics)

    if metrics["accepted"]:
        print("OPEN_RETRIEVAL_OK")
        return 0
    print("OPEN_RETRIEVAL_NOT_ACCEPTED")
    return 1 if args.strict else 0


if __name__ == "__main__":
    raise SystemExit(main())
