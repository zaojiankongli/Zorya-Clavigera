"""一条坏帧不能拖垮整条连接：非 JSON 帧与 schema 不合法的帧都要回 bad_request 并继续读。"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from sora.ipc import CoreContext, create_ipc_app
from sora.store import apply_migrations, create_engine, dispose_engine

TOKEN = "bad-frame-token"


@pytest.fixture
async def context(tmp_path: Path):
    engine = await create_engine(tmp_path / "bad-frame.db")
    await apply_migrations(engine)
    ctx = CoreContext(
        token=TOKEN, data_dir=str(tmp_path), health_fn=lambda: {"status": "ok"}
    )
    yield ctx
    await dispose_engine(engine)


def _client(ctx: CoreContext) -> TestClient:
    return TestClient(create_ipc_app(ctx))


def _auth(ws: Any) -> None:
    ws.send_json({"v": 1, "revision": 0, "type": "auth", "payload": {"token": TOKEN}})
    assert ws.receive_json()["type"] == "hello.ack"


def test_a_non_json_frame_answers_bad_request_and_keeps_the_socket(context) -> None:
    """`receive_json` 在非 JSON 帧上抛解码错误：不接住就等于一条坏消息关掉连接。"""

    client = _client(context)
    with client.websocket_connect("/ws") as ws:
        _auth(ws)
        ws.send_text("这不是 JSON")
        first = ws.receive_json()
        assert first["type"] == "error"
        assert first["payload"]["code"] == "bad_request"
        # 连接还活着：第二条坏帧照样得到应答，说明读循环没有退出。
        ws.send_text("{ broken again")
        second = ws.receive_json()
        assert second["payload"]["code"] == "bad_request"
        # 分派也还活着：一条普通命令照常得到它的应答。
        ws.send_json({"v": 1, "revision": 0, "type": "presentation.get", "payload": {}})
        third = ws.receive_json()
        assert third["type"] == "presentation.state"


def test_a_schema_invalid_frame_answers_bad_request_and_keeps_the_socket(context) -> None:
    """合法 JSON、字段不全：与坏帧同样处理，连接不关。"""

    client = _client(context)
    with client.websocket_connect("/ws") as ws:
        _auth(ws)
        ws.send_json(
            {"v": 1, "revision": 0, "type": "presentation.get", "payload": "not-an-object"}
        )
        reply = ws.receive_json()
        assert reply["type"] == "error"
        assert reply["payload"]["code"] == "bad_request"
        # 连接仍然可用
        ws.send_json({"v": 1, "revision": 0, "type": "presentation.get", "payload": {}})
        assert ws.receive_json()["type"] == "presentation.state"

def test_an_unreadable_handshake_frame_is_logged_before_closing(context, caplog) -> None:
    """未认证的坏首帧会关掉连接：关之前要留一条日志，否则「刚连上就断」查不到原因。"""

    from starlette.websockets import WebSocketDisconnect

    client = _client(context)
    with caplog.at_level(logging.WARNING):
        with client.websocket_connect("/ws") as ws:
            ws.send_text("not json at all")
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()
    assert "handshake frame unreadable" in caplog.text
