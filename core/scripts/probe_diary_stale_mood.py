import asyncio
import pathlib
import shutil
import sys

REPO = pathlib.Path(r"C:\Users\饶策\Desktop\me\ai计划_new")
ROOT = REPO / "dist" / "_p340"
sys.path.insert(0, str(REPO / "core" / "src"))

from sqlalchemy import text  # noqa: E402

from sora.application.diary import DiaryStore, DiaryWriter  # noqa: E402
from sora.cognition.emotion import AppraisalEmotionStore  # noqa: E402
from sora.presence.life_day import LifeDayStore  # noqa: E402
from sora.store import apply_migrations, create_engine, dispose_engine  # noqa: E402


async def main():
    shutil.rmtree(ROOT, ignore_errors=True)
    ROOT.mkdir(parents=True, exist_ok=True)
    engine = await create_engine(ROOT / "state.db")
    await apply_migrations(engine)
    try:
        emotion = AppraisalEmotionStore(engine)
        life_day = LifeDayStore(engine)
        store = DiaryStore(engine)
        # No model: the offline RECORD path, which is what a zero-provider install writes.
        writer = DiaryWriter(store, None, life_day=life_day, emotion=emotion)

        await life_day.append(
            kind="step_completed",
            summary="我把「整理书桌」往前推了一步",
            origin="companion",
        )
        await emotion.update_mood(valence=0.6, arousal=0.4)

        fresh = await writer.maybe_write()
        fresh_mood = fresh["mood"] if fresh else None
        print("fresh mood ->", ascii(fresh_mood))

        # A second day, with the mood row now three days old.
        await life_day.append(
            kind="step_completed",
            summary="我把「读一页书」往前推了一步",
            origin="companion",
        )
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE mood_state SET updated_at = :t WHERE id = 1"),
                {"t": "2026-10-26T09:00:00+00:00"},
            )
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM diary_entries"))
        old = await writer.maybe_write()
        stale_mood = old["mood"] if old else None
        print("3d-old mood ->", ascii(stale_mood))
        same = fresh_mood == stale_mood
        stale_win = same and bool(stale_mood)
        print()
        print("VERDICT:", "DIARY_STORES_STALE_MOOD" if stale_win else "DIARY_RESPECTS_FRESHNESS")
    finally:
        await dispose_engine(engine)


asyncio.run(main())
