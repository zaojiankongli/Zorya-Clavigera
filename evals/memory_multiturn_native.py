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

FACTS = [
    "我叫阿策",
    "我喜欢咖啡",
    "我住在杭州",
    "我养了一只猫",
    "我每天跑步",
    "我最近在学吉他",
    "我生日是三月十二",
    "我对花生过敏",
    "我喜欢科幻电影",
    "我怕冷",
]

KEYWORDS = ["阿策", "咖啡", "杭州", "猫", "跑步", "吉他", "生日", "花生", "电影", "怕冷"]


@dataclass
class MultiturnMetrics:
    turns: int
    cross_turn_recall: float
    current_turn_recall: float


async def run_suite(db_path: Path) -> MultiturnMetrics:
    engine = await create_engine(db_path)
    await apply_migrations(engine)
    provider = NativeMemoryProvider(engine)
    await provider.open()
    try:
        current_hits = 0
        cross_hits = 0
        for index, fact in enumerate(FACTS):
            evidence_id = await provider.observe(
                MemoryEvent(kind="turn", source="multiturn", payload={"text": fact})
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
            result = await provider.recall(
                MemoryQuery(text=KEYWORDS[index], scope="private")
            )
            if any(KEYWORDS[index] in hit.item["narrative"] for hit in result.hits):
                current_hits += 1
            if index > 0:
                previous = await provider.recall(
                    MemoryQuery(text=KEYWORDS[index - 1], scope="private")
                )
                if any(
                    KEYWORDS[index - 1] in hit.item["narrative"]
                    for hit in previous.hits
                ):
                    cross_hits += 1
        return MultiturnMetrics(
            turns=len(FACTS),
            cross_turn_recall=cross_hits / max(1, len(FACTS) - 1),
            current_turn_recall=current_hits / max(1, len(FACTS)),
        )
    finally:
        await provider.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=None)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        db_path = args.db or Path(folder) / "memory-multiturn-native.db"
        metrics = asyncio.run(run_suite(db_path))
        print(json.dumps(asdict(metrics), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
