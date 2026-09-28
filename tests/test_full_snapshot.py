from __future__ import annotations

from pathlib import Path

import pytest_asyncio
from starlette.testclient import TestClient

from sora.application.conversation import ConversationStore
from sora.application.life import GoalLifeStore
from sora.cognition.emotion import AppraisalEmotionStore
from sora.cognition.reflection import ReflectionStore
from sora.cognition.relationship import SelfRelationshipStore
from sora.cognition.store import CognitionStore
from sora.config import resolve_paths
from sora.inner.culture import SharedCultureStore
from sora.ipc import CoreContext, create_ipc_app
from sora.ports.model import OfflineModel
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine, health_probe


@pytest_asyncio.fixture
async def setup(tmp_path: Path):
    paths = resolve_paths(data_dir=tmp_path / "data").ensure()
    engine = await create_engine(paths.db_path)
    await apply_migrations(engine)
    store = ConversationStore(engine)
    cog = CognitionStore(engine)
    runs_holder = {}

    async def health() -> bool:
        return await health_probe(engine)

    ctx = CoreContext(
        token="snap-token",
        data_dir=str(paths.data),
        health_fn=health,
        conversations=store,
        cognition=cog,
        emotion=AppraisalEmotionStore(engine),
        relationship=SelfRelationshipStore(engine),
        goals=GoalLifeStore(engine),
        culture=SharedCultureStore(engine),
        reflection=ReflectionStore(engine),
        model_profile="offline-v1",
        voice_profile="disabled",
    )
    ctx.runs = RunController(
        store,
        OfflineModel(),
        emit=ctx.emit,
        cognition=cog,
        emotion=ctx.emotion,
        relationship=ctx.relationship,
        culture=ctx.culture,
        reflection=ctx.reflection,
    )
    runs_holder["ctx"] = ctx
    yield ctx
    await dispose_engine(engine)


def test_core_snapshot_includes_domain(setup) -> None:
    ctx = setup
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"v": 1, "revision": 0, "type": "auth", "payload": {"token": "snap-token"}})
        assert ws.receive_json()["type"] == "hello.ack"
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "conversation.send",
                "payload": {"text": "记住这个梗：猫猫点头，我今天很开心"},
            }
        )
        # Drain both the requested snapshot and the run's successful terminal delta.
        # The snapshot can arrive while the offline turn is still applying memories;
        # closing TestClient's AnyIO portal at that point can strand the Core task.
        snapshot_seen = False
        turn_finished = False
        for _ in range(60):
            msg = ws.receive_json()
            if msg["type"] == "core.snapshot_state":
                payload = msg["payload"]
                assert "presentation" in payload
                assert payload["meta"]["voice_profile"] == "disabled"
                snapshot_seen = True
            elif msg["type"] == "conversation.delta" and msg["payload"].get("done") is True:
                turn_finished = True
            if snapshot_seen and turn_finished:
                return
            if not snapshot_seen:
                ws.send_json({"v": 1, "revision": 0, "type": "core.snapshot", "payload": {}})
        if not snapshot_seen:
            raise AssertionError("no snapshot_state")
        raise AssertionError("turn did not finish with conversation.delta(done=true)")
