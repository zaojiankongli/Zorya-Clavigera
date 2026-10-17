"""假 QQ 官方服务：本地 WS（推事件）+ REST（发 token / 取网关地址 / 收回复）。

存在的理由
----------
QQ 官方适配器是**出站**的（QQ 把事件推到我们的 WS 上，我们用 REST 把回复发回去），
所以没有真凭据就没法测这条链路。本模块在 ``127.0.0.1`` 上起一对真实端口的服务，
让适配器走**真实**的 httpx / websockets 网络栈，只是对端是假的：

- ``POST /app/getAppAccessToken`` → 假 access token（**在独立的 token 基址上**，
  见 :attr:`QqFakeServer.token_base`）；
- ``GET /gateway`` → 指向本模块自己的 WS 端口；
- ``WS`` → 连接即发 Hello，收到 Identify（op=2）记录之，收到 Heartbeat（op=1）回 ACK；
  测试可通过 :meth:`QqFakeServer.push` 推任意事件帧；
- ``POST /v2/users/{target}/messages`` 与 ``/v2/groups/{target}/messages`` → 记录回复。

**两个基址是分开的**，因为官方文档里它们就是两个主机
（``api.bot.qq.com`` 取 token、``api.sgroup.qq.com`` 业务 OpenAPI）。假服务照抄
这个分离：token 路由只挂在 token 基址上，业务基址上另挂一条**哨兵**路由记录
「有没有人把 token 打到业务主机」——否则「token 打错主机」这个 bug 在集成测试里
会假绿（打过去也能拿到 token，因为两边是同一个服务器）。

全程**不发起任何真实 QQ 网络连接**，也不需要真凭据。这里验证的是「链路通」，
不是「真实 QQ 可用」——后者是未验收项（切片文档 §4）。

与 ``tests/test_gateway.py`` 的 ``EchoModel`` 一样，本模块只做测试替身：
它不改变生产代码的可观测行为，只是把那端的网络压到本机。
"""

from __future__ import annotations

import asyncio
import json
import socket
from contextlib import suppress
from typing import Any

import uvicorn
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from websockets.asyncio.server import Server, ServerConnection, serve

TOKEN_PATH = "/app/getAppAccessToken"
GATEWAY_PATH = "/gateway"


class _QuietServer(uvicorn.Server):
    """uvicorn.Server that does not steal the process's signal handlers.

    The embedded gateway server in ``sora.gateway.service`` does the same thing;
    a test-owned server must never decide when the test process shuts down.
    """

    def capture_signals(self) -> Any:
        from contextlib import contextmanager

        @contextmanager
        def _noop():
            yield

        return _noop()


