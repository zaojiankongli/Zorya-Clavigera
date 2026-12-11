from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text
from starlette.testclient import TestClient
from websockets.asyncio.client import connect

from sora.application.conversation import ConversationStore
from sora.capability.tools import ToolRuntime
from sora.cognition.store import CognitionStore
from sora.gateway import GatewayConfig, LocalChannelGateway
from sora.gateway.config import (
    MAX_BODY_BYTES,
    Attachment,
    Binding,
    IncomingMessage,
    disabled_status,
)
from sora.gateway.http import create_gateway_app
from sora.gateway.service import request_digest
from sora.gateway.store import GatewayStore, route_key
from sora.ipc import CoreContext, create_ipc_app
from sora.ipc.server import handle_command
from sora.ports.model import ModelChunk
from sora.presence.companion_life import CompanionLifeStore
from sora.presence.reply_pacing import ReplyPacing
from sora.protocol import Envelope
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine


def test_onebot_group_route_is_per_group_and_namespaced() -> None:
    """一个群一个路由；群号与 QQ 号数值相同也不相撞；私聊路由保持旧公式。"""

    def msg(sender: str, conversation: str) -> IncomingMessage:
        return IncomingMessage(
            channel="onebot",
            sender_id=sender,
            conversation_key=conversation,
            message_id="m1",
            text="你好",
        )

    alice = msg("11111", "10001")
    bob = msg("22222", "10001")
    private = msg("10001", "10001")

    assert route_key(alice, "bot-a") == route_key(bob, "bot-a")
    assert route_key(private, "bot-a") != route_key(alice, "bot-a")
    # 私聊仍走原公式：[channel, account, sender_id, conversation_key]。
    import hashlib
    import json

    old = hashlib.sha256(
        json.dumps(["onebot", "bot-a", "10001", "10001"], ensure_ascii=True).encode("ascii")
    ).hexdigest()
    assert route_key(private, "bot-a") == old

TOKEN = "gateway-test-secret-32-characters-long"
SHELL_TOKEN = "desktop-session-only"
BINDINGS = (
    Binding(channel="qq", account_id="bot-a", sender_id="owner"),
    Binding(channel="qq", account_id="bot-b", sender_id="owner"),
    Binding(channel="wechat", account_id="bot-a", sender_id="owner"),
    Binding(channel="custom", account_id="bot-a", sender_id="owner"),
    Binding(channel="qq", account_id="bot-a", sender_id="owner-other-id"),
)
HEADERS = {"Authorization": f"Bearer {TOKEN}", "X-Sora-Account-ID": "bot-a"}


def envelope(**changes):
    return {
        "channel": "qq",
        "sender_id": "owner",
        "conversation_key": "direct",
        "message_id": "message-1",
        "text": "hello",
        **changes,
    }


class EchoModel:
    profile_id = "gateway-contract-test"
    supports_tools = False

    def __init__(self):
        self.calls = []
        self.ready = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.failure = False
        self.reply = None

    async def stream(self, **kwargs):
        self.calls.append(kwargs)
        self.ready.set()
        yield ModelChunk(text="partial:")
        await self.release.wait()
        if self.failure:
            raise RuntimeError("provider credential PRIVATE_API_KEY SQL data path")
        yield ModelChunk(text=self.reply or kwargs["user_text"], done=True)


