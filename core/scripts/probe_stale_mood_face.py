import asyncio
import pathlib
import shutil
import sys

REPO = pathlib.Path(r"C:\Users\饶策\Desktop\me\ai计划_new")
ROOT = REPO / "dist" / "_p338"


async def main():
    shutil.rmtree(ROOT, ignore_errors=True)
    ROOT.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(REPO / "core" / "src"))
    from sqlalchemy import text

    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.ipc.handlers.presentation import presentation_get
    from sora.ipc.handlers.self_model import emotion_get
    from sora.ipc.handlers.voice import _tts_style_line
    from sora.ipc.server import CoreContext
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

    async def report(tag):
        face = (await presentation_get(ctx, ask)).payload["emotion"]
        state = (await emotion_get(ctx, ask)).payload
        style = await _tts_style_line(ctx)
        print(tag, "face=", face, "| suggested=", state["suggested_presentation"])
        print("      mood_row_present=", state["mood"] is not None, "| style=", style)

    await emotion.update_mood(valence=0.6, arousal=0.4)
    await report("fresh:  ")

    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE mood_state SET updated_at = :t WHERE id = 1"),
            {"t": "2026-10-26T09:00:00+00:00"},
        )
    await report("3d old: ")

    await dispose_engine(engine)


asyncio.run(main())
