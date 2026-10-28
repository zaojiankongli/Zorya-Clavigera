import asyncio
import pathlib
import shutil
import statistics
import sys
import time

REPO = pathlib.Path(r"C:\Users\饶策\Desktop\me\ai计划_new")
ROOT = REPO / "dist" / "_p339"
sys.path.insert(0, str(REPO / "core" / "src"))
sys.path.insert(0, str(REPO / "tests"))

# Imported, NOT retyped: the file's own comment warns that a retyped copy drifts.
from sqlalchemy import text  # noqa: E402
from test_retrieval_scale import ENTITY_EXACT  # noqa: E402

from sora.store import apply_migrations, create_engine, dispose_engine  # noqa: E402


async def measure(rows: int, drop_indexes: bool, tag: str) -> float:
    db = ROOT / f"{tag}.db"
    if db.exists():
        db.unlink()
    eng = await create_engine(db)
    try:
        await apply_migrations(eng)
        async with eng.begin() as conn:
            for i in range(rows):
                await conn.execute(
                    text(
                        "INSERT INTO assertions (id, subject, predicate, object, "
                        "confidence, status, created_at, updated_at) VALUES "
                        "(:id, :s, 'likes', :o, 1.0, 'active', "
                        "'2026-09-22T00:00:00+00:00', '2026-09-22T00:00:00+00:00')"
                    ),
                    {"id": f"a{i}", "s": "user", "o": f"item{i}"},
                )
        if drop_indexes:
            async with eng.begin() as conn:
                await conn.execute(text("DROP INDEX IF EXISTS idx_assertions_lower_object"))
                await conn.execute(text("DROP INDEX IF EXISTS idx_assertions_lower_subject"))
        async with eng.connect() as conn:
            for _ in range(5):
                await conn.execute(text(ENTITY_EXACT))
            samples = []
            for _ in range(30):
                started = time.perf_counter()
                await conn.execute(text(ENTITY_EXACT))
                samples.append(time.perf_counter() - started)
        return statistics.median(samples)
    finally:
        await dispose_engine(eng)


async def main():
    shutil.rmtree(ROOT, ignore_errors=True)
    ROOT.mkdir(parents=True, exist_ok=True)
    for drop in (False, True):
        label = "indexes DROPPED" if drop else "indexes present"
        ratios = []
        for round_no in range(3):
            tag = f"{'drop' if drop else 'keep'}-{round_no}"
            small = await measure(300, drop, tag + "-s")
            large = await measure(6000, drop, tag + "-l")
            ratios.append(large / small)
            print(
                f"{label} round {round_no + 1}: small={small * 1000:.3f}ms "
                f"large={large * 1000:.3f}ms ratio={large / small:.2f}x"
            )
        print(f"{label}: min={min(ratios):.2f} max={max(ratios):.2f}")
        print()


asyncio.run(main())
