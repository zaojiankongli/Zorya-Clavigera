from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest_asyncio
from starlette.testclient import TestClient

from sora.application.activity import ActivityStore
from sora.application.copresence import CoPresenceStore, JointAttentionStore
from sora.application.life import InitiativeStore
from sora.config import PROVIDER_STATUS
from sora.ipc import CoreContext, create_ipc_app
from sora.store import apply_migrations, create_engine, dispose_engine, health_probe


@pytest_asyncio.fixture
async def ctx(tmp_path: Path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)

    async def health() -> bool:
        return await health_probe(engine)

    yield CoreContext(
        token="test-token-secret",
        data_dir=str(tmp_path),
        health_fn=health,
        activity=ActivityStore(engine),
        joint_attention=JointAttentionStore(engine),
        copresence=CoPresenceStore(engine),
        initiatives=InitiativeStore(engine),
    )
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


def test_ws_shared_project_lifecycle_commands(ctx: CoreContext) -> None:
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
                "type": "project.create",
                "payload": {"title": "IPC 项目", "shared_goal": "完成一章"},
            }
        )
        created = ws.receive_json()
        assert created["type"] == "project.state"
        project = created["payload"]["project"]
        project_id = project["project_id"]
        assert project["shared_goal"] == "完成一章"

        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "project.append",
                "payload": {
                    "project_id": project_id,
                    "author": "companion",
                    "content": "未执行的完成",
                    "status": "completed",
                },
            }
        )
        rejected = ws.receive_json()
        assert rejected["type"] == "error"
        assert rejected["payload"]["code"] == "project_error"

        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "project.question.add",
                "payload": {"project_id": project_id, "question": "选哪条线？"},
            }
        )
        question_state = ws.receive_json()
        assert question_state["type"] == "project.state"
        assert len(question_state["payload"]["project"]["open_questions"]) == 1

        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "project.next_step.set",
                "payload": {
                    "project_id": project_id,
                    "text": "等待用户选择",
                    "status": "waiting",
                    "waiting_on": "user",
                },
            }
        )
        next_state = ws.receive_json()
        assert next_state["type"] == "project.state"
        assert next_state["payload"]["project"]["next_step"]["waiting_on"] == "user"


def test_ws_initiative_arbitrate_and_decide(ctx: CoreContext) -> None:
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

        # The shell asks whether the proposed candidate may surface now: the
        # arbiter answers through the typed gate and records the surfacing.
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "initiative.arbitrate",
                "payload": {"candidate_id": "missing"},
            }
        )
        missing = ws.receive_json()
        assert missing["type"] == "initiative.state"
        assert missing["payload"]["allowed"] is False
        assert missing["payload"]["reason"] == "state"

        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "initiative.list",
                "payload": {},
            }
        )
        listed = ws.receive_json()
        assert listed["type"] == "initiative.state"
        assert listed["payload"]["candidates"] == []


def test_ws_copresence_start_end_and_focus_gate(ctx: CoreContext) -> None:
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
                "type": "copresence.start",
                "payload": {"mode": "focus", "declared_activity": "各自写稿"},
            }
        )
        started = ws.receive_json()
        assert started["type"] == "copresence.state"
        assert started["payload"]["session"]["mode"] == "focus"
        assert started["payload"]["session"]["status"] == "active"

        ws.send_json({"v": 1, "revision": 0, "type": "copresence.status", "payload": {}})
        active = ws.receive_json()
        assert active["payload"]["session"]["declared_activity"] == "各自写稿"

        ws.send_json(
            {"v": 1, "revision": 0, "type": "copresence.end", "payload": {"reason": "user_exit"}}
        )
        ended = ws.receive_json()
        assert ended["payload"]["ended"] is True

        ws.send_json({"v": 1, "revision": 0, "type": "copresence.status", "payload": {}})
        cleared = ws.receive_json()
        assert cleared["payload"]["session"] is None

        ws.send_json(
            {"v": 1, "revision": 0, "type": "copresence.start", "payload": {"mode": "party"}}
        )
        bad = ws.receive_json()
        assert bad["type"] == "error"
        assert bad["payload"]["code"] == "copresence_error"
