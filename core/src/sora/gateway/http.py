from __future__ import annotations

import asyncio
import ipaddress
import json
import secrets
from typing import TYPE_CHECKING

from fastapi import FastAPI, Request, WebSocket
from pydantic import ValidationError
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse

from sora.gateway.config import MAX_ASSET_BYTES, MAX_BODY_BYTES, IncomingMessage, MessageKey

if TYPE_CHECKING:
    from sora.gateway.service import LocalChannelGateway


class GatewayError(Exception):
    def __init__(self, code: str, status: int, *, retry: bool = False) -> None:
        self.code = code
        self.status = status
        self.retry = retry


def error_response(code: str, status: int, *, retry: bool = False) -> JSONResponse:
    return JSONResponse(
        {"status": "rejected", "error": {"code": code}},
        status_code=status,
        headers={"Cache-Control": "no-store", **({"Retry-After": "1"} if retry else {})},
    )


def create_gateway_app(gateway: LocalChannelGateway) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)

    def _guard(request: Request) -> str:
        """Common inbound checks. Returns the account id; raises GatewayError.

        Both endpoints share it so an upload cannot be reachable under a weaker
        gate than a message: loopback only, no Origin, loopback Host, bearer
        token, no query, a bound account.
        """

        if gateway.state != "listening":
            raise GatewayError("unavailable", 503)
        try:
            local = request.client and ipaddress.ip_address(request.client.host).is_loopback
        except ValueError:
            local = False
        if not local or request.headers.get("origin") is not None:
            raise GatewayError("local_bridge_only", 403)
        if request.url.hostname not in {"127.0.0.1", "localhost"}:
            raise GatewayError("invalid_host", 403)
        authorization = request.headers.get("authorization", "")
        expected = f"Bearer {gateway.config.token}"
        if not secrets.compare_digest(authorization.encode("utf-8"), expected.encode("ascii")):
            raise GatewayError("unauthorized", 401)
        if request.url.query:
            raise GatewayError("query_not_supported", 400)
        account_id = request.headers.get("x-sora-account-id", "")
        if not account_id or len(account_id) > 128:
            raise GatewayError("binding_not_allowed", 403)
        return account_id

    async def handle(request: Request, *, cancel: bool) -> JSONResponse:
        try:
            account_id = _guard(request)
            if request.headers.get("content-type", "").split(";", 1)[0] != "application/json":
                raise GatewayError("json_required", 415)
            if request.headers.get("content-encoding", "identity") != "identity":
                raise GatewayError("encoding_not_supported", 415)
            length = request.headers.get("content-length")
            if length is not None:
                if not length.isdigit():
                    raise GatewayError("invalid_length", 400)
                if int(length) > MAX_BODY_BYTES:
                    raise GatewayError("body_too_large", 413)
            body = bytearray()
            async with asyncio.timeout(5):
                async for chunk in request.stream():
                    if len(body) + len(chunk) > MAX_BODY_BYTES:
                        raise GatewayError("body_too_large", 413)
                    body.extend(chunk)
            model = MessageKey if cancel else IncomingMessage
            key = model.model_validate(json.loads(body))
            if not gateway.config.allows(key, account_id):
                raise GatewayError("binding_not_allowed", 403)
            if cancel:
                payload, status = await gateway.cancel(key, account_id)
            else:
                payload, status = await gateway.submit(key, account_id)
            return JSONResponse(
                payload,
                status_code=status,
                headers={
                    "Cache-Control": "no-store",
                    **({"Retry-After": "1"} if status == 202 else {}),
                },
            )
        except GatewayError as exc:
            return error_response(exc.code, exc.status, retry=exc.retry)
        except (json.JSONDecodeError, UnicodeError):
            return error_response("invalid_json", 400)
        except ValidationError:
            return error_response("invalid_envelope", 422)
        except TimeoutError:
            return error_response("body_timeout", 408)
        except ClientDisconnect:
            return error_response("client_disconnected", 400)
        except Exception:
            # Provider, SQL and validation exception details never cross this boundary.
            return error_response("internal_error", 500)

    @app.post("/v1/messages")
    async def messages(request: Request) -> JSONResponse:
        return await handle(request, cancel=False)

    @app.post("/v1/messages/cancel")
    async def cancel_message(request: Request) -> JSONResponse:
        return await handle(request, cancel=True)

    @app.websocket("/onebot/ws")
    async def onebot_ws(websocket: WebSocket) -> None:
        """SnowLuma 的 wsClient 连这里；未启用时直接以 1008 拒绝。"""

        adapter = gateway.adapters.get("onebot")
        if adapter is None or not gateway.onebot_config.listening:
            await websocket.accept()
            await websocket.close(code=1008)
            return
        await adapter.handle(websocket)

    @app.websocket("/desktop/ws")
    async def desktop_ws(websocket: WebSocket) -> None:
        """原生执行器连这里（G1）：Core 发动作请求，执行器回结果。

        未启用时以 1008 拒绝，不解释原因——与 /onebot/ws 同一条纪律。
        """

        adapter = gateway.desktop_executor
        if adapter is None or not adapter.config.listening:
            await websocket.accept()
            await websocket.close(code=1008)
            return
        await adapter.handle(websocket)

    @app.post("/v1/assets")
    async def assets(request: Request) -> JSONResponse:
        """一段附件字节的写入口（入站消息链的另一半）。

        消息体只带引用，所以桥接方需要一个地方把字节交给 Core。鉴权与
        `/v1/messages` 同一套（`_guard`），内容类型必须是明确的媒体类型，
        上限是 `MAX_ASSET_BYTES`。
        """

        try:
            _guard(request)
            media_type = request.headers.get("content-type", "").split(";", 1)[0].strip()
            if not media_type or media_type == "application/json":
                raise GatewayError("media_type_required", 415)
            # 与信封侧 Attachment.media_type 同一约束（≤128、type/subtype）：
            # 超长或带控制字符的值在入口就 415，不让它写进对象仓记录之后再
            # 在 /v1/messages 变成 422。
            if len(media_type) > 128 or any(ord(c) < 33 for c in media_type):
                raise GatewayError("media_type_required", 415)
            if request.headers.get("content-encoding", "identity") != "identity":
                raise GatewayError("encoding_not_supported", 415)
            length = request.headers.get("content-length")
            if length is not None:
                if not length.isdigit():
                    raise GatewayError("invalid_length", 400)
                if int(length) > MAX_ASSET_BYTES:
                    raise GatewayError("asset_too_large", 413)
            body = bytearray()
            async with asyncio.timeout(30):
                async for chunk in request.stream():
                    if len(body) + len(chunk) > MAX_ASSET_BYTES:
                        raise GatewayError("asset_too_large", 413)
                    body.extend(chunk)
            if not body:
                raise GatewayError("asset_empty", 400)
            ref = await gateway.store_asset(bytes(body), media_type=media_type)
            if ref is None:
                raise GatewayError("asset_storage_unavailable", 503)
            return JSONResponse(
                {"asset": ref},
                status_code=201,
                headers={"Cache-Control": "no-store"},
            )
        except GatewayError as exc:
            return error_response(exc.code, exc.status, retry=exc.retry)
        except TimeoutError:
            return error_response("body_timeout", 408)
        except ClientDisconnect:
            return error_response("client_disconnected", 400)
        except Exception:
            return error_response("internal_error", 500)

    return app