@pytest_asyncio.fixture
async def setup(tmp_path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    cognition = CognitionStore(engine)
    model = EchoModel()

    async def health():
        return True

    ctx = CoreContext(
        token=SHELL_TOKEN,
        data_dir=str(tmp_path),
        health_fn=health,
        conversations=store,
        cognition=cognition,
    )
    runs = RunController(store, model, ctx.emit, cognition=cognition)
    ctx.runs = runs
    config = GatewayConfig(
        enabled=True,
        token=TOKEN,
        bindings=BINDINGS,
        port=0,
        timeout_s=5,
        response_wait_s=2,
    )
    gateway = LocalChannelGateway(ctx, engine, config)
    ctx.gateway = gateway
    await gateway.start()
    assert gateway.state == "listening"
    transport = httpx.ASGITransport(app=create_gateway_app(gateway), client=("127.0.0.1", 34567))
    async with httpx.AsyncClient(
        transport=transport, base_url="http://127.0.0.1", headers=HEADERS
    ) as client:
        yield SimpleNamespace(
            engine=engine,
            store=store,
            cognition=cognition,
            model=model,
            ctx=ctx,
            runs=runs,
            config=config,
            gateway=gateway,
            client=client,
        )
    await gateway.close()
    for rid in list(runs._active):
        await runs.cancel(rid)
    await dispose_engine(engine)


async def _wait_row_status(store, route: str, message_id: str, status: str) -> dict:
    """Poll one claim row until it reaches *status* (bounded, fast ticks)."""
    for _ in range(600):
        row = await store.get(route, message_id)
        if row is not None and row["status"] == status:
            return row
        await asyncio.sleep(0.01)
    raise AssertionError(f"claim row {message_id} never reached {status}")


def env(**changes):
    return {
        "SORA_GATEWAY_ENABLED": "1",
        "SORA_GATEWAY_TOKEN": TOKEN,
        "SORA_GATEWAY_ALLOWLIST": json.dumps([b.model_dump() for b in BINDINGS]),
        **changes,
    }


def test_configuration_is_opt_in_and_redacted():
    assert GatewayConfig.from_env(shell_token=SHELL_TOKEN, environ={}) == GatewayConfig()
    assert (
        GatewayConfig.from_env(shell_token=SHELL_TOKEN, environ=env(SORA_GATEWAY_ENABLED="0"))
        == GatewayConfig()
    )
    configured = GatewayConfig.from_env(shell_token=SHELL_TOKEN, environ=env())
    assert configured.enabled and configured.error is None
    assert configured.port == 18791 and configured.timeout_s == 60
    assert TOKEN not in repr(configured)


@pytest.mark.parametrize(
    "change,code",
    [
        ({"SORA_GATEWAY_ENABLED": "true"}, "invalid_enabled"),
        ({"SORA_GATEWAY_TOKEN": "short"}, "invalid_token"),
        ({"SORA_GATEWAY_TOKEN": "x" * 32 + "\n"}, "invalid_token"),
        ({"SORA_GATEWAY_ALLOWLIST": "[]"}, "invalid_allowlist"),
        ({"SORA_GATEWAY_ALLOWLIST": "{}"}, "invalid_allowlist"),
        ({"SORA_GATEWAY_ALLOWLIST": "[not-json]"}, "invalid_allowlist"),
        (
            {"SORA_GATEWAY_ALLOWLIST": '[{"channel":"qq","account_id":"*","sender_id":"a"}]'},
            "invalid_allowlist",
        ),
        ({"SORA_GATEWAY_ALLOWLIST": '[{"channel":"qq","sender_id":"a"}]'}, "invalid_allowlist"),
        ({"SORA_GATEWAY_TIMEOUT_S": "121"}, "invalid_limits"),
        ({"SORA_GATEWAY_PORT": "-1"}, "invalid_limits"),
    ],
)
def test_invalid_configuration_fails_closed(change, code):
    config = GatewayConfig.from_env(shell_token=SHELL_TOKEN, environ=env(**change))
    assert config.error == code and not config.token


def test_shell_token_cannot_be_shared():
    assert GatewayConfig.from_env(shell_token=TOKEN, environ=env()).error == "shared_shell_token"


async def test_zero_config_opens_no_socket_or_schema(setup):
    s = setup
    async with s.engine.begin() as conn:
        await conn.execute(text("DROP TABLE gateway_requests"))
        await conn.execute(text("DROP TABLE gateway_routes"))
    gateway = LocalChannelGateway(s.ctx, s.engine, GatewayConfig())
    await gateway.start()
    assert gateway.status() == disabled_status()
    assert gateway._socket is None
    async with s.engine.connect() as conn:
        assert (
            await conn.scalar(
                text("SELECT count(*) FROM sqlite_master WHERE name LIKE 'gateway_%'")
            )
            == 0
        )


async def test_loopback_listener_and_no_admin_routes(setup):
    s = setup
    assert s.gateway._socket.getsockname()[0] == "127.0.0.1"
    url = s.gateway.status()["endpoint"]
    async with httpx.AsyncClient(trust_env=False, headers=HEADERS) as client:
        reply = await client.post(url, json=envelope())
        assert reply.status_code == 200
        assert reply.json()["reply_text"] == "partial:hello"
        for path in ("/ws", "/health", "/openapi.json", "/onboarding", "/gateway.status"):
            assert (await client.get(url.replace("/v1/messages", path))).status_code == 404
    assert (
        await s.client.post("/v1/messages", json=envelope(type="memory.forget"))
    ).status_code == 422


async def test_port_conflict_reports_unavailable(setup):
    s = setup
    config = replace(s.config, port=s.gateway.port)
    gateway = LocalChannelGateway(s.ctx, s.engine, config)
    await gateway.start()
    assert gateway.status()["state"] == "unavailable"
    assert gateway.status()["error"] == "bind_failed"
    assert gateway.status()["endpoint"] is None
    await gateway.close()


@pytest.mark.parametrize(
    "headers",
    [
        {"Authorization": ""},
        {"Authorization": f"Bearer {SHELL_TOKEN}"},
        {"Authorization": "Bearer wrong"},
    ],
)
async def test_authentication_precedes_payload_processing(setup, headers):
    result = await setup.client.post("/v1/messages", content=b"bad-json", headers=headers)
    assert result.status_code == 401
    assert result.json()["error"]["code"] == "unauthorized"
    assert setup.model.calls == []


@pytest.mark.parametrize(
    "payload,headers",
    [
        (envelope(sender_id="other-person"), {}),
        (envelope(), {"X-Sora-Account-ID": "unknown-account"}),
        (envelope(), {"X-Sora-Account-ID": ""}),
        (envelope(), {"Origin": "http://localhost"}),
        (envelope(), {"Host": "untrusted.example"}),
    ],
)
async def test_unallowed_bindings_and_browser_requests_rejected(setup, payload, headers):
    response = await setup.client.post("/v1/messages", json=payload, headers=headers)
    assert response.status_code == 403
    assert setup.model.calls == []




@pytest.mark.parametrize(
    "kwargs,code,expected_status",
    [
        ({"headers": {"Content-Type": "text/plain"}}, "json_required", 415),
        ({"headers": {"Content-Encoding": "gzip"}}, "encoding_not_supported", 415),
        ({"params": {"x": "1"}}, "query_not_supported", 400),
    ],
)
async def test_request_shape_refusals_are_named(setup, kwargs, code, expected_status):
    """请求形状的拒绝要各自有名字：形状不对时一次模型都不该被调用。"""

    response = await setup.client.post("/v1/messages", json=envelope(), **kwargs)
    assert response.status_code == expected_status
    assert response.json()["error"]["code"] == code
    assert setup.model.calls == []


async def test_a_body_over_the_ceiling_is_refused_before_parsing(setup):
    """声明的长度超过上限就地 413，不进解析、不碰模型。"""

    from sora.gateway.config import MAX_BODY_BYTES

    response = await setup.client.post(
        "/v1/messages",
        content=b"x" * (MAX_BODY_BYTES + 1),
        headers={**HEADERS, "Content-Type": "application/json"},
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "body_too_large"
    assert setup.model.calls == []


async def test_remote_peer_cannot_spoof_loopback_with_forwarded_header(setup):
    transport = httpx.ASGITransport(
        app=create_gateway_app(setup.gateway), client=("192.0.2.10", 54321)
    )
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        response = await client.post(
            "/v1/messages",
            json=envelope(),
            headers={**HEADERS, "X-Forwarded-For": "127.0.0.1"},
        )
    assert response.status_code == 403


@pytest.mark.parametrize(
    "changes",
    [
        {"text": ""},
        {"text": " \n"},
        {"text": "x" * 4097},
        {"text": 1},
        {"text": "\x00"},
        {"sender_id": "x" * 129},
        {"conversation_key": "\n"},
        {"message_id": ""},
        {"channel": "telegram"},
        {"token": "secret"},
    ],
)
async def test_envelope_limits_and_sanitized_validation(setup, changes):
    response = await setup.client.post("/v1/messages", json=envelope(**changes))
    assert response.status_code == 422
    assert response.json() == {"status": "rejected", "error": {"code": "invalid_envelope"}}


async def test_wire_limits_query_and_content_type(setup):
    s = setup
    assert (await s.client.post("/v1/messages?token=private", json=envelope())).status_code == 400
    assert (await s.client.post("/v1/messages", content="{}")).status_code == 415
    headers = {"Content-Type": "application/json"}
    assert (
        await s.client.post("/v1/messages", content="x" * (MAX_BODY_BYTES + 1), headers=headers)
    ).status_code == 413

    async def chunks():
        yield b"x" * 20000
        yield b"y" * 20000

    assert (
        await s.client.post("/v1/messages", content=chunks(), headers=headers)
    ).status_code == 413
    assert (
        await s.client.post("/v1/messages", content=b'{"text":"\\ud800"}', headers=headers)
    ).status_code == 422
    assert (
        await s.client.post("/v1/messages", content=b"not-json", headers=headers)
    ).status_code == 400


async def test_reply_scoped_to_request_and_core_memory_path(setup):
    s = setup
    desktop = await s.store.create_conversation()
    await s.store.insert_message(
        conversation_id=desktop, role="assistant", content="PRIVATE_DESKTOP_REPLY"
    )
    payload = envelope(text="\u6211\u559c\u6b22\u5496\u5561\u3002")
    response = await s.client.post("/v1/messages", json=payload)
    assert response.status_code == 200
    assert response.json() == {
        **{k: v for k, v in payload.items() if k != "text"},
        "status": "completed",
        "duplicate": False,
        "reply_text": "partial:" + payload["text"],
        # 单条回复：气泡列表恰好一条，newline 连起来与 reply_text 相同。
        "reply_bubbles": ["partial:" + payload["text"]],
    }
    row = await s.gateway.store.get(route_key(IncomingMessage(**payload), "bot-a"), "message-1")
    assert row["conversation_id"] != desktop
    hits = await s.cognition.search_active("\u5496\u5561")
    assert hits
    source = (await s.cognition.explain(hits[0].id))["sources"][0]
    assert source["conversation_id"] == row["conversation_id"]
    async with s.engine.connect() as conn:
        assert (
            await conn.scalar(
                text("SELECT run_id FROM evidence_events WHERE id = :eid"), {"eid": source["id"]}
            )
            == row["run_id"]
        )
    assert "PRIVATE_DESKTOP_REPLY" not in json.dumps(s.model.calls)
    assert "PRIVATE_DESKTOP_REPLY" not in response.text


async def test_a_burst_turn_returns_every_bubble_in_order(setup):
    """A split reply ships as an ORDERED bubble list, not just its first line.

    The bridge sends each entry as its own platform message; newline-joining
    them gives back exactly the whole turn text (newline-joined equals
    ``reply_text``); the order is her speaking order.
    """
    s = setup
    s.model.reply = "\u4e00\n\u00a7\n\u4e8c\n\u00a7\n\u4e09"
    # 分条节拍会把一次 run 拉长几秒：回执等待相应放宽。
    s.gateway.config = replace(s.config, response_wait_s=8)
    payload = envelope(text="\u5206\u6761\u770b\u770b")
    response = await s.client.post("/v1/messages", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["reply_bubbles"] == ["partial:\u4e00", "\u4e8c", "\u4e09"]
    assert body["reply_text"] == "partial:\u4e00\n\u4e8c\n\u4e09"


async def test_stable_mapping_and_independent_dedupe_scopes(setup):
    s = setup
    first = envelope()
    await s.client.post("/v1/messages", json=first)
    replay = await s.client.post("/v1/messages", json=first)
    assert replay.json()["duplicate"] is True and len(s.model.calls) == 1
    conflict = await s.client.post("/v1/messages", json=envelope(text="changed"))
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"
    for payload, account in [
        (envelope(channel="wechat"), "bot-a"),
        (envelope(channel="custom"), "bot-a"),
        (envelope(conversation_key="second-thread"), "bot-a"),
        (envelope(sender_id="owner-other-id"), "bot-a"),
        (envelope(), "bot-b"),
    ]:
        result = await s.client.post(
            "/v1/messages", json=payload, headers={"X-Sora-Account-ID": account}
        )
        assert result.status_code == 200 and not result.json()["duplicate"]
    assert len(s.model.calls) == 6
    followup = await s.client.post(
        "/v1/messages", json=envelope(message_id="message-2", text="next")
    )
    assert followup.status_code == 200
    assert {m["content"] for m in s.model.calls[-1]["history"]} == {"hello", "partial:hello"}
    async with s.engine.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM gateway_routes")) == 6


async def test_concurrent_duplicates_and_backpressure(setup):
    s = setup
    s.model.release.clear()
    s.gateway.config = replace(s.config, response_wait_s=0.05, max_inflight=1)
    first = asyncio.create_task(s.client.post("/v1/messages", json=envelope()))
    await asyncio.wait_for(s.model.ready.wait(), 3)
    duplicate = await s.client.post("/v1/messages", json=envelope())
    assert duplicate.status_code == 202 and duplicate.json()["duplicate"] is True
    assert duplicate.headers["retry-after"] == "1"
    assert "reply_text" not in duplicate.json()
    # The bottom line (2026-11-17): a second message on a route whose turn is
    # still running is accepted and kept -- a deferred claim row and a 202,
    # answered by the gateway itself once that turn settles, in arrival order.
    busy = await s.client.post("/v1/messages", json=envelope(message_id="next", text="next"))
    assert busy.status_code == 202
    assert busy.json()["status"] == "pending"
    assert "reply_text" not in busy.json()
    row = await s.gateway.store.get(
        route_key(IncomingMessage(**envelope(message_id="next", text="next")), "bot-a"), "next"
    )
    assert row["status"] == "deferred"
    assert len(s.model.calls) == 1
    # The global cap still refuses a brand-new conversation while saturated.
    full = await s.client.post("/v1/messages", json=envelope(conversation_key="other"))
    assert full.status_code == 429 and full.json()["error"]["code"] == "gateway_busy"
    assert (await first).status_code == 202
    s.model.release.set()
    s.gateway.config = s.config
    await _wait_row_status(
        s.gateway.store,
        route_key(IncomingMessage(**envelope()), "bot-a"),
        "message-1",
        "completed",
    )
    complete = await s.client.post("/v1/messages", json=envelope())
    assert complete.status_code == 200
    assert complete.json()["duplicate"] is True
    # The gateway handed the parked message to its own turn once the route freed;
    # the second answer arrives only now.
    await _wait_row_status(
        s.gateway.store,
        route_key(IncomingMessage(**envelope(message_id="next", text="next")), "bot-a"),
        "next",
        "completed",
    )
    answer = await s.client.post("/v1/messages", json=envelope(message_id="next", text="next"))
    assert answer.status_code == 200
    assert answer.json()["reply_text"] == "partial:next"
    texts = [call["user_text"] for call in s.model.calls]
    assert texts == ["hello", "next"]


async def test_a_parked_request_redispatches_on_resubmission(setup):
    s = setup
    s.model.release.clear()
    s.gateway.config = replace(s.config, response_wait_s=0.05)
    first = asyncio.create_task(s.client.post("/v1/messages", json=envelope()))
    await asyncio.wait_for(s.model.ready.wait(), 3)
    assert (await first).status_code == 202
    second_envelope = envelope(message_id="second", text="second")
    identity = route_key(IncomingMessage(**second_envelope), "bot-a")
    parked = await s.client.post("/v1/messages", json=second_envelope)
    assert parked.status_code == 202 and parked.json()["status"] == "pending"
    # The in-memory waiter table dies with the process; the deferred claim row
    # survives. Losing it here (restart, eviction) must not lose the message:
    # while the route is still busy the resubmission answers "not yet" again...
    s.gateway._parked_waiters.clear()
    resubmitted = await s.client.post("/v1/messages", json=second_envelope)
    assert resubmitted.status_code == 202
    assert (await s.gateway.store.get(identity, "second"))["status"] == "deferred"
    assert (identity, "second") not in s.gateway._jobs
    # ...and once the route frees, the same resubmission dispatches it itself.
    s.model.release.set()
    first_route = route_key(IncomingMessage(**envelope()), "bot-a")
    for _ in range(600):
        if (first_route, "message-1") not in s.gateway._jobs:
            break
        await asyncio.sleep(0.01)
    else:
        raise AssertionError("the first turn never left the gateway")
    recovered = await s.client.post("/v1/messages", json=second_envelope)
    # The tiny response wait may read the row a heartbeat past reactivation:
    # a still-running turn is "not answered yet", never a refusal. A route that
    # has already drained answers the resubmission itself, so 200 is the same
    # recovery observed one step later.
    assert recovered.status_code in {200, 202}
    if recovered.status_code == 202:
        assert recovered.json()["status"] in {"pending", "running"}
        assert (identity, "second") in s.gateway._jobs
    else:
        assert recovered.json()["reply_text"] == "partial:second"
    assert (await s.gateway.store.get(identity, "second"))["status"] != "deferred"
    s.gateway.config = s.config
    settled = await s.client.post("/v1/messages", json=envelope(message_id="second", text="second"))
    assert settled.status_code == 200
    assert settled.json()["reply_text"] == "partial:second"
    texts = [call["user_text"] for call in s.model.calls]
    assert texts == ["hello", "second"]


async def test_cancel_is_scoped_terminal_and_never_returns_partial(setup):
    s = setup
    s.model.release.clear()
    pending = asyncio.create_task(s.client.post("/v1/messages", json=envelope()))
    await asyncio.wait_for(s.model.ready.wait(), 3)
    key = {k: v for k, v in envelope().items() if k != "text"}
    other = await s.client.post("/v1/messages/cancel", json={**key, "conversation_key": "other"})
    assert other.status_code == 404
    cancelled = await s.client.post("/v1/messages/cancel", json=key)
    assert cancelled.status_code == 409 and cancelled.json()["status"] == "cancelled"
    assert "reply_text" not in cancelled.json()
    assert (await pending).json()["status"] == "cancelled"
    retry = await s.client.post("/v1/messages", json=envelope())
    assert retry.json()["status"] == "cancelled" and len(s.model.calls) == 1
    row = await s.gateway.store.get(route_key(IncomingMessage(**envelope()), "bot-a"), "message-1")
    assert (await s.store.get_run(row["run_id"])).status == "cancelled"


async def test_client_disconnect_does_not_cancel_owned_job(setup):
    s = setup
    s.model.release.clear()
    request = asyncio.create_task(s.client.post("/v1/messages", json=envelope()))
    await asyncio.wait_for(s.model.ready.wait(), 3)
    request.cancel()
    with pytest.raises(asyncio.CancelledError):
        await request
    assert s.gateway.status()["inflight"] == 1
    s.model.release.set()
    retried = await s.client.post("/v1/messages", json=envelope())
    assert retried.status_code == 200 and retried.json()["duplicate"] is True
    assert len(s.model.calls) == 1


async def test_timeout_cancels_exact_run_and_does_not_retry(setup):
    s = setup
    s.gateway.config = replace(s.config, timeout_s=0.3)
    s.model.release.clear()
    response = await s.client.post("/v1/messages", json=envelope())
    assert response.status_code == 504 and response.json()["status"] == "timed_out"
    assert "reply_text" not in response.json()
    row = await s.gateway.store.get(route_key(IncomingMessage(**envelope()), "bot-a"), "message-1")
    assert (await s.store.get_run(row["run_id"])).status == "cancelled"
    assert (await s.client.post("/v1/messages", json=envelope())).status_code == 504
    assert len(s.model.calls) == 1


async def test_dispatch_deadline_is_interrupted_without_guessing_latest_run(setup):
    s = setup
    s.gateway.config = replace(s.config, timeout_s=0.05)
    await s.runs._memory_lock.acquire()
    try:
        response = await s.client.post("/v1/messages", json=envelope())
        assert response.status_code == 409 and response.json()["status"] == "interrupted"
        assert s.gateway.status()["inflight"] == 0
        assert s.model.calls == []
    finally:
        s.runs._memory_lock.release()
    assert (await s.client.post("/v1/messages", json=envelope())).json()["duplicate"] is True
    assert s.model.calls == []


async def test_failed_run_details_are_sanitized(setup):
    s = setup
    s.model.failure = True
    response = await s.client.post("/v1/messages", json=envelope())
    assert response.status_code == 502 and response.json()["status"] == "failed"
    assert response.json()["error"] == {"code": "run_failed"}
    assert "PRIVATE_API_KEY" not in response.text and "reply_text" not in response.json()


async def test_existing_model_transport_diagnostics_are_not_forwarded(setup):
    s = setup
    s.model.profile_id = "openai-compatible-default"
    s.model.reply = "\uff08\u6a21\u578b\u7f51\u5173\u9519\u8bef 401\uff09PRIVATE_API_KEY"
    result = await s.client.post("/v1/messages", json=envelope())
    assert result.status_code == 502 and "PRIVATE_API_KEY" not in result.text


async def test_reply_length_bound_and_forget_invalidates_replay(setup):
    s = setup
    s.model.reply = "x" * 16385
    large = await s.client.post("/v1/messages", json=envelope())
    assert large.status_code == 502 and large.json()["error"]["code"] == "reply_too_large"
    s.model.reply = None
    message = envelope(message_id="memory", text="\u6211\u559c\u6b22\u5496\u5561\u3002")
    assert (await s.client.post("/v1/messages", json=message)).status_code == 200
    aid = (await s.cognition.search_active("\u5496\u5561"))[0].id
    assert await s.runs.forget_memory(aid)
    replay = await s.client.post("/v1/messages", json=message)
    assert replay.status_code == 410 and replay.json()["error"]["code"] == "reply_unavailable"
    assert "reply_text" not in replay.json() and len(s.model.calls) == 2


async def test_restart_preserves_mapping_dedupe_and_interrupted_claims(setup):
    s = setup
    result = await s.client.post("/v1/messages", json=envelope())
    key = IncomingMessage(**envelope())
    route = route_key(key, "bot-a")
    row = await s.gateway.store.get(route, key.message_id)
    # A process may stop after Core commits completion but before gateway settlement.
    await s.gateway.store.finish(route, key.message_id, "running")
    # 植入的摘要用与 submit 同一公式（request_digest）：「interrupted」语义
    # 是同一消息的中断重推，摘要不同会走 idempotency_conflict 而不是这里
    # 要钉的恢复路径。
    await s.gateway.store.claim(
        route,
        "interrupted",
        request_digest(IncomingMessage(**envelope(message_id="interrupted"))),
        row["conversation_id"],
    )
    await s.gateway.close()
    await s.store.recover_incomplete_after_restart()
    replacement = LocalChannelGateway(s.ctx, s.engine, s.config)
    await replacement.start()
    try:
        transport = httpx.ASGITransport(
            app=create_gateway_app(replacement), client=("127.0.0.1", 34567)
        )
        async with httpx.AsyncClient(
            transport=transport, base_url="http://127.0.0.1", headers=HEADERS
        ) as client:
            replay = await client.post("/v1/messages", json=envelope())
            assert replay.status_code == 200
            assert replay.json()["reply_text"] == result.json()["reply_text"]
            assert replay.json()["duplicate"] is True and len(s.model.calls) == 1
            interrupted = await client.post("/v1/messages", json=envelope(message_id="interrupted"))
            assert interrupted.status_code == 409 and interrupted.json()["status"] == "interrupted"
            followup = await client.post("/v1/messages", json=envelope(message_id="next"))
            assert followup.status_code == 200
            next_row = await replacement.store.get(route, "next")
            assert next_row["conversation_id"] == row["conversation_id"]
    finally:
        await replacement.close()


def test_desktop_gateway_status_is_authenticated_and_secret_free():
    async def health():
        return True

    ctx = CoreContext(token=SHELL_TOKEN, data_dir="private-data", health_fn=health)
    config = GatewayConfig.from_env(shell_token=SHELL_TOKEN, environ=env())
    gateway = LocalChannelGateway(ctx, None, config)
    ctx.gateway = gateway
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"v": 1, "type": "gateway.status", "payload": {}})
        assert ws.receive_json()["payload"]["code"] == "unauthorized"
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"v": 1, "type": "auth", "payload": {"token": TOKEN}})
        assert ws.receive_json()["payload"]["code"] == "unauthorized"
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"v": 1, "type": "auth", "payload": {"token": SHELL_TOKEN}})
        assert ws.receive_json()["type"] == "hello.ack"
        request_id = str(uuid4())
        ws.send_json({"v": 1, "id": request_id, "type": "gateway.status", "payload": {}})
        response = ws.receive_json()
        assert response["reply_to"] == request_id
        assert response["type"] == "gateway.state"
        assert set(response["payload"]) == set(disabled_status())
        assert response["payload"]["platforms"] == ["custom", "qq", "wechat"]
        serialized = json.dumps(response)
        for secret in (TOKEN, SHELL_TOKEN, "bot-a", "owner", "private-data"):
            assert secret not in serialized


