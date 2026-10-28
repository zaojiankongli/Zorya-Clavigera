import asyncio
import json
import pathlib
import shutil
import sys

REPO = pathlib.Path(r"C:\Users\饶策\Desktop\me\ai计划_new")
ROOT = REPO / "dist" / "_p318"

async def main():
    shutil.rmtree(ROOT, ignore_errors=True)
    ROOT.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(REPO / "core" / "src"))
    from sora.application.conversation import ConversationStore
    from sora.cognition.emotion import AppraisalEmotionStore, presentation_from_mood
    from sora.ipc.handlers.presentation import presentation_get
    from sora.ipc.server import CoreContext
    from sora.protocol import Envelope
    from sora.store import apply_migrations, create_engine, dispose_engine

    engine = await create_engine(ROOT / "state.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    emotion = AppraisalEmotionStore(engine)

    async def healthy():
        return True

    ctx = CoreContext(token="t", data_dir=str(ROOT), health_fn=healthy, conversations=conversations)
    ctx.emotion = emotion

    print("mood before:", json.dumps(await emotion.current_mood()))
    reply0 = await presentation_get(ctx, Envelope(type="presentation.get", payload={}))
    print("face before:", reply0.payload["emotion"])

    # A clearly positive statement, through the REAL store.
    res = await emotion.update_mood(valence=0.6, arousal=0.3)
    print("recorded:", json.dumps(res, default=str)[:220])
    mood = await emotion.current_mood()
    print("mood after:", json.dumps(mood))
    print("presentation_from_mood(real mood):", presentation_from_mood(mood))
    reply1 = await presentation_get(ctx, Envelope(type="presentation.get", payload={}))
    print("face after:", reply1.payload["emotion"])
    print("PROBE_DONE")
    await dispose_engine(engine)

asyncio.run(main())