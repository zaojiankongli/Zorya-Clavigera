from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
from pathlib import Path

from sora.memory.contract import MemoryCandidate, MemoryEvent, MemoryQuery
from sora.memory.providers.independent.provider import IndependentMemoryProvider
from sora.ports.embedding import build_embedding, close_embedding, embedding_settings_from_env

MEMORIES = (
    ("zh", "用户喜欢喝咖啡"),
    ("en", "The user likes drinking coffee"),
    ("ja", "ユーザーはコーヒーが好き"),
)

QUERIES = (
    ("zh", "用户爱喝什么饮品"),
    ("en", "What does the user like to drink"),
    ("ja", "ユーザーは何を飲むのが好き"),
)


async def run(workdir: Path) -> dict:
    settings = embedding_settings_from_env()
    if settings is None:
        return {"skipped": True, "reason": "embedding not configured"}
    embedding = build_embedding()
    provider = IndependentMemoryProvider(workdir / "memory.db", embedding=embedding)
    await provider.open()
    try:
        for label, text in MEMORIES:
            evidence_id = await provider.observe(
                MemoryEvent(kind="turn", source=label, payload={"text": text})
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
        results = []
        for label, query in QUERIES:
            result = await provider.recall(
                MemoryQuery(text=query, scope="private", budget=5)
            )
            top = str(result.hits[0].item["narrative"]) if result.hits else ""
            results.append({"label": label, "query": query, "top": top})
        return {"skipped": False, "results": results}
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
