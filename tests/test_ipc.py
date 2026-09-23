from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest_asyncio
from starlette.testclient import TestClient

from sora.config import PROVIDER_STATUS
from sora.ipc import CoreContext, create_ipc_app
from sora.store import apply_migrations, create_engine, dispose_engine, health_probe


@pytest_asyncio.fixture
async def ctx(tmp_path: Path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)

    async def health() -> bool:
        return await health_probe(engine)

    yield CoreContext(token="test-token-secret", data_dir=str(tmp_path), health_fn=health)
    await dispose_engine(engine)


def test_ws_requires_token(ctx: CoreContext) -> None:
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws") as ws:
        request_id = str(uuid4())
        ws.send_json({"v": 1, "id": request_id, "revision": 0, "type": "hello", "payload": {}})
        data = ws.receive_json()
        assert data["type"] == "error"
        assert data["payload"]["code"] == "unauthorized"
        assert data["reply_to"] == request_id


def test_ws_auth_then_hello(ctx: CoreContext) -> None:
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws") as ws:
        request_id = str(uuid4())
        ws.send_json(
            {
                "v": 1,
                "id": request_id,
                "revision": 0,
                "type": "auth",
                "payload": {"token": "test-token-secret"},
            }
        )
        ack = ws.receive_json()
        assert ack["type"] == "hello.ack"
        assert ack["reply_to"] == request_id
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "health.get",
                "payload": {},
            }
        )
        health = ws.receive_json()
        assert health["type"] == "health.state"
        assert health["payload"]["providers"] == PROVIDER_STATUS


def test_ws_presentation_set(ctx: CoreContext) -> None:
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "auth",
                "payload": {"token": "test-token-secret"},
            }
        )
        assert ws.receive_json()["type"] == "hello.ack"
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "presentation.set",
                "payload": {"emotion": "thinking", "gaze": {"x": 0.2, "y": -0.1}},
            }
        )
        st = ws.receive_json()
        assert st["type"] == "presentation.state"
        assert st["payload"]["emotion"] == "thinking"
        assert abs(st["payload"]["gaze"]["x"] - 0.2) < 1e-6
        ws.send_json({"v": 1, "revision": 0, "type": "presentation.reset", "payload": {}})
        st = ws.receive_json()
        assert st["payload"]["emotion"] == "neutral"


def test_ws_url_token_rejected(ctx: CoreContext) -> None:
    """ADR-06: token must not authenticate via URL query string."""
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws?token=test-token-secret") as ws:
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "health.get",
                "payload": {},
            }
        )
        data = ws.receive_json()
        assert data["type"] == "error"
        assert data["payload"]["code"] == "unauthorized"


def test_http_health(ctx: CoreContext) -> None:
    client = TestClient(create_ipc_app(ctx))
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["db_ok"] is True
    assert body["providers"] == PROVIDER_STATUS
