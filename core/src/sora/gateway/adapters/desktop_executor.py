# 原生执行器通道（G1）：壳侧的桌面执行器主动连到 Core 的反向 WebSocket。
#
# 形态与 OneBot 通道一致：Core 监听，执行器作为客户端连进来并带 Bearer token。
# 差别在那条连接的方向用法——OneBot 是执行器发事件、Core 回答；这里是 Core 发
# 请求、执行器回结果。两条方向共用同一条连接，靠 request_id 配对。
#
# 默认关：没有 SORA_DESKTOP_EXECUTOR_TOKEN 就不监听、不建端口，桌面动作的工具面
# 与动作门停在 unavailable，与 Zero-Provider 同一条纪律。
#
# token 不进 URL、不进日志、不进状态读数；鉴权失败以 1008 关闭，不解释原因。

from __future__ import annotations

import asyncio
import json
import logging
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from sora.ports.desktop import DesktopAction, DesktopResult

logger = logging.getLogger(__name__)

#: 一次动作的等待上限。原生侧卡住时请求必须失败，不能把工具调用永久挂起。
DEFAULT_REQUEST_TIMEOUT_S = 10.0
#: 一次截屏的等待上限比普通动作宽：抓整屏并编码要时间。
SCREENSHOT_TIMEOUT_S = 20.0
#: 通道上最多同时有几次请求在等。桌面动作是稀有事件，超过这个数说明调用方在灌。
MAX_INFLIGHT_REQUESTS = 8

_TRUTHY = frozenset({"1", "true", "yes", "on"})


@dataclass(frozen=True)
class DesktopExecutorConfig:
    """执行器通道的设置。默认关；显式打开却没有 token 是可见错误。"""

    enabled: bool = False
    token: str = field(default="", repr=False)
    error: str | None = None

    @property
    def configured(self) -> bool:
        return bool(self.enabled or self.error)

    @property
    def listening(self) -> bool:
        """只有凭据完整的启用态才打开 WS 监听。"""

        return self.enabled and self.error is None and bool(self.token)

    @classmethod
    def from_env(cls, *, environ: Mapping[str, str] | None = None) -> DesktopExecutorConfig:
        import os

        from sora.config import provider_env_file_settings

        env = os.environ if environ is None else environ
        file_settings = provider_env_file_settings()

        def pick(name: str) -> str:
            return (env.get(name, "") or file_settings.get(name, "")).strip()

        enabled = pick("SORA_DESKTOP_EXECUTOR_ENABLED").lower() in _TRUTHY
        token = pick("SORA_DESKTOP_EXECUTOR_TOKEN")
        if not enabled:
            return cls()
        if not token:
            return cls(enabled=True, error="missing_token")
        return cls(enabled=True, token=token)


class DesktopExecutorAdapter:
    """一条执行器连接：把 Core 的动作请求送过去，等它的结果回来。"""

    name = "desktop_executor"

    def __init__(self, config: DesktopExecutorConfig) -> None:
        self.config = config
        self._websocket: Any = None
        self._send_lock = asyncio.Lock()
        self._pending: dict[str, asyncio.Future[DesktopResult]] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self.counters = {"requests": 0, "answered": 0, "timed_out": 0, "rejected": 0}

    @property
    def connected(self) -> bool:
        return self._websocket is not None

    def _authorized(self, websocket: Any) -> bool:
        provided = str(websocket.headers.get("authorization", "")).encode("utf-8")
        expected = f"Bearer {self.config.token}".encode()
        return secrets.compare_digest(provided, expected)

    async def handle(self, websocket: Any) -> None:
        """接住执行器连接，直到它断开。"""

        await websocket.accept()
        if not self._authorized(websocket):
            await websocket.close(code=1008)
            return
        if self._websocket is not None:
            # 只允许一条执行器连接：两条会各自认为自己握着桌面，
            # 而幂等表只有一份，重放保护说不清是谁在重放。
            await websocket.close(code=1008)
            return
        self._websocket = websocket
        try:
            async for raw in websocket.iter_text():
                self._on_message(raw)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - 连接断了，等下一次重连
            logger.warning("desktop executor channel dropped", exc_info=True)
        finally:
            if self._websocket is websocket:
                self._websocket = None
            self._fail_pending("executor_disconnected")

    def _on_message(self, raw: Any) -> None:
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            logger.warning("desktop executor sent a frame that is not JSON")
            return
        if not isinstance(payload, dict):
            return
        request_id = str(payload.get("request_id") or "")
        future = self._pending.pop(request_id, None)
        if future is None or future.done():
            # 迟到的结果（已经超时的那一次）丢掉：把结果补给另一个请求会更糟。
            return
        ok = bool(payload.get("ok"))
        detail = str(payload.get("detail") or ("" if ok else "failed"))
        data = payload.get("data")
        future.set_result(
            DesktopResult(ok=ok, detail=detail, data=data if isinstance(data, dict) else {})
        )
        self.counters["answered"] += 1

    def _fail_pending(self, detail: str) -> None:
        for future in self._pending.values():
            if not future.done():
                future.set_result(DesktopResult(ok=False, detail=detail))
        self._pending.clear()

    async def request(self, action: DesktopAction) -> DesktopResult:
        """把一次动作送出去并等结果。超时与断线都返回失败结果，不抛异常。"""

        websocket = self._websocket
        if websocket is None:
            return DesktopResult(ok=False, detail="unavailable")
        if len(self._pending) >= MAX_INFLIGHT_REQUESTS:
            self.counters["rejected"] += 1
            return DesktopResult(ok=False, detail="channel_busy")
        request_id = str(uuid4())
        future: asyncio.Future[DesktopResult] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        timeout_s = (
            SCREENSHOT_TIMEOUT_S if action.kind == "screenshot" else DEFAULT_REQUEST_TIMEOUT_S
        )
        self.counters["requests"] += 1
        frame = json.dumps(
            {
                "request_id": request_id,
                "kind": action.kind,
                "payload": dict(action.payload),
                "action_id": action.action_id,
            }
        )
        try:
            async with self._send_lock:
                await websocket.send_text(frame)
            return await asyncio.wait_for(future, timeout=timeout_s)
        except TimeoutError:
            self.counters["timed_out"] += 1
            return DesktopResult(ok=False, detail="executor_timeout")
        finally:
            # 无论走哪条路径，这条 pending 都不再归这个请求：超时之后再回来的
            # 结果会被 _on_message 当成迟到丢弃，而不是补给下一次请求。
            self._pending.pop(request_id, None)

    def stats(self) -> dict[str, Any]:
        return {
            "connected": self.connected,
            "pending": len(self._pending),
            "counters": dict(self.counters),
        }
