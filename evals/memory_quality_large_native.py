from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from sora.memory.contract import MemoryCandidate, MemoryEvent, MemoryQuery
from sora.memory.providers.native.provider import NativeMemoryProvider
from sora.store import apply_migrations, create_engine


@dataclass
class LargeQualityMetrics:
    facts: int
    queries: int
    recall_at_k: float
    precision_at_k: float
    average_hits: float


async def run_suite(db_path: Path, dataset: dict) -> LargeQualityMetrics:
    engine = await create_engine(db_path)
    await apply_migrations(engine)
    provider = NativeMemoryProvider(engine)
    await provider.open()
    try:
        for index, fact in enumerate(dataset["facts"]):
            evidence_id = await provider.observe(
                MemoryEvent(kind="turn", source="large", payload={"text": fact})
            )
            await provider.remember(
                MemoryCandidate(
                    type="fact",
                    scope="private",
                    privacy="private",
                    claim={
                        "subject": "用户",
                        "predicate": f"事实{index}",
                        "object": fact,
                        "value": fact,
                    },
                    narrative=fact,
                    source=evidence_id,
                    confidence=0.9,
                )
            )
        hits_total = 0
        correct_total = 0
        recalled = 0
        for query in dataset["queries"]:
            result = await provider.recall(MemoryQuery(text=query["text"], scope="private"))
            texts = [str(hit.item["narrative"]) for hit in result.hits]
            hits_total += len(texts)
            correct = [text for text in texts if query["expect"] in text]
            correct_total += len(correct)
            if correct:
                recalled += 1
        return LargeQualityMetrics(
            facts=len(dataset["facts"]),
            queries=len(dataset["queries"]),
            recall_at_k=recalled / max(1, len(dataset["queries"])),
            precision_at_k=correct_total / max(1, hits_total),
            average_hits=hits_total / max(1, len(dataset["queries"])),
        )
    finally:
        await provider.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=None)
    args = parser.parse_args()
    dataset = json.loads(
        (
            Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "memory_quality_large.json"
        ).read_text(encoding="utf-8")
    )
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        db_path = args.db or Path(folder) / "memory-quality-large-native.db"
        metrics = asyncio.run(run_suite(db_path, dataset))
        print(json.dumps(asdict(metrics), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
