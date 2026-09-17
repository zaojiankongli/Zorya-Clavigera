from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from sora import __version__
from sora.application.onboarding import OnboardingError, OnboardingService
from sora.config import PROTOCOL_V, PROVIDER_STATUS
from sora.ipc.auth import tokens_match
from sora.presence.presentation import PresentationState, default_presentation
from sora.protocol import (
    CommandType,
    Envelope,
    make_error,
    make_health_state,
    make_hello_ack,
    make_onboarding_state,
    make_presentation_state,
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
        onboarding: OnboardingService | None = None,
        presentation: PresentationState | None = None,
    ) -> None:
        self.token = token
        self.data_dir = data_dir
        self._health_fn = health_fn
        self.sqlite_vec = sqlite_vec
        self.onboarding = onboarding
        self.presentation = presentation or default_presentation()
        self.started_at = time.monotonic()

    @property
    def uptime_ms(self) -> int:
        return int((time.monotonic() - self.started_at) * 1000)

    async def db_ok(self) -> bool:
        return await self._health_fn()


async def _onboarding_reply(ctx: CoreContext, envelope: Envelope) -> Envelope:
    if ctx.onboarding is None:
        return make_error("unavailable", "onboarding not initialized")
    try:
        svc = ctx.onboarding
        if envelope.type == CommandType.ONBOARDING_STATUS:
            snap = await svc.snapshot()
        elif envelope.type == CommandType.ONBOARDING_SET_VAULT:
            snap = await svc.set_vault(
                mode=str(envelope.payload.get("mode", "")),
                password=envelope.payload.get("password"),
            )
        elif envelope.type == CommandType.ONBOARDING_SET_NICKNAME:
            snap = await svc.set_nickname(nickname=str(envelope.payload.get("nickname", "")))
        elif envelope.type == CommandType.ONBOARDING_SKIP_NICKNAME:
            snap = await svc.skip_nickname()
        elif envelope.type == CommandType.ONBOARDING_ACK_CAPABILITIES:
            snap = await svc.ack_capabilities()
        elif envelope.type == CommandType.ONBOARDING_COMPLETE:
            snap = await svc.complete()
        else:
            return make_error("unknown_command", f"unknown command type {envelope.type}")
    except OnboardingError as exc:
        return make_error("onboarding_error", str(exc))
    return make_onboarding_state(asdict(snap))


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
        return make_hello_ack(core_version=__version__, data_dir=ctx.data_dir)
    if envelope.type.startswith("onboarding."):
        return await _onboarding_reply(ctx, envelope)
    if envelope.type == CommandType.PRESENTATION_SET:
        try:
            ctx.presentation = ctx.presentation.apply_patch(dict(envelope.payload))
        except ValueError as exc:
            return make_error("presentation_error", str(exc))
        return make_presentation_state(ctx.presentation.to_payload())
    if envelope.type == CommandType.PRESENTATION_RESET:
        ctx.presentation = default_presentation(renderer=ctx.presentation.renderer)
        return make_presentation_state(ctx.presentation.to_payload())
    if envelope.type == CommandType.PRESENTATION_GET:
        return make_presentation_state(ctx.presentation.to_payload())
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
            "sqlite_vec": ctx.sqlite_vec,
        }

    @app.get("/onboarding")
    async def http_onboarding() -> dict[str, Any]:
        if ctx.onboarding is None:
            return {"error": "unavailable"}
        snap = await ctx.onboarding.snapshot()
        return asdict(snap)

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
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