async def test_shutdown_cancels_gateway_jobs_and_closes_socket(setup):
    s = setup
    s.model.release.clear()
    pending = asyncio.create_task(s.client.post("/v1/messages", json=envelope()))
    await asyncio.wait_for(s.model.ready.wait(), 3)
    port = s.gateway.port
    await s.gateway.close()
    assert (await pending).json()["status"] == "interrupted"
    assert s.gateway.status()["state"] == "stopped" and not s.gateway._jobs
    with socket.socket() as sock:
        assert sock.connect_ex(("127.0.0.1", port)) != 0


async def test_desktop_implicit_snapshot_excludes_gateway_even_when_disabled(setup):
    s = setup
    await s.client.post("/v1/messages", json=envelope())
    empty = await handle_command(s.ctx, Envelope(type="core.snapshot", payload={}))
    assert empty.payload["conversation_id"] is None and empty.payload["messages"] == []
    desktop = await s.store.create_conversation()
    await s.store.insert_message(conversation_id=desktop, role="assistant", content="desktop")
    # Fill the newest five slots with external conversations, exercising SQL filtering.
    for index in range(6):
        await s.client.post("/v1/messages", json=envelope(conversation_key=f"remote-{index}"))
    for gateway in (s.gateway, LocalChannelGateway(s.ctx, s.engine, GatewayConfig())):
        s.ctx.gateway = gateway
        response = await handle_command(s.ctx, Envelope(type="core.snapshot", payload={}))
        assert response.payload["conversation_id"] == desktop
        assert [c["id"] for c in response.payload["conversations"]] == [desktop]

        assert [m["content"] for m in response.payload["messages"]] == ["desktop"]
    row = await s.gateway.store.get(route_key(IncomingMessage(**envelope()), "bot-a"), "message-1")
    explicit = await handle_command(
        s.ctx, Envelope(type="core.snapshot", payload={"conversation_id": row["conversation_id"]})
    )
    assert explicit.payload["conversation_id"] == row["conversation_id"]


