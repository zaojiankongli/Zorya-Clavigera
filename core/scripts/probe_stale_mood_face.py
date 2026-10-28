import asyncio
import pathlib
import shutil
import sys

REPO = pathlib.Path(r"C:\Users\饶策\Desktop\me\ai计划_new")
ROOT = REPO / "dist" / "_p337"


async def main():
    shutil.rmtree(ROOT, ignore_errors=True)
    ROOT.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(REPO / "core" / "src"))
    from sqlalchemy import text

    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.ipc.handlers.presentation import presentation_get
    from sora.ipc.server import CoreContext
    from sora.presence.mood_vocab import is_fresh
    from sora.protocol import Envelope
    from sora.store import apply_migrations, create_engine, dispose_engine

    engine = await create_engine(ROOT / "state.db")
    await apply_migrations(engine)
    emotion = AppraisalEmotionStore(engine)

    async def healthy():
        return True

    ctx = CoreContext(token="t", data_dir=str(ROOT), health_fn=healthy)
    ctx.emotion = emotion
    ask = Envelope(type="presentation.get", payload={})

    await emotion.update_mood(valence=0.6, arousal=0.3)
    mood = await emotion.current_mood()
    fresh = await presentation_get(ctx, ask)
    mood_fresh = is_fresh(mood.get("updated_at"))
    print("fresh:    face=", fresh.payload["emotion"], "is_fresh=", mood_fresh)

    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE mood_state SET updated_at = :t WHERE id = 1"),
            {"t": "2026-10-26T09:00:00+00:00"},
        )
    aged = await emotion.current_mood()
    stale = await presentation_get(ctx, ask)
    aged_fresh = is_fresh(aged.get("updated_at"))
    print("13h+ old: face=", stale.payload["emotion"], "is_fresh=", aged_fresh)

    stale_face = stale.payload["emotion"]
    verdict = "FACE_IGNORES_FRESHNESS" if stale_face == "happy" else "FACE_RESPECTS_FRESHNESS"
    print()
    print("VERDICT:", verdict)
    await dispose_engine(engine)


asyncio.run(main())
