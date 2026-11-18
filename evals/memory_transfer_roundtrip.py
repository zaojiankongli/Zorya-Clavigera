from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
from pathlib import Path

from sora.memory.providers.independent.provider import IndependentMemoryProvider
from sora.memory.providers.native.provider import NativeMemoryProvider
from sora.memory.transfer import export_independent, export_native, import_records
from sora.store import apply_migrations, create_engine


async def run(state_db: Path, workdir: Path) -> dict:
    state_engine = await create_engine(state_db)
    records = await export_native(state_engine)
    await state_engine.dispose()
    independent_db = workdir / "memory-independent.db"
    independent = IndependentMemoryProvider(independent_db)
    await independent.open()
    try:
        forward = await import_records(independent, records)
    finally:
        await independent.close()
    back_records = await export_independent(independent_db)
    engine = await create_engine(workdir / "native.db")
    await apply_migrations(engine)
    native = NativeMemoryProvider(engine)
    await native.open()
    try:
        backward = await import_records(native, back_records)
    finally:
        await native.close()
    return {
        "native_records": len(records),
        "independent_records": len(back_records),
        "forward_imported": forward["imported"],
        "backward_imported": backward["imported"],
        "merged_by_conflict_rules": len(records) - len(back_records),
        "forward_details": [
            f"{record['type']}|{record['claim'].get('subject')}|{record['claim'].get('predicate')}|{record['claim'].get('value')}"
            for record in records
        ],
        "backward_details": [
            f"{record['type']}|{record['claim'].get('subject')}|{record['claim'].get('predicate')}|{record['claim'].get('value')}"
            for record in back_records
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--state-db", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        report = asyncio.run(run(args.state_db, Path(folder)))
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