def test_a_group_turn_carries_its_group_memory_scope() -> None:
    from sora.gateway.config import GROUP_CHATTER_MARKER
    from sora.gateway.service import _new_job

    message = IncomingMessage(**envelope())
    group_job = _new_job(message, "route", "cid", turn_origin=GROUP_CHATTER_MARKER)
    assert group_job.memory_scope == f"group:{message.conversation_key}"
    assert _new_job(message, "route", "cid").memory_scope == "private"
    explicit = _new_job(
        message,
        "route",
        "cid",
        memory_scope=f"group:{message.conversation_key}",
    )
    assert explicit.memory_scope == f"group:{message.conversation_key}"


async def test_approval_and_url_events_are_desktop_only(setup, tmp_path):
    s = setup
    events = []

    async def record(kind, payload, seq=0):
        # `seq` is accepted and ignored: emitters now receive the broadcast
        # sequence, and this test is about the events themselves.
        events.append((kind, payload))

    class ApprovalModel:
        profile_id = "gateway-tools-test"
        supports_tools = True

        async def stream(self, **kwargs):
            yield ModelChunk(
                text="",
                tool_call={
                    "id": "call-1",
                    "name": "open_link",
                    "arguments": {"url": "https://example.invalid/gateway-contract"},
                },
            )

    s.ctx.add_emitter(record)
    tools = ToolRuntime(s.store, s.ctx.emit, data_dir=tmp_path)
    s.ctx.tools = tools
    s.ctx.runs = RunController(s.store, ApprovalModel(), s.ctx.emit, tools=tools)
    response = await s.client.post("/v1/messages", json=envelope())
    assert response.status_code == 200
    assert set(response.json()) == {
        "channel",
        "sender_id",
        "conversation_key",
        "message_id",
        "status",
        "duplicate",
        "reply_text",
        # 分条回执（QQ 渠道拟人出站，2026-11-17）：单条回复是一条气泡的列表。
        "reply_bubbles",
    }
    assert "https://example.invalid" not in response.text
    proposals = [p for kind, p in events if kind == "tool.approval_required"]
    assert len(proposals) == 1
    assert not any(kind == "shell.open_url" for kind, _ in events)
    assert (await s.client.post("/tool.approve", json=proposals[0])).status_code == 404
    await handle_command(
        s.ctx, Envelope(type="tool.approve", payload={"operation_id": proposals[0]["operation_id"]})
    )
    assert any(kind == "shell.open_url" for kind, _ in events)
    replay = await s.client.post("/v1/messages", json=envelope())
    assert replay.json()["reply_text"] == response.json()["reply_text"]


