# 播出控制（live-presence G5）：用 OBS 作播出引擎，不自建推流协议。
#
# RTMP/WHIP 的握手、编码、重连、丢帧补偿都是别人的成熟工作。这一层只做一件事：
# 让她的节目单状态变成 OBS 的场景切换。直播软件自己负责把画面送到平台。
#
# 三条纪律：
#
# * **默认关。** 没有 SORA_OBS_PASSWORD 或地址就不连。一个装了桌面陪伴的人不该因为
#   装过这个适配器就去连一个本机的播出软件。
# * **只连 loopback。** obs-websocket 在 127.0.0.1 上；一条指向别处的连接没有合法用途，
#   而它带着播出软件的控制口令。
# * **失败只降级。** OBS 没开、口令错、场景不存在，都只让「场景没切」这件事发生，
#   不影响她说话、记忆与回合。
#
# 协议形状取 obs-websocket v5：一条 WebSocket 上收发 JSON，请求带 requestId，
# 响应带 requestStatus。

from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

#: 一次请求的等待上限。OBS 卡住时不能把调用方挂在那里。
REQUEST_TIMEOUT_S = 5.0
#: 默认的 obs-websocket 地址与端口。
DEFAULT_URL = "ws://127.0.0.1:4455"

#: 分段种类到 OBS 场景名的默认映射。用户可以在设置里覆盖，这里给一份可用的默认。
DEFAULT_SCENES: dict[str, str] = {
    "open": "开场",
    "talk": "主段",
    "respond": "答疑",
    "song": "歌曲",
    "break": "休息",
}

_TRUTHY = frozenset({"1", "true", "yes", "on"})


@dataclass(frozen=True)
class ObsConfig:
    """obs-websocket 的连接设置。默认关；给了口令才连。"""

    url: str = DEFAULT_URL
    password: str = field(default="", repr=False)
    error: str | None = None

    @property
    def configured(self) -> bool:
        return bool(self.password or self.error)

    @property
    def usable(self) -> bool:
        return bool(self.password) and self.error is None

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> ObsConfig:
        from sora.config import provider_env_file_settings

        env = os.environ if environ is None else environ
        file_settings = provider_env_file_settings()

        def pick(name: str) -> str:
            return (env.get(name, "") or file_settings.get(name, "")).strip()

        password = pick("SORA_OBS_PASSWORD")
        raw_url = pick("SORA_OBS_URL") or DEFAULT_URL
        if not password:
            return cls(url=raw_url)
        if not _loopback(raw_url):
            # 显式给了地址却不是 loopback：可见错误，不去连。
            return cls(url=raw_url, error="non_loopback_url")
        return cls(url=raw_url, password=password)


def _loopback(url: str) -> bool:
    """地址是不是本机。只认 127.0.0.1 / localhost / [::1]。"""

    from urllib.parse import urlsplit

    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    return host in {"127.0.0.1", "localhost", "::1"}


def scene_for(kind: str, scenes: dict[str, str] | None = None) -> str | None:
    """分段种类对应的场景名；没有映射时返回 None（不切场景）。"""

    mapping = DEFAULT_SCENES if scenes is None else scenes
    return mapping.get(kind)


def _frame(raw: Any) -> dict[str, Any] | None:
    """把一帧解成 dict；不是 JSON 对象则 None。"""

    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _obs_auth(password: str, challenge: str, salt: str) -> str:
    """obs-websocket v5 的认证串：sha256( base64( sha256(password + salt) ) + challenge )。"""

    import base64
    import hashlib

    secret = hashlib.sha256((password + salt).encode()).digest()
    encoded = base64.b64encode(secret).decode()
    return base64.b64encode(
        hashlib.sha256((encoded + challenge).encode()).digest()
    ).decode()

