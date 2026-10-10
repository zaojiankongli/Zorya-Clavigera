"""E9: shared.activity over the wire — reachable is wired (the F-4 lesson).

The store had 6 tests and zero callers: an unwired capability fails the
completion rule ("new capability must reach IPC/runtime"). These tests drive
the five new commands through the real WebSocket app with a real SQLite
database, so the handler mapping, the payload shapes and the store semantics
are all checked on the path the shell will actually use.
"""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from starlette.testclient import TestClient

from sora.application.copresence import (
    CoPresenceStore,
    JointAttentionStore,
    SharedActivityStore,
)
from sora.ipc import CoreContext, create_ipc_app
from sora.store import apply_migrations, create_engine, dispose_engine

TOKEN = "shared-activity-token"


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "shared-activity.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


def _ctx(engine) -> CoreContext:
    async def health() -> bool:
        return True

    return CoreContext(
        token=TOKEN,
        data_dir=str(Path(engine.url.database or ".")),
        health_fn=health,
        joint_attention=JointAttentionStore(engine),
        copresence=CoPresenceStore(engine),
        shared_activity=SharedActivityStore(engine),
    )


def _send(ws, payload: dict) -> dict:
    ws.send_json({"v": 1, "id": str(uuid4()), "revision": 0, **payload})
    return ws.receive_json()


def _auth(ws) -> None:
    ws.send_json(
        {
            "v": 1,
            "id": str(uuid4()),
            "revision": 0,
            "type": "auth",
            "payload": {"token": TOKEN},
        }
    )
    assert ws.receive_json()["type"] == "hello.ack"


def _ack_joint_attention(ws) -> dict:
    reply = _send(
        ws,
        {
            "type": "joint.propose",
            "payload": {
                "target_ref": "doc:par/3",
                "target_type": "document_range",
                "purpose": "一起读这段",
                "initiator": "user",
            },
        },
    )
    assert reply["type"] == "joint.state", reply
    session_id = reply["payload"]["session"]["session_id"]
    acked = _send(
        ws,
        {
            "type": "joint.ack",
            "payload": {"session_id": session_id, "user_action": "看这段"},
        },
    )
    assert acked["type"] == "joint.state"
    return acked["payload"]["session"]


@pytest.mark.asyncio
async def test_shared_activity_full_chain_over_the_wire(engine) -> None:
    client = TestClient(create_ipc_app(_ctx(engine)))
    with client:
        with client.websocket_connect("/ws") as ws:
            _auth(ws)
            joint = _ack_joint_attention(ws)

            started = _send(
                ws,
                {
                    "type": "shared.activity.start",
                    "payload": {"joint_attention_id": joint["session_id"]},
                },
            )
            assert started["type"] == "shared.activity.state", started
            activity = started["payload"]["activity"]
            assert activity["status"] == "active"
            assert activity["shared_progress"] == 0
            activity_id = activity["activity_id"]

            contributed = _send(
                ws,
                {
                    "type": "shared.activity.contribute",
                    "payload": {
                        "activity_id": activity_id,
                        "actor": "user",
                        "step": "我先读完了第一段",
                    },
                },
            )
            assert contributed["type"] == "shared.activity.state"
            assert contributed["payload"]["activity"]["user_step"] == "我先读完了第一段"
            assert contributed["payload"]["activity"]["shared_progress"] == 1

            paused = _send(
                ws,
                {
                    "type": "shared.activity.pause",
                    "payload": {
                        "activity_id": activity_id,
                        "waiting_on": "她的理解",
                    },
                },
            )
            assert paused["payload"]["activity"]["status"] == "paused"
            assert paused["payload"]["activity"]["waiting_on"] == "她的理解"

            resumed = _send(
                ws,
                {"type": "shared.activity.resume", "payload": {"activity_id": activity_id}},
            )
            assert resumed["payload"]["activity"]["status"] == "active"
            assert resumed["payload"]["activity"]["waiting_on"] is None

            listed = _send(ws, {"type": "shared.activity.status", "payload": {}})
            assert listed["type"] == "shared.activity.state"
            activities = listed["payload"]["activities"]
            assert [a["activity_id"] for a in activities] == [activity_id]

            one = _send(
                ws,
                {"type": "shared.activity.status", "payload": {"activity_id": activity_id}},
            )
            assert one["payload"]["activity"]["activity_id"] == activity_id


@pytest.mark.asyncio
async def test_shared_activity_start_requires_jointly_attending_over_the_wire(
    engine,
) -> None:
    client = TestClient(create_ipc_app(_ctx(engine)))
    with client:
        with client.websocket_connect("/ws") as ws:
            _auth(ws)
            # No joint-attention session: the store's gate must reach the wire.
            reply = _send(
                ws,
                {
                    "type": "shared.activity.start",
                    "payload": {"joint_attention_id": "does-not-exist"},
                },
            )
            assert reply["type"] == "error"
            assert "joint" in str(reply["payload"]["message"])


@pytest.mark.asyncio
async def test_shared_activity_commands_refuse_without_store(engine) -> None:
    async def health() -> bool:
        return True

    ctx = CoreContext(
        token=TOKEN,
        data_dir=str(Path(engine.url.database or ".")),
        health_fn=health,
    )
    client = TestClient(create_ipc_app(ctx))
    with client:
        with client.websocket_connect("/ws") as ws:
            _auth(ws)
            reply = _send(ws, {"type": "shared.activity.status", "payload": {}})
            assert reply["type"] == "error"
            assert reply["payload"]["code"] == "unavailable"