async def test_concurrent_channels_return_only_their_own_reply(setup):
    s = setup
    s.model.release.clear()
    messages = [envelope(channel=channel, text=channel) for channel in ("qq", "wechat", "custom")]
    requests = [
        asyncio.create_task(s.client.post("/v1/messages", json=message)) for message in messages
    ]
    await asyncio.wait_for(s.model.ready.wait(), 3)
    desktop = await s.store.create_conversation()
    await s.store.insert_message(
        conversation_id=desktop, role="assistant", content="NEWEST_DESKTOP_REPLY"
    )
    s.model.release.set()
    responses = await asyncio.gather(*requests)
    for message, response in zip(messages, responses, strict=True):
        assert response.status_code == 200
        assert response.json()["reply_text"] == "partial:" + message["text"]


async def test_actual_core_startup_and_persistent_gateway_replay(tmp_path):
    process_env = {key: value for key, value in os.environ.items() if not key.startswith("SORA_")}
    process_env.update(
        env(
            SORA_GATEWAY_PORT="0",
            SORA_MODEL_PROFILE="offline-v1",
            SORA_VOICE_PROFILE="disabled",
            # Determinism, not a contract change: the product default
            # (SORA_PACING unset -> human) parks a message whenever her
            # schedule holds -- which is every night, so this test used to be
            # green at noon and a 409 at 03:00. The e2e launchers pin the same
            # instant mode for the same reason. The parking path itself is
            # covered, clock-independently, by
            # test_parked_message_is_accepted_deferred_not_interrupted and by
            # tests/test_reply_hold.py / tests/test_deferred_reply.py.
            SORA_PACING="off",
        )
    )
    first_reply = None
    for restart in range(2):
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "sora",
            "--data-dir",
            str(tmp_path / "data"),
            "--cache-dir",
            str(tmp_path / "cache"),
            "--log-dir",
            str(tmp_path / "logs"),
            "--token",
            SHELL_TOKEN,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=process_env,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        stderr = asyncio.create_task(proc.stderr.read())
        try:
            ready = (await asyncio.wait_for(proc.stdout.readline(), 20)).decode("utf-8")
            assert ready.startswith("SORA_CORE_READY")
            fields = dict(item.split("=", 1) for item in ready.split()[1:] if "=" in item)
            async with connect(f"ws://127.0.0.1:{fields['port']}/ws", proxy=None) as ws:
                await ws.send(
                    Envelope(type="auth", payload={"token": SHELL_TOKEN}).model_dump_json()
                )
                assert json.loads(await ws.recv())["type"] == "hello.ack"
                await ws.send(Envelope(type="gateway.status", payload={}).model_dump_json())
                state = json.loads(await ws.recv())["payload"]
                assert state["state"] == "listening" and state["enabled"]
                assert state["platforms"] == ["custom", "qq", "wechat"]
            async with httpx.AsyncClient(trust_env=False, headers=HEADERS) as client:
                accepted = await client.post(state["endpoint"], json=envelope())
                # A fresh claim is kept first (202) until its beat ends;
                # a re-pushed one after the restart replays the persisted
                # answer (200) -- either way the bridge keeps collecting.
                assert accepted.status_code in {200, 202}
                assert accepted.json()["duplicate"] is bool(restart)
                # The bare-text window (human-pacing §3.5): a kept message
                # is answered by re-submitting the same request.
                response = accepted
                for _ in range(600):
                    if response.status_code == 200:
                        break
                    await asyncio.sleep(0.05)
                    response = await client.post(
                        state["endpoint"], json=envelope(message_id="message-1")
                    )
            assert response.status_code == 200
            assert "\u79bb\u7ebf\u6a21\u5f0f" in response.json()["reply_text"]
            if restart:
                assert response.json()["reply_text"] == first_reply
            first_reply = response.json()["reply_text"]
        finally:
            if proc.returncode is None:
                proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 10)
            except TimeoutError:
                proc.kill()
                await proc.wait()
            assert TOKEN.encode() not in await stderr


