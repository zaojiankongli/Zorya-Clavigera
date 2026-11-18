from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from sora.memory.transfer import export_native
from sora.store import create_engine


async def run(db_path: Path, out_path: Path) -> int:
    engine = await create_engine(db_path)
    records = await export_native(engine)
    out_path.write_text(
        json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"exported {len(records)} records to {out_path}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("memory-export.json"))
    args = parser.parse_args()
    return asyncio.run(run(args.db, args.out))


if __name__ == "__main__":
    raise SystemExit(main())
