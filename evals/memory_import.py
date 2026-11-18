from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from sora.memory.providers.independent.provider import IndependentMemoryProvider
from sora.memory.transfer import import_records


async def run(db_path: Path, source: Path) -> int:
    records = json.loads(source.read_text(encoding="utf-8"))
    provider = IndependentMemoryProvider(db_path)
    await provider.open()
    try:
        report = await import_records(provider, records)
    finally:
        await provider.close()
    print(json.dumps(report, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    args = parser.parse_args()
    return asyncio.run(run(args.db, args.source))


if __name__ == "__main__":
    raise SystemExit(main())