async def test_parked_message_is_accepted_deferred_not_interrupted(tmp_path):
    """A reply hold over the bridge is an accepted message, never a 409.

    Regression: ``runs.send`` legitimately answers a parked message with
    ``{"deferred": True, ...}`` and no ``run_id``. ``_execute`` used to read
    ``started["run_id"]`` unconditionally, so the KeyError was swallowed by the
    fail-soft ``except Exception`` and reported as ``interrupted`` (409) -- a
    late-night message from QQ/WeChat was told it had failed while the product
    intent is "kept and answered when she is around again".

    Clock-independent by construction: the hold is the explicit ``busy``
    override (no promised end), whose ``reply_hold`` reading never depends on
    the wall clock. ``ReplyPacing()``'s default zero peek probability makes the
    park deterministic -- and it is passed **explicitly** below rather than
    left to the ``RunController`` default: the park is a coin flip keyed on
    ``(conversation, text, local day)`` (``reply_pacing._coin``), so a caller
    that picked up the product policy (``ReplyPacing.human()``,
    ``peek_busy=0.35``) would let ~a third of messages answer anyway and this
    test would turn red on those calendar days alone. Pinning the policy is
    what keeps the reading a property of the code, not of the date.
    """
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    cognition = CognitionStore(engine)
    life = CompanionLifeStore(engine)
    await life.ensure_schema()
    await life.set_override(kind="busy", note="\u89c1\u5ba2\u6237")

    class _NeverCalledModel:
        profile_id = "gateway-park-test"
        supports_tools = False

        async def stream(self, **kwargs):  # pragma: no cover - the park prevents it
            raise AssertionError("a parked message must not dispatch a model turn")

    async def health():
        return True

    model = _NeverCalledModel()
    ctx = CoreContext(
        token=SHELL_TOKEN,
        data_dir=str(tmp_path),
        health_fn=health,
        conversations=store,
        cognition=cognition,
    )
    runs = RunController(
        store,
        model,
        ctx.emit,
        cognition=cognition,
        companion_life=life,
        # Explicit deterministic policy: see the docstring -- the default
        # happens to be identical today, but the park must not be decided by
        # whichever default the product settles on later, nor by today's date.
        pacing=ReplyPacing(),
    )
    ctx.runs = runs
    gateway = LocalChannelGateway(
        ctx,
        engine,
        GatewayConfig(
            enabled=True,
            token=TOKEN,
            bindings=BINDINGS,
            port=0,
            timeout_s=5,
            response_wait_s=2,
        ),
    )
    ctx.gateway = gateway
    await gateway.start()
    assert gateway.state == "listening"
    transport = httpx.ASGITransport(app=create_gateway_app(gateway), client=("127.0.0.1", 34567))
    try:
        async with httpx.AsyncClient(
            transport=transport, base_url="http://127.0.0.1", headers=HEADERS
        ) as client:
            response = await client.post("/v1/messages", json=envelope())
            assert response.status_code == 202
            assert response.json() == {
                **{k: v for k, v in envelope().items() if k != "text"},
                "status": "pending",
                "duplicate": False,
            }
            assert response.headers["retry-after"] == "1"
            assert "reply_text" not in response.json()

            # The park is persisted as ``deferred``, not as a failure: restart
            # recovery only relabels pending/running/cancelling claims, so the
            # queued message cannot be rewritten as ``interrupted``.
            route = route_key(IncomingMessage(**envelope()), "bot-a")
            row = await gateway.store.get(route, "message-1")
            assert row["status"] == "deferred" and row["run_id"] is None
            await gateway.store.recover()
            assert (await gateway.store.get(route, "message-1"))["status"] == "deferred"
            assert gateway.status()["inflight"] == 0

            # The claim was taken: replay is a duplicate and never opens a
            # second dispatch (idempotency/replay contract unchanged).
            replay = await client.post("/v1/messages", json=envelope())
            assert replay.status_code == 202 and replay.json()["duplicate"] is True
            async with engine.connect() as conn:
                assert await conn.scalar(text("SELECT count(*) FROM runs")) == 0
                roles = (
                    await conn.execute(
                        text("SELECT role, status FROM messages ORDER BY rowid")
                    )
                ).all()
            assert [(r[0], r[1]) for r in roles] == [("user", "deferred")]
    finally:
        await gateway.close()
        for rid in list(runs._active):
            await runs.cancel(rid)
        await dispose_engine(engine)