class ObsController:
    """一条 obs-websocket 连接：切场景、显隐源、同步静音。"""

    def __init__(
        self,
        config: ObsConfig,
        *,
        scenes: dict[str, str] | None = None,
        connect: Any | None = None,
    ) -> None:
        self.config = config
        self._scenes = dict(DEFAULT_SCENES if scenes is None else scenes)
        self._connect = connect
        self._websocket: Any = None
        self._send_lock = asyncio.Lock()
        self._pending: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._reader: asyncio.Task[None] | None = None
        #: 握手期的帧迭代器。握手与读取循环不能同时读同一条连接。
        self._frames: Any = None
        self._counter = 0
        self.counters = {"requests": 0, "applied": 0, "failed": 0, "scene_changes": 0}
        self._current_scene: str | None = None

    @property
    def connected(self) -> bool:
        return self._websocket is not None

    @property
    def current_scene(self) -> str | None:
        return self._current_scene

    async def connect(self) -> bool:
        """建连。没有配好或连不上都返回 False，不抛。"""

        if not self.config.usable:
            return False
        try:
            if self._connect is not None:
                self._websocket = await self._connect(self.config.url)
            else:
                import websockets

                self._websocket = await websockets.connect(self.config.url)
        except Exception as exc:  # noqa: BLE001 - OBS 没开是常态
            logger.info("obs connect failed: %s", type(exc).__name__)
            return False
        # 握手在读取循环启动之前完成：Hello/Identify 是这条连接上最先的几帧，
        # 让循环去抢会与这里的 __anext__ 争同一个队列。
        try:
            if not await self._handshake():
                logger.info("obs handshake failed")
                await self.close()
                return False
            # 读取循环必须先在跑，否则第一条请求（探活）的响应会在它启动之前到达，
            # 落进一个没人收的队列，探活于是永远超时——一个连上了却「连不上」的状态。
            self._reader = asyncio.create_task(self._read_loop(), name="obs-reader")
            await asyncio.sleep(0)
            probe = await self.request("GetVersion")
        except Exception:  # noqa: BLE001 - 建连阶段任何异常都只降级
            logger.info("obs connect failed during handshake/probe", exc_info=True)
            await self.close()
            return False
        if not probe.get("ok"):
            # 探活失败必须断开：留一条废连接会让 connected 为真，同步与警报
            # 每一步都对着它发请求，而读数上说「连上了」。
            logger.info("obs version probe failed")
            await self.close()
            return False
        return True

    async def _read_loop(self) -> None:
        try:
            # 复用握手期那个迭代器：同一条连接上不能开两个迭代器，否则第二个
            # 会与第一个争同一批帧。
            iterator = self._frames
            if iterator is None:
                iterator = self._websocket.__aiter__()
                self._frames = iterator
            async for raw in iterator:
                self._on_frame(raw)
        except asyncio.CancelledError:
            pass
        except Exception:  # noqa: BLE001 - 连接断了，等下一次
            logger.info("obs connection dropped", exc_info=True)
        finally:
            self._websocket = None
            for future in self._pending.values():
                if not future.done():
                    future.set_result({"ok": False, "error": "disconnected"})
            self._pending.clear()

    async def _handshake(self) -> bool:
        """obs-websocket v5 的握手：服务端先发 Hello(op 0)，客户端回 Identify(op 1)，
        再等 Identified(op 2)。不完成这三步时服务端不处理任何请求——只发请求的实现
        在真实 OBS 上会一直超时。
        """

        websocket = self._websocket
        if websocket is None:
            return False
        try:
            hello_raw = await asyncio.wait_for(self._next_frame(), timeout=REQUEST_TIMEOUT_S)
        except TimeoutError:
            logger.info("obs handshake: no hello")
            return False
        hello = _frame(hello_raw)
        if hello is None or hello.get("op") != 0:
            return False
        body = hello.get("d") if isinstance(hello.get("d"), dict) else {}
        identify: dict[str, Any] = {"rpcVersion": int(body.get("rpcVersion") or 1)}
        if self.config.password:
            # v5 用 challenge + salt 做 sha256 base64 认证；不发送口令明文。
            challenge = body.get("authentication")
            if isinstance(challenge, dict):
                identify["authentication"] = _obs_auth(
                    self.config.password,
                    str(challenge.get("challenge") or ""),
                    str(challenge.get("salt") or ""),
                )
        await websocket.send(json.dumps({"op": 1, "d": identify}))
        try:
            identified_raw = await asyncio.wait_for(
                self._next_frame(), timeout=REQUEST_TIMEOUT_S
            )
        except TimeoutError:
            logger.info("obs handshake: no identified")
            return False
        identified = _frame(identified_raw)
        return identified is not None and identified.get("op") == 2

    async def _next_frame(self) -> Any:
        """在读取循环启动之前，握手期自己取帧。

        websockets 的客户端连接是异步可迭代对象，但它本身没有 __anext__：握手期
        要显式取一个迭代器，否则真实连接上第一步就抛 AttributeError。
        """

        iterator = self._frames
        if iterator is None:
            iterator = self._websocket.__aiter__()
            self._frames = iterator
        return await iterator.__anext__()

    def _on_frame(self, raw: Any) -> None:
        payload = _frame(raw)
        if payload is None:
            return
        # obs-websocket v5 把请求响应放在 op 7 的 "d" 里：{"op":7,"d":{...}}。
        # 读顶层会让每一次请求都配不上对，全部超时——一个连上了却「连不上」的状态。
        body = payload.get("d")
        if not isinstance(body, dict):
            return
        request_id = str(body.get("requestId") or "")
        future = self._pending.pop(request_id, None)
        if future is None or future.done():
            return
        status = body.get("requestStatus") or {}
        ok = bool(status.get("result"))
        future.set_result(
            {
                "ok": ok,
                "error": status.get("comment") if not ok else None,
                # 读接口的答案在 responseData 里（场景列表、当前场景、输入源）。
                # 丢掉它会让 GetSceneList 之类的请求成功却什么都拿不到。
                "data": body.get("responseData") or {},
            }
        )

    async def request(
        self, request_type: str, data: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """发一条请求并等响应。断线、超时、拒绝都返回 ok=False。

        公开而不私有：这是一个 obs-websocket 客户端，读接口（场景列表、当前场景、
        输入源）的答案是调用方要用的数据。把唯一的出口藏起来只会让调用方去够
        私有名字。
        """

        websocket = self._websocket
        if websocket is None:
            return {"ok": False, "error": "not_connected"}
        self._counter += 1
        request_id = f"sora-{self._counter}"
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        frame: dict[str, Any] = {
            "op": 6,
            "d": {"requestType": request_type, "requestId": request_id},
        }
        if data:
            frame["d"]["requestData"] = data
        self.counters["requests"] += 1
        try:
            try:
                async with self._send_lock:
                    await websocket.send(json.dumps(frame))
            except Exception:  # noqa: BLE001 - 发送失败就是断线，按契约返回而不是抛
                self.counters["failed"] += 1
                logger.info("obs send failed")
                return {"ok": False, "error": "disconnected"}
            try:
                result = await asyncio.wait_for(future, timeout=REQUEST_TIMEOUT_S)
            except TimeoutError:
                self.counters["failed"] += 1
                return {"ok": False, "error": "timeout"}
        finally:
            self._pending.pop(request_id, None)
        if result.get("ok"):
            self.counters["applied"] += 1
        else:
            self.counters["failed"] += 1
        return result

    async def switch_scene(self, kind: str) -> dict[str, Any]:
        """按分段种类切场景。没有映射或已经在那个场景时什么都不做。"""

        scene = scene_for(kind, self._scenes)
        if scene is None:
            return {"ok": False, "error": "no_scene_for_kind"}
        if scene == self._current_scene:
            return {"ok": True, "error": None, "scene": scene, "unchanged": True}
        result = await self.request("SetCurrentProgramScene", {"sceneName": scene})
        if result.get("ok"):
            self._current_scene = scene
            self.counters["scene_changes"] += 1
        return {**result, "scene": scene}

    async def set_source_visible(self, *, scene: str, source: str, visible: bool) -> dict[str, Any]:
        """显隐一个源（叠图层、字幕）。场景不存在时 OBS 自己拒绝。"""

        return await self.request(
            "SetSceneItemEnabled",
            {"sceneName": scene, "sourceName": source, "sceneItemEnabled": bool(visible)},
        )

    async def set_muted(self, *, source: str, muted: bool) -> dict[str, Any]:
        """同步她的音频源静音。与本机播放是两件事：本机扬声器不受影响。"""

        return await self.request(
            "SetInputMute", {"inputName": source, "inputMuted": bool(muted)}
        )

    async def close(self) -> None:
        reader, self._reader = self._reader, None
        websocket, self._websocket = self._websocket, None
        if reader is not None:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
        if websocket is not None:
            try:
                await websocket.close()
            except Exception:  # noqa: BLE001 - 关闭失败无所谓
                pass

    def status(self) -> dict[str, Any]:
        return {
            "configured": self.config.configured,
            "usable": self.config.usable,
            # 配置层的问题（例如地址不是本机）要能被读到：它只在这里出现。
            "error": self.config.error,

            "connected": self.connected,
            "scene": self._current_scene,
            "scenes": dict(self._scenes),
            "counters": dict(self.counters),
        }