class QqFakeServer:
    """A local stand-in for QQ's event gateway + REST API."""

    def __init__(
        self,
        *,
        heartbeat_interval_ms: int = 30_000,
        access_token: str = "fake-access-token",
        reject_token: bool = False,
        token_business_code: object | None = None,
        hello_after_ping: bool = False,
    ) -> None:
        self.heartbeat_interval_ms = heartbeat_interval_ms
        # When False the server keeps the socket open but stops answering
        # heartbeats -- the shape of a half-dead connection (a NAT drop or a
        # partition the OS has not noticed yet). The adapter must not keep
        # believing it is connected forever.
        self.ack_heartbeats = True
        # When True the server asks the adapter for an immediate heartbeat
        # (op=1) at this cadence, without ever answering the adapter's own
        # periodic heartbeats. A server-requested heartbeat and a periodic one
        # are the same frame, so an ACK for the former must not stand in for
        # the latter.
        self.ask_heartbeat_every_s: float | None = None
        self.access_token = access_token
        self.reject_token = reject_token
        # A business error delivered with HTTP 200, exactly as the official
        # token endpoint does: {"code": 100016, "message": "..."}.
        self.token_business_code = token_business_code
        # Send a nonzero opcode before Hello. The adapter must locate Hello
        # rather than assume it is literally the first frame.
        self.hello_after_ping = hello_after_ping
        # Reject the next `send_rejects` sends with a non-2xx status, then accept.
        # Lets a test exercise a transient platform failure without a real outage.
        self.send_rejects = 0

        self.ws_port: int | None = None
        # Business OpenAPI base (gateway lookup + message sends).
        self.rest_base: str = ""
        # Access-token base: a *separate* server, mirroring the two official hosts.
        self.token_base: str = ""
        self.ws_url: str = ""

        # Observations the tests assert on.
        self.token_requests = 0
        self.gateway_requests = 0
        self.connections = 0
        self.identify_frames: list[dict[str, Any]] = []
        self.heartbeat_frames: list[dict[str, Any]] = []
        self.unauthorized_requests: list[str] = []
        self.sent: list[dict[str, Any]] = []
        # Requests that hit the wrong host: a token call on the business base
        # (the bug this fake exists to catch), or a business call on token base.
        self.misrouted_token_requests = 0
        self.misrouted_business_requests: list[str] = []

        self._ws_server: Server | None = None
        self._http_servers: list[_QuietServer] = []
        self._http_tasks: list[asyncio.Task[None]] = []
        self._sessions: list[ServerConnection] = []
        self.connected = asyncio.Event()
        self.disconnected = asyncio.Event()

    # -- lifecycle --------------------------------------------------------

    async def __aenter__(self) -> QqFakeServer:
        await self.start()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.stop()

    async def start(self) -> None:
        # WS first: the REST /gateway reply has to name a port that is already
        # listening, or a fast adapter can race the bind.
        self._ws_server = await serve(self._ws_handler, "127.0.0.1", 0, ping_interval=None)
        self.ws_port = int(self._ws_server.sockets[0].getsockname()[1])
        self.ws_url = f"ws://127.0.0.1:{self.ws_port}"

        # Two servers, two bases -- exactly like the two official hosts.
        business = Starlette(
            routes=[
                # A token call landing here is the misroute this fake catches.
                Route(TOKEN_PATH, self._misrouted_token, methods=["POST"]),
                Route(GATEWAY_PATH, self._gateway, methods=["GET"]),
                Route("/v2/users/{target}/messages", self._send_c2c, methods=["POST"]),
                Route("/v2/groups/{target}/messages", self._send_group, methods=["POST"]),
            ]
        )
        token = Starlette(
            routes=[
                Route(TOKEN_PATH, self._token, methods=["POST"]),
                # Business traffic on the token host is just as wrong.
                Route(
                    "/{path:path}",
                    self._misrouted_business,
                    methods=["GET", "POST"],
                ),
            ]
        )
        self.rest_base = await self._serve_one(business, "qq-fake-business")
        self.token_base = await self._serve_one(token, "qq-fake-token")

    async def _serve_one(self, app: Starlette, name: str) -> str:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        sock.listen(32)
        sock.setblocking(False)
        server = _QuietServer(
            uvicorn.Config(app, log_config=None, access_log=False, lifespan="off")
        )
        base = f"http://127.0.0.1:{sock.getsockname()[1]}"
        task = asyncio.create_task(server.serve(sockets=[sock]), name=name)
        self._http_servers.append(server)
        self._http_tasks.append(task)
        for _ in range(500):
            if server.started:
                return base
            if task.done():
                break
            await asyncio.sleep(0.01)
        raise RuntimeError(f"fake QQ server {name} did not start")

    async def stop(self) -> None:
        if self._ws_server is not None:
            self._ws_server.close()
            await self._ws_server.wait_closed()
            self._ws_server = None
        for server in self._http_servers:
            server.should_exit = True
        if self._http_tasks:
            await asyncio.gather(*self._http_tasks, return_exceptions=True)
        self._http_tasks.clear()
        self._http_servers.clear()
        self._sessions.clear()

    # -- REST handlers ----------------------------------------------------

    async def _misrouted_token(self, request: Any) -> JSONResponse:
        """A token call on the business base: the historical bug."""
        self.misrouted_token_requests += 1
        return JSONResponse(
            {"error": "token endpoint is not on the business base"}, status_code=404
        )

    async def _misrouted_business(self, request: Any) -> JSONResponse:
        self.misrouted_business_requests.append(request.url.path)
        return JSONResponse(
            {"error": "business endpoint is not on the token base"}, status_code=404
        )

    async def _token(self, request: Any) -> JSONResponse:
        self.token_requests += 1
        body = json.loads((await request.body()) or b"{}")
        # The fake asserts the *shape* the adapter promises (appId +
        # clientSecret in the body, never in the URL) without keeping the
        # secret anywhere: only whether the fields were present.
        if not isinstance(body, dict) or not body.get("appId") or not body.get("clientSecret"):
            return JSONResponse({"error": "missing credentials"}, status_code=400)
        if self.reject_token:
            return JSONResponse({"error": "invalid appid or secret"}, status_code=401)
        if self.token_business_code is not None:
            # Official shape: HTTP 200 with a business error in `code`. The
            # `message` is deliberately human-facing noise we must not surface.
            return JSONResponse(
                {
                    "code": self.token_business_code,
                    "message": "internal diagnostic text that must not be surfaced",
                }
            )
        return JSONResponse({"access_token": self.access_token, "expires_in": "7200"})

    async def _gateway(self, request: Any) -> JSONResponse:
        self.gateway_requests += 1
        if request.headers.get("authorization") != f"QQBot {self.access_token}":
            self.unauthorized_requests.append(GATEWAY_PATH)
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return JSONResponse({"url": self.ws_url})

    async def _record_send(self, request: Any, kind: str) -> JSONResponse:
        if request.headers.get("authorization") != f"QQBot {self.access_token}":
            self.unauthorized_requests.append(request.url.path)
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        if self.send_rejects > 0:
            self.send_rejects -= 1
            return JSONResponse({"error": "rate limited"}, status_code=429)
        payload = json.loads((await request.body()) or b"{}")
        self.sent.append(
            {
                "kind": kind,
                "target": request.path_params["target"],
                "content": payload.get("content"),
                "msg_id": payload.get("msg_id"),
                "msg_seq": payload.get("msg_seq"),
                "msg_type": payload.get("msg_type"),
            }
        )
        return JSONResponse({"id": f"sent-{len(self.sent)}", "timestamp": 0})

    async def _send_c2c(self, request: Any) -> JSONResponse:
        return await self._record_send(request, "c2c")

    async def _send_group(self, request: Any) -> JSONResponse:
        return await self._record_send(request, "group")

    # -- WS handler -------------------------------------------------------

    async def _ask_heartbeats(self, ws: ServerConnection) -> None:
        """Ask the adapter for an immediate heartbeat, repeatedly."""
        assert self.ask_heartbeat_every_s is not None
        while True:
            await asyncio.sleep(self.ask_heartbeat_every_s)
            await ws.send(json.dumps({"op": 1, "d": None}))

    async def _ws_handler(self, ws: ServerConnection) -> None:
        self.connections += 1
        self._sessions.append(ws)
        self.connected.set()
        try:
            if self.hello_after_ping:
                # A frame the adapter has not seen before: not Hello, and not
                # something it may treat as a heartbeat interval.
                await ws.send(json.dumps({"op": 99, "d": {"note": "pre-hello"}}))
            hello = {"op": 10, "d": {"heartbeat_interval": self.heartbeat_interval_ms}}
            await ws.send(json.dumps(hello))
            asker: asyncio.Task[None] | None = None
            if self.ask_heartbeat_every_s:
                asker = asyncio.create_task(self._ask_heartbeats(ws))
            try:
                async for raw in ws:
                    try:
                        frame = json.loads(raw)
                    except (ValueError, TypeError):
                        continue
                    if not isinstance(frame, dict):
                        continue
                    op = frame.get("op")
                    if op == 2:
                        self.identify_frames.append(frame)
                    elif op == 1:
                        self.heartbeat_frames.append(frame)
                        if self.ack_heartbeats:
                            await ws.send(json.dumps({"op": 11, "d": None}))
            finally:
                if asker is not None:
                    asker.cancel()
                    with suppress(asyncio.CancelledError):
                        await asker
        finally:
            if ws in self._sessions:
                self._sessions.remove(ws)
            if not self._sessions:
                self.disconnected.set()

    # -- test controls ----------------------------------------------------

    async def push(self, event: dict[str, Any], *, seq: int = 1) -> None:
        """推一条 ``op=0`` 事件帧到**所有**已连接的会话。"""
        frame = json.dumps({"op": 0, "s": seq, "t": event.get("t"), "d": event.get("d")})
        for session in list(self._sessions):
            await session.send(frame)

    async def drop_sessions(self) -> None:
        """从服务端掐断所有会话（验证重连路径）。"""
        for session in list(self._sessions):
            await session.close()

    async def wait_for_connection(self, timeout: float = 5.0) -> None:
        if not self._sessions:
            self.connected.clear()
            await asyncio.wait_for(self.connected.wait(), timeout)

    async def wait_for_identify(self, timeout: float = 5.0) -> dict[str, Any]:
        for _ in range(int(timeout / 0.01)):
            if self.identify_frames:
                return self.identify_frames[0]
            await asyncio.sleep(0.01)
        raise AssertionError("the adapter never sent an identify frame")

    async def wait_for_sends(self, count: int, timeout: float = 10.0) -> list[dict[str, Any]]:
        """等至少 ``count`` 条回复被发出（适配器是异步的）。"""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while len(self.sent) < count:
            if loop.time() >= deadline:
                raise AssertionError(f"expected {count} sends, saw {len(self.sent)}: {self.sent}")
            await asyncio.sleep(0.02)
        return self.sent


def c2c_event(
    *,
    message_id: str,
    openid: str,
    content: str,
    event_type: str = "C2C_MESSAGE_CREATE",
) -> dict[str, Any]:
    """A C2C (single chat) message event, shaped like QQ's push."""
    return {
        "t": event_type,
        "d": {
            "id": message_id,
            "content": content,
            "author": {"user_openid": openid},
        },
    }


def group_at_event(
    *,
    message_id: str,
    member_openid: str,
    group_openid: str,
    content: str,
) -> dict[str, Any]:
    """A group message where the bot was @-mentioned."""
    return {
        "t": "GROUP_AT_MESSAGE_CREATE",
        "d": {
            "id": message_id,
            "content": content,
            "group_openid": group_openid,
            "author": {"member_openid": member_openid},
        },
    }