async def test_disconnect_after_claim_does_not_leave_retry_pending_forever(setup):
    s = setup
    key = IncomingMessage(**envelope())
    route = route_key(key, "bot-a")
    cid = await s.gateway.store.conversation(route, key.channel)
    # 与 submit 同一摘要公式：这条测试钉的是「中断 claim 的重推按
    # interrupted 处理」，摘要不同会走 idempotency_conflict 分支。
    await s.gateway.store.claim(route, key.message_id, request_digest(key), cid)
    response = await s.client.post("/v1/messages", json=envelope())
    assert response.status_code == 409
    assert response.json()["status"] == "interrupted" and response.json()["duplicate"]
    assert s.model.calls == []


async def test_a_repush_with_dropped_attachments_is_a_duplicate_not_a_conflict(setup):
    """附件缺席退让（P-390 延后 #1 收口）。

    附件是**按投递时刻的网络结果**构造的：首次投递下载成功，重推时
    下载失败会把带图消息退化成纯文本。完整摘要因此不同——按旧语义这
    命中 idempotency_conflict（409 终局），切断「首次回复没发出去、靠
    重推补发」的路径。claim 行现在同时记 text_digest；text 相同的重推
    按重复处理。text 变了的重推仍然 409（负对照）。
    """

    s = setup
    attachment = {
        "asset_id": "asset-1",
        "object_key": "sha256e:" + "a" * 64,
        "media_type": "image/png",
        "alt": "",
    }
    first = IncomingMessage(
        **envelope(message_id="repush-1"), attachments=[Attachment(**attachment)]
    )
    submitted = await s.gateway.submit(first, "bot-a")
    assert submitted[1] == 200

    # 同一条消息重推：图片这次没下载到（缺席），text 没变。
    repushed = IncomingMessage(**envelope(message_id="repush-1"))
    duplicate = await s.gateway.submit(repushed, "bot-a")
    assert duplicate[1] == 200 and duplicate[0]["duplicate"] is True, (
        "附件缺席的重推必须按重复处理，不许报 409"
    )

    # 负对照：text 变了的重推是另一条消息，仍然冲突。
    changed = IncomingMessage(
        **envelope(message_id="repush-1", text="changed"),
    )
    import pytest as _pytest

    from sora.gateway.http import GatewayError

    with _pytest.raises(GatewayError, match="idempotency_conflict"):
        await s.gateway.submit(changed, "bot-a")


async def test_shutdown_waits_for_admission_before_collecting_jobs(setup, monkeypatch):
    s = setup
    claiming = asyncio.Event()
    release_claim = asyncio.Event()
    claim = s.gateway.store.claim

    async def blocked_claim(*args, **kwargs):
        claiming.set()
        await release_claim.wait()
        await claim(*args, **kwargs)

    monkeypatch.setattr(s.gateway.store, "claim", blocked_claim)
    s.model.release.clear()
    request = asyncio.create_task(s.client.post("/v1/messages", json=envelope()))
    await asyncio.wait_for(claiming.wait(), 3)
    closing = asyncio.create_task(s.gateway.close())
    await asyncio.sleep(0)
    release_claim.set()
    await asyncio.wait_for(closing, 3)
    response = await request
    assert response.json()["status"] == "interrupted"
    assert not s.gateway._jobs and s.gateway.state == "stopped"

async def test_a_parked_gateway_claim_learns_the_run_that_answers_it(tmp_path: Path) -> None:
    """P-315: the bridge must be able to collect a reply that was deferred.

    `deferred-reply-20261015.md` §known-limits: once Core delivers the park, the
    `gateway_requests` row still sits at `deferred`/`run_id=None`, so the bridge can
    only ever see 202 and can never collect the late reply.

    Measured 2026-10-28 (probe_deferred_reply_link.py): park -> deliver, and the row
    was byte-identical before and after -- status, run_id and assistant_message_id all
    unchanged, `bridge_can_find_reply: false`.

    The fix is the missing link: the claim records WHICH user message it parked, and
    delivery names the messages it answered, so the row can flip to completed with the
    run/assistant ids filled in. `_response()` already knew how to read a reply back;
    it only ever did so for `status == "completed"`.
    """

    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    await conversations.ensure_schema()
    gateway = GatewayStore(engine)
    await gateway.ensure_schema()
    try:
        route, mid = "qq:user-1", "msg-1"
        cid = await gateway.conversation(route, "qq")
        await gateway.claim(route, mid, "digest-1", cid)

        user_msg = await conversations.insert_message(
            conversation_id=cid, role="user", content="你在吗", status="deferred"
        )
        # What run dispatch passes when the reply hold parks the message.
        await gateway.attach(route, mid, {"deferred": True, "user_message_id": user_msg})
        parked = await gateway.get(route, mid)
        assert parked["status"] == "deferred"
        assert parked["user_message_id"] == user_msg

        # She is around again: the turn answers the parked message.
        run_id = await conversations.create_run(conversation_id=cid, provider_profile="test")
        await conversations.mark_messages_delivered([user_msg], run_id)
        assistant_id = await conversations.insert_message(
            conversation_id=cid,
            role="assistant",
            content="我在",
            status="complete",
            run_id=run_id,
        )
        linked = await gateway.deliver_by_user_message([user_msg], run_id, assistant_id)

        assert linked == [f"{route}:{mid}"]
        after = await gateway.get(route, mid)
        assert after["status"] == "completed"
        assert after["run_id"] == run_id
        assert after["assistant_message_id"] == assistant_id

        # And the reply is now readable through the path the bridge uses.
        outcome = await gateway.outcome(after)
        assert outcome is not None
        assert outcome["reply_text"] == "我在"
    finally:
        await dispose_engine(engine)

