from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from sora import __version__
from sora.config import PROTOCOL_V, PROVIDER_STATUS
from sora.ipc.auth import tokens_match
from sora.protocol import (
    CommandType,
    Envelope,
    make_error,
    make_health_state,
    make_hello_ack,
    parse_envelope,
)


class CoreContext:
    def __init__(
        self,
        *,
        token: str,
        data_dir: str,
        health_fn: Callable[[], Awaitable[bool]],
        sqlite_vec: str | None = None,
    ) -> None:
        self.token = token
        self.data_dir = data_dir
        self._health_fn = health_fn
        self.sqlite_vec = sqlite_vec
        self.started_at = time.monotonic()

    @property
    def uptime_ms(self) -> int:
        return int((time.monotonic() - self.started_at) * 1000)

    async def db_ok(self) -> bool:
        return await self._health_fn()


async def handle_command(ctx: CoreContext, envelope: Envelope) -> Envelope:
    if envelope.v != PROTOCOL_V:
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
            sqlite_vec=ctx.sqlite_vec,
        )
    if envelope.type == CommandType.AUTH:
        # Auth is connection-level; an auth command after handshake is a no-op ack.
        return make_hello_ack(core_version=__version__, data_dir=ctx.data_dir)
    return make_error("unknown_command", f"unknown command type {envelope.type}")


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
    async def websocket_endpoint(ws: WebSocket) -> None:
        # ADR-06: token must not travel in the URL. Auth is always the first
        # WS message (`auth` command), after which business commands are allowed.
        await ws.accept()
        try:
            raw = await ws.receive_json()
        except Exception:
            await ws.close(code=4401)
            return
        try:
            envelope = parse_envelope(raw)
        except ValidationError:
            await ws.send_json(
                make_error("bad_request", "invalid envelope").model_dump(mode="json")
            )
            await ws.close(code=4401)
            return
        provided = envelope.payload.get("token")
        if envelope.type != CommandType.AUTH or not tokens_match(
            ctx.token, str(provided) if provided else None
        ):
            await ws.send_json(
                make_error("unauthorized", "invalid or missing token").model_dump(mode="json")
            )
            await ws.close(code=4401)
            return
        ack = await handle_command(ctx, envelope)
        await ws.send_json(ack.model_dump(mode="json"))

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
