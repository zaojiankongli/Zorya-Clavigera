from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from sora.memory.transfer import export_independent


async def run(db_path: Path) -> int:
    records = await export_independent(db_path)
    print(json.dumps(records, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, required=True)
    args = parser.parse_args()
    return asyncio.run(run(args.db))


if __name__ == "__main__":
    raise SystemExit(main())