async def test_a_parked_bridge_request_can_collect_the_late_reply(tmp_path) -> None:
    """P-327: the P-315 fix, over the HTTP surface a bridge actually uses.

    P-315 closed the link in the store (`deliver_by_user_message`) and pinned it with a
    store-level test. What it never showed is the product claim end to end: after the
    hold lifts and her answer exists, does the bridge get it back? Before P-315 the
    `gateway_requests` row stayed `deferred` with `run_id=None` forever, so every poll
    answered 202 and the late reply was unreachable (`deferred-reply-20261015.md`
    §known-limits).

    Driven through the real HTTP app, the real `LocalChannelGateway` and the real
    `RunController`, including P-315's late bind exactly as `app.py` performs it --
    without that call a gateway test can pass while the production wiring is absent.
    """

    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    cognition = CognitionStore(engine)
    life = CompanionLifeStore(engine)
    await life.ensure_schema()
    await life.set_override(kind="busy", note="见客户")

    async def health():
        return True

    ctx = CoreContext(
        token=SHELL_TOKEN,
        data_dir=str(tmp_path),
        health_fn=health,
        conversations=store,
        cognition=cognition,
    )
    model = EchoModel()

    class _WorkdayClock:
        """A clock at 14:00 local: inside her 09:00-18:00 workday window.

        P-334: `flush_deferred` refuses while `reply_hold` says she is resting, and that
        reads this clock. The first version of this test used the real one, so it passed
        at 19:00 and failed at 23:26 -- the same "depends on when you ran it" defect this
        session keeps flagging in other people's tests, this time in mine.
        """

        def now(self):
            return datetime.now().astimezone().replace(
                hour=14, minute=0, second=0, microsecond=0
            )

    runs = RunController(
        store,
        model,
        ctx.emit,
        cognition=cognition,
        companion_life=life,
        pacing=ReplyPacing(),
        clock=_WorkdayClock(),
    )
    ctx.runs = runs
    gateway = LocalChannelGateway(
        ctx,
        engine,
        GatewayConfig(
            enabled=True,
            token=TOKEN,
            bindings=BINDINGS,
            port=0,
            timeout_s=5,
            response_wait_s=2,
        ),
    )
    ctx.gateway = gateway
    # P-315's late bind, exactly as app.py does it: without this the row never
    # learns which run answered it, and this test would pass while production
    # stayed broken (the gateway is assembled after the RunController).
    runs.attach_gateway_store(gateway.store)
    await gateway.start()
    transport = httpx.ASGITransport(app=create_gateway_app(gateway), client=("127.0.0.1", 34567))
    try:
        async with httpx.AsyncClient(
            transport=transport, base_url="http://127.0.0.1", headers=HEADERS
        ) as client:
            parked = await client.post("/v1/messages", json=envelope())
            assert parked.status_code == 202
            assert "reply_text" not in parked.json(), "a parked message has no answer yet"

            # She is around again: the hold lifts and the turn answers the park.
            await life.clear_override()
            delivered = await runs.flush_deferred()
            assert delivered, "the park must be delivered once the hold lifts"

            # The delivery STARTS a turn; it does not block until the reply exists.
            # Collecting before the run settles answers `reply_unavailable` (410) --
            # measured 2026-10-28, and that reading was this test's own timing bug,
            # not a product defect: `memory_context_state.revision` was 0 and the
            # assistant row carried 0, so `outcome()` would have returned the text.
            cid = delivered[0]["conversation_id"]
            deadline = time.monotonic() + 20
            while runs.active_run_for(cid) is not None and time.monotonic() < deadline:
                await asyncio.sleep(0.02)
            assert runs.active_run_for(cid) is None, "the answering turn never settled"

            # The bridge collects it by re-sending the same message (that is the
            # only read the gateway exposes: POST /v1/messages has no GET sibling).
            collected = await client.post("/v1/messages", json=envelope())
            assert collected.status_code == 200, collected.text
            body = collected.json()
            assert body["status"] == "completed", body
            assert body["reply_text"].strip(), "the late reply must be readable"
    finally:
        await gateway.close()
        for rid in list(runs._active):
            await runs.cancel(rid)
        await dispose_engine(engine)

async def test_a_broken_nickname_read_fails_the_delivery(setup):
    """投递路径里昵称读坏了要算失败：静默少一个昵称会让那一条悄悄换称呼。"""

    s = setup

    class _Broken:
        async def snapshot(self):
            raise RuntimeError("onboarding snapshot unreadable")

    s.ctx.onboarding = _Broken()
    response = await s.client.post("/v1/messages", json=envelope())
    assert response.status_code != 200, "读坏了不能当成功投递"
    key = IncomingMessage(**envelope())
    row = await s.gateway.store.get(route_key(key, "bot-a"), key.message_id)
    assert row is not None and row["status"] in {"interrupted", "failed"}
    assert s.model.calls == [], "昵称读坏了还启动了回合"

async def test_restart_recovery_settles_a_committed_turn_and_interrupts_the_rest(setup):
    """重启恢复：回合已经提交的认领记成 completed（重推拿旧回复），其余记成 interrupted。

    认错这一步的代价是用户收到第二遍回答（interrupted 的那条会被重推再跑一次），
    或她的话永远不出现（completed 的那条被当成失败）。
    """

    s = setup
    done_key = IncomingMessage(**envelope(message_id="done"))
    done_route = route_key(done_key, "bot-a")
    finished = await s.client.post("/v1/messages", json=envelope(message_id="done"))
    assert finished.status_code == 200
    # 进程在结算之前退出：认领还写着 running，而回合与那条助手消息都已提交。
    await s.gateway.store.finish(done_route, "done", "running")

    hanging = IncomingMessage(**envelope(message_id="hanging"))
    hanging_route = route_key(hanging, "bot-a")
    cid = await s.gateway.store.conversation(hanging_route, hanging.channel)
    await s.gateway.store.claim(hanging_route, "hanging", request_digest(hanging), cid)
    await s.gateway.store.finish(hanging_route, "hanging", "cancelling", "run_failed")

    await s.gateway.store.recover()

    settled = await s.gateway.store.get(done_route, "done")
    assert settled["status"] == "completed", "提交过的回合被恢复成别的状态，重推会再答一遍"
    assert settled["error_code"] is None
    stuck = await s.gateway.store.get(hanging_route, "hanging")
    assert stuck["status"] == "interrupted"
    assert stuck["error_code"] is None, "恢复要把上一次的错误码清掉"
