from __future__ import annotations

import time
from typing import Any, Callable, Awaitable

from fastapi import FastAPI, Query, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from sora import __version__
from sora.config import PROVIDER_STATUS
from sora.ipc.auth import tokens_match
from sora.protocol import (
    CommandType,
    Envelope,
    EventType,
    make_error,
    make_health_state,
    make_hello_ack,
    parse_envelope,
)
from sora.store import health_probe


class CoreContext:
    def __init__(
        self,
        *,
        token: str,
        data_dir: str,
        health_fn: Callable[[], Awaitable[bool]],
    ) -> None:
        self.token = token
        self.data_dir = data_dir
        self._health_fn = health_fn
        self.started_at = time.monotonic()

    @property
    def uptime_ms(self) -> int:
        return int((time.monotonic() - self.started_at) * 1000)

    async def db_ok(self) -> bool:
        return await self._health_fn()


async def handle_command(ctx: CoreContext, envelope: Envelope) -> Envelope:
    if envelope.v != PROTOCOL_V_ACCEPT:
        return make_error("unsupported_protocol", f"unsupported protocol version {envelope.v}")
    if envelope.type == CommandType.HELLO:
        return make_hello_ack(core_version=__version__, data_dir=ctx.data_dir)
    if envelope.type == CommandType.HEALTH_GET:
        db_ok = await ctx.db_ok()
        return make_health_state(
            core_version=__version__,
            db_ok=db_ok,
            providers=dict(PROVIDER_STATUS),
            uptime_ms=ctx.uptime_ms,
        )
    if envelope.type == CommandType.AUTH:
        # Auth is connection-level; an auth command after handshake is a no-op ack.
        return make_hello_ack(core_version=__version__, data_dir=ctx.data_dir)
    return make_error("unknown_command", f"unknown command type {envelope.type}")


PROTOCOL_V_ACCEPT = 1


def create_ipc_app(ctx: CoreContext) -> FastAPI:
    app = FastAPI(title="sora-core", version=__version__, docs_url=None, redoc_url=None)

    @app.get("/health")
    async def http_health() -> dict[str, Any]:
        db_ok = await ctx.db_ok()
        return {
            "status": "ok" if db_ok else "degraded",
            "core_version": __version__,
            "db_ok": db_ok,
            "providers": PROVIDER_STATUS,
            "uptime_ms": ctx.uptime_ms,
        }

    @app.websocket("/ws")
    async def websocket_endpoint(
        ws: WebSocket,
        token: str | None = Query(default=None),
    ) -> None:
        await ws.accept()
        authenticated = tokens_match(ctx.token, token)

        if not authenticated:
            # Allow first-message auth command as alternative to query token.
            try:
                raw = await ws.receive_json()
            except Exception:
                await ws.close(code=4401)
                return
            try:
                envelope = parse_envelope(raw)
            except ValidationError:
                await ws.send_json(make_error("bad_request", "invalid envelope").model_dump(mode="json"))
                await ws.close(code=4401)
                return
            provided = envelope.payload.get("token")
            if envelope.type != CommandType.AUTH or not tokens_match(ctx.token, str(provided) if provided else None):
                await ws.send_json(make_error("unauthorized", "invalid or missing token").model_dump(mode="json"))
                await ws.close(code=4401)
                return
            authenticated = True
            ack = await handle_command(ctx, envelope)
            await ws.send_json(ack.model_dump(mode="json"))
        else:
            # Authenticated via query token: still answer optional hello if client sends later.
            pass

        try:
            while True:
                raw = await ws.receive_json()
                try:
                    envelope = parse_envelope(raw)
                except ValidationError as exc:
                    await ws.send_json(
                        make_error(
                            "bad_request", f"invalid envelope: {exc.error_count()} errors"
                        ).model_dump(mode="json")
                    )
                    continue
                reply = await handle_command(ctx, envelope)
                await ws.send_json(reply.model_dump(mode="json"))
        except WebSocketDisconnect:
            return

    return app
