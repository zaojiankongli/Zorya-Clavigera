from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
from pathlib import Path

from sora.memory.contract import MemoryCandidate, MemoryEvent, MemoryQuery
from sora.memory.providers.independent.provider import IndependentMemoryProvider
from sora.ports.embedding import build_embedding, close_embedding, embedding_settings_from_env


async def run(workdir: Path) -> dict:
    settings = embedding_settings_from_env()
    if settings is None:
        return {"skipped": True, "reason": "embedding not configured"}
    embedding = build_embedding()
    provider = IndependentMemoryProvider(workdir / "memory.db", embedding=embedding)
    await provider.open()
    try:
        for text in ("用户喜欢喝咖啡", "用户每天跑步"):
            evidence_id = await provider.observe(
                MemoryEvent(kind="turn", source="vector", payload={"text": text})
            )
            await provider.remember(
                MemoryCandidate(
                    type="fact",
                    scope="private",
                    privacy="private",
                    claim={
                        "subject": "用户",
                        "predicate": "事实",
                        "object": text,
                        "value": text,
                    },
                    narrative=text,
                    source=evidence_id,
                )
            )
        result = await provider.recall(
            MemoryQuery(text="我平时爱喝什么饮品", scope="private", budget=5)
        )
        narratives = [str(hit.item["narrative"]) for hit in result.hits]
        return {
            "skipped": False,
            "query": "我平时爱喝什么饮品",
            "hits": narratives,
            "vector_recall": any("咖啡" in text for text in narratives),
        }
    finally:
        await provider.close()
        await close_embedding(embedding)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workdir", type=Path, default=None)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        workdir = args.workdir or Path(folder)
        report = asyncio.run(run(workdir))
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
