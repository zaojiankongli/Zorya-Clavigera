from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from sora.memory.contract import ForgetRequest, MemoryCandidate, MemoryEvent, MemoryQuery
from sora.memory.providers.native.provider import NativeMemoryProvider
from sora.store import apply_migrations, create_engine


@dataclass
class NativeMemoryMetrics:
    cases: int
    recall_accuracy: float
    forget_hit_rate: float
    scope_leak_rate: float
    passed: bool


async def run_suite(db_path: Path) -> NativeMemoryMetrics:
    engine = await create_engine(db_path)
    await apply_migrations(engine)
    provider = NativeMemoryProvider(engine)
    await provider.open()
    try:
        passed = 0
        cases = 0

        cases += 1
        evidence_id = await provider.observe(
            MemoryEvent(kind="turn", source="eval", payload={"text": "用户喜欢喝咖啡"})
        )
        await provider.remember(
            MemoryCandidate(
                type="fact",
                scope="private",
                privacy="private",
                claim={
                    "subject": "用户",
                    "predicate": "喜欢",
                    "object": "饮料",
                    "value": "咖啡",
                },
                narrative="用户喜欢喝咖啡",
                source=evidence_id,
                confidence=0.9,
            )
        )
        hit = await provider.recall(MemoryQuery(text="咖啡", scope="private"))
        if hit.hits and "咖啡" in hit.hits[0].item["narrative"]:
            passed += 1

        cases += 1
        item_id = None
        evidence_id = await provider.observe(
            MemoryEvent(kind="turn", source="eval", payload={"text": "用户喜欢爬山"})
        )
        item_id = await provider.remember(
            MemoryCandidate(
                type="fact",
                scope="private",
                privacy="private",
                claim={
                    "subject": "用户",
                    "predicate": "喜欢",
                    "object": "运动",
                    "value": "爬山",
                },
                narrative="用户喜欢爬山",
                source=evidence_id,
                confidence=0.9,
            )
        )
        if item_id is not None:
            await provider.forget(ForgetRequest(ids=(item_id,)))
        gone = await provider.recall(MemoryQuery(text="爬山", scope="private"))
        if not gone.hits:
            passed += 1

        cases += 1
        evidence_id = await provider.observe(
            MemoryEvent(kind="turn", source="eval", payload={"text": "群友喜欢喝茶"})
        )
        await provider.remember(
            MemoryCandidate(
                type="fact",
                scope="group:1",
                privacy="private",
                claim={
                    "subject": "群友",
                    "predicate": "喜欢",
                    "object": "饮料",
                    "value": "茶",
                },
                narrative="群友喜欢喝茶",
                source=evidence_id,
                confidence=0.9,
            )
        )
        private_hits = await provider.recall(MemoryQuery(text="茶", scope="private"))
        leak = any(hit.item["scope"] != "private" for hit in private_hits.hits)
        if not leak:
            passed += 1

        return NativeMemoryMetrics(
            cases=cases,
            recall_accuracy=1.0 if passed >= 1 else 0.0,
            forget_hit_rate=1.0 if passed >= 2 else 0.0,
            scope_leak_rate=1.0 if leak else 0.0,
            passed=passed == cases,
        )
    finally:
        await provider.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=None)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        db_path = args.db or Path(folder) / "memory-eval-native.db"
        metrics = asyncio.run(run_suite(db_path))
        print(json.dumps(asdict(metrics), ensure_ascii=False, indent=2))
    return 0 if metrics.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
