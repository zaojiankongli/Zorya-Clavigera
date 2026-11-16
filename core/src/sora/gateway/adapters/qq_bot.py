"""QQ 官方机器人**传输层**：取 token、连 WS、心跳、重连、REST 发回复。

方向与职责
----------
现有网关是**被动 HTTP 入口**（bridge 主动 POST ``/v1/messages``）。QQ 官方反过来：
事件由 QQ 推到我们的 WS 上，回复由我们用 REST 发回去。所以本适配器**出站**，
并且**不经过本地 loopback 监听器**，而是进程内直接调
``LocalChannelGateway.submit()``（切片文档 §2.2）：

- 免去 loopback token（QQ 凭据不进 URL、不进环境变量、不进日志）；
- 直接复用既有的 claim / 去重 / 并发上限 / deferred 停车语义；
- 「记忆共享、会话历史按 route 隔离」由既有的
  ``route_key(channel, account_id, sender_id, conversation_key)`` 保证——
  适配器不碰记忆作用域（这是本仓库既有契约，不是本片新建的）。

所有 QQ 线上帧形状都来自 ``qq_protocol``；本模块只管「怎么把帧运来运去」。
因此协议写错时改 ``qq_protocol.py``，连接/重连写错时改这里。

密钥纪律（硬约束）
------------------
- app_secret / access_token 只出现在**请求体/请求头**里，绝不进日志、绝不进
  IPC 载荷、绝不进 ``status()``。``status()`` 只报计数与**错误码**（不是异常文本，
  异常文本可能带上 URL 或响应体）。
- ``app_id`` 与 openid 同属身份标识，状态里依然**不出现明文**：
  ``status()`` 只报授权发件人**个数**，不报是谁。这样 R12 的结构性保证就是
  「适配器状态里根本没有承载密钥/openid 的字段」。

协议事实的来源（2026-10-16 更新，勿删）
---------------------------------------
本模块顶部的常量已对照 QQ 官方文档核对（用户提供 ``bot.q.qq.com`` 链接）：

**已按官方文档确认**：

- 两个主机是**分开的**：业务 OpenAPI（取网关地址、发消息）在
  ``api.sgroup.qq.com``，而**取 access token 在独立的** ``api.bot.qq.com``
  （``access-token.html``）——早期实现把 token 打成相对路径、拼到业务流程基址上，
  这是本片修正的实质错误之一；
- token 请求体 ``{"appId", "clientSecret"}``，返回 ``access_token`` /
  ``expires_in``（``access-token.html``）；
- **token 失败时 HTTP 仍是 200**，要靠响应体 ``code`` 判断（``access-token.html``
  原文：「即使调用失败，HTTP 返回码仍为 200。请优先依据 code 判断」）；
- 鉴权头前缀 ``QQBot {AccessToken}``（``url_get.html``）；
- 被动回复有**次数上限**：单聊 4 次 / 群聊 5 次（``message/overview.html``）。

**仍是可配的推断**：``GATEWAY_PATH``（``/gateway``）在文档里以完整 URL 形式给出，
这里保留为路径常量。**真实 QQ 号收发仍未验收**：全部用例只打本地假服务
（``127.0.0.1``），不依赖真凭据，也不证明真实 QQ 可用。
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections import OrderedDict
from collections.abc import Mapping
from contextlib import suppress
from typing import TYPE_CHECKING, Any

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from sora.gateway.adapters.media_fetch import AttachmentFetcher, MediaFetchError
from sora.gateway.adapters.qq_protocol import (
    EVENT_C2C,
    INTENTS_DEFAULT,
    MAX_QQ_TEXT_CHARS,
    OP_DISPATCH,
    OP_HEARTBEAT,
    OP_HEARTBEAT_ACK,
    OP_HELLO,
    OP_INVALID_SESSION,
    OP_RECONNECT,
    Hello,
    ProtocolError,
    event_delivery_key,
    event_media_sources,
    event_sender,
    event_text,
    event_to_message,
    heartbeat_frame,
    identify_frame,
    parse_frame,
    parse_hello,
    passive_reply_limit,
    send_body,
    send_path,
    split_reply_capped,
)
from sora.gateway.config import IncomingMessage, QqBotConfig
from sora.gateway.http import GatewayError
from sora.gateway.store import route_key

if TYPE_CHECKING:
    from sora.gateway.service import LocalChannelGateway

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    """当前时刻的 ISO 字符串（带时区）。识别表按它排序与判断「最近」。"""

    from datetime import datetime

    return datetime.now().astimezone().isoformat()

# ---------------------------------------------------------------------------
# 端点与鉴权方案 —— 已按官方文档确认，见模块 docstring。
# ``TOKEN_PATH`` 打的是**独立的 token 主机**（``config.token_base``），不是
# ``config.api_base``；``GATEWAY_PATH`` 才走业务 OpenAPI。
# ---------------------------------------------------------------------------
TOKEN_PATH = "/app/getAppAccessToken"
GATEWAY_PATH = "/gateway"
AUTH_SCHEME = "QQBot"

# Token 业务错误码（access-token.html）：HTTP 200 也可能带着它们回来。
# 只映射成我们自己的错误码，**不把 message 文本带进日志/状态**（官方也说
# message 仅供人工排查）。
TOKEN_CODE_RATE_LIMITED = 100001
TOKEN_CODE_APPID_INVALID = 100007
TOKEN_CODE_INVALID_SECRET = 100016
TOKEN_CODE_BOT_MISSING = 10004

# 回复补发间隔：submit 的 202 是「收下了、还没答完」，桥接方的文档化契约是
# **重复同一请求**（幂等，不会重复开跑），不是换一个 id 重试。
RESEND_INTERVAL_S = 1.0
# 单条消息最多等多久的回复（QQ 官方被动回复窗口有限，超时就放弃并计数）。
REPLY_TIMEOUT_S = 90.0
RECONNECT_INITIAL_S = 1.0
RECONNECT_MAX_S = 60.0

# 配对窗口内最多记住几个陌生 openid。有界是硬要求：没有上限的话，任何人在
# 窗口开着时刷消息都能把内存撑起来；4 个足够用户认出自己（一般是 1 个）。
PAIRING_CANDIDATE_LIMIT = 4


class _SessionFailure(Exception):
    """一次会话失败。只带**错误码**，不带异常文本（可能含 URL/响应体）。"""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class QqBotAdapter:
    """QQ 官方机器人适配器：出站 WS 收事件 → ``gateway.submit()`` → REST 发回复。

    ``_phase`` 是适配器自己的连接态，与 ``LocalChannelGateway.state``（那个说的是
    loopback 监听器）是两件事：

    ``disabled``（没凭据）| ``idle``（有凭据、未启动）| ``connecting`` |
    ``connected`` | ``error``（最后一次会话失败，仍在退避重连）| ``stopped``。
    """

    name = "qq"

    def __init__(
        self,
        gateway: LocalChannelGateway,
        config: QqBotConfig,
        *,
        resend_interval_s: float = RESEND_INTERVAL_S,
        reply_timeout_s: float = REPLY_TIMEOUT_S,
        reconnect_initial_s: float = RECONNECT_INITIAL_S,
        reconnect_max_s: float = RECONNECT_MAX_S,
        media_fetcher: AttachmentFetcher | None = None,
    ) -> None:
        self.gateway = gateway
        self.config = config
        self._resend_interval_s = resend_interval_s
        self._reply_timeout_s = reply_timeout_s
        self._reconnect_initial_s = reconnect_initial_s
        self._reconnect_max_s = reconnect_max_s

        self._phase = "idle" if config.enabled else ("error" if config.error else "disabled")
        self.last_error: str | None = config.error
        self.connected = False
        self.attempts = 0
        self.events_seen = 0
        self.accepted_messages = 0
        self.rejected_messages = 0
        self.sent_messages = 0
        self.unanswered_messages = 0
        # Reply shards dropped because the passive-reply cap was reached.
        # A count only -- never the dropped text.
        self.truncated_messages = 0
        # Openids seen while the pairing window was open. Bounded, deduped,
        # oldest-evicted. Only meaningful while ``config.pairing`` is true; the
        # status accessor refuses to expose them once it is off.
        self.pairing_candidates: OrderedDict[str, None] = OrderedDict()

        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()
        self._client: httpx.AsyncClient | None = None
        self._last_seq: int | None = None
        # Set by `_receive_loop` on every `op=11`; waited on by `_heartbeat_loop`.
        # A socket can die in ways the OS never reports (NAT timeout, partition,
        # a wedged peer), and then the socket stays open and frames go nowhere.
        # Sending heartbeats unconditionally meant the adapter kept reporting
        # `connected: true` while deaf -- she looked online and every message the
        # person sent vanished. The ACK is the only evidence the peer is alive.
        self._heartbeat_ack = asyncio.Event()
        self._inflight: dict[tuple[str, str], IncomingMessage] = {}
        # 媒体在途集：同一条事件的两次投递都还在跑时，第二次不再下载。
        self._media_inflight: set[tuple[str, str]] = set()
        # 写观众识别的后台任务单独一组：收尾时等它们完成而不是取消，
        # 关闭之后还写一条会让「来过几次」比实际多。
        self._viewer_tasks: set[asyncio.Task[None]] = set()
        # (conversation_key, message_id) already delivered to QQ. QQ re-pushes
        # events after a gateway resume, and the platform message id is the
        # stable identity: a replay must not produce a second chat bubble even
        # though Core's claim already stops a second *run*. Bounded so a
        # long-lived adapter cannot grow without limit; insertion order evicts.
        self._delivered: OrderedDict[tuple[str, str], None] = OrderedDict()
        self._delivered_limit = 4096
        self.duplicate_messages = 0
        # 入站图片的下载口。默认就是带防护的那一个（只允许 https + 全局可路由
        # 地址）；测试注入 `allow_private_hosts=True` 的实例去打本机假服务。
        self._media_fetcher = media_fetcher or AttachmentFetcher()
        # 取回来的图片字节没能变成引用的条数（下载失败、存储不可用）。
        self.dropped_attachments = 0

    # -- 生命周期 ---------------------------------------------------------

    def status(self) -> dict[str, Any]:
        """适配器态。**结构上不含密钥/access token/末端地址**，只含计数与错误码。

        ``pairing_candidates`` 是唯一的例外，而且是有意的、用户自己按开关换来的一次性
        披露：用户开启配对就是为了知道自己的 openid。它只在 ``pairing=True`` 时非空，
        关闭时**恒为 ``[]``**（避免「关掉的窗口还记得谁来过」变成隐形留存）；载荷只走
        ADR-06 的 loopback 已鉴权 WS，不写日志。
        """
        pairing = self.config.pairing
        return {
            "name": self.name,
            "configured": self.configured,
            "enabled": self.config.enabled,
            "state": self._phase,
            "connected": self.connected,
            "error": self.last_error,
            "sandbox": self.config.sandbox,
            # 授权发件人的**个数**，不是名单：名单里的 openid 不进状态。
            "authorized_senders": len(self.config.allowed_senders),
            # 配对窗口（显式开关，默认关）。开着就诚实标记，且不谎称已有授权者。
            "pairing": pairing,
            "pairing_candidates": list(self.pairing_candidates) if pairing else [],
            "attempts": self.attempts,
            "events_seen": self.events_seen,
            "accepted_messages": self.accepted_messages,
            "rejected_messages": self.rejected_messages,
            "duplicate_messages": self.duplicate_messages,
            "sent_messages": self.sent_messages,
            "unanswered_messages": self.unanswered_messages,
            "truncated_messages": self.truncated_messages,
            # 取不到或存不下的入站图片条数。计数而已，不做内容留存。
            "dropped_attachments": self.dropped_attachments,
        }

    @property
    def configured(self) -> bool:
        """用户是否**尝试**配置过这个适配器（凭据或一个明确的配置错误）。

        零凭据既不是启用也不是错误，所以 ``native_adapters`` 不会出现 ``qq``
        （R11）；而「有凭据但形状不对」必须**可见**，否则用户只能看到沉默。
        """
        return self.config.configured

    def mark_unavailable(self, code: str) -> None:
        """共享存储不可用：有凭据但连 Core 都提交不了，如实拒绝启动。

        不启动会话是诚实的：连 claim 表都没有时，连上 WS 只会把每条事件丢在
        地上，而用户会以为 QQ 通了。
        """
        self.last_error = code
        self._phase = "error"

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def start(self) -> None:
        if self._task is not None or not self.config.enabled or self._stop.is_set():
            return
        self._task = asyncio.create_task(self._run_forever(), name="qq-bot-adapter")

    async def close(self) -> None:
        """停止会话、取消在途请求、关掉 HTTP 客户端。可重复调用。

        顺序有讲究：**先**取消在途回合、**再**取消会话任务。反过来的话，任务被
        取消时 ``_handle_event`` 的 ``finally`` 已经把这条 inflight 摘掉了，那个
        Core 回合就没人认领了（它会继续跑完，而回复永远发不出去）。
        """
        self._stop.set()
        await self._cancel_inflight()
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await task
        pending = list(self._viewer_tasks)
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        self._viewer_tasks.clear()
        client, self._client = self._client, None
        if client is not None:
            with suppress(Exception):
                await client.aclose()
        self.connected = False
        if self.config.enabled:
            self._phase = "stopped"

    async def _cancel_inflight(self) -> None:
        """把还在 Core 里跑的回合停掉——复用网关既有的 ``cancel()``。

        适配器退出时不留下无人认领的 run：用户看到的是「这次没答完」；
        一个后台默默跑完却永远发不出去的回合（缓存/进程都可能是最后一眼）。
        """
        inflight, self._inflight = list(self._inflight.values()), {}
        for message in inflight:
            with suppress(GatewayError, Exception):
                await self.gateway.cancel(message, self.config.app_id)

    def _spawn_viewer_note(self, *, sender: str) -> None:
        """观众识别（G7）：只有真的被接纳才记一次出现。

        走到这里的消息已经过了授权、两层判重与形状校验。官方 QQ 的事件
        不带昵称，display_name 留空——登记表不会用空名抹掉已知的名字。
        openid 进这张表与进配对候选是同一类身份标识，且同样只在
        SORA_AUDIENCE_MEMORY 明确打开时才写。
        """

        viewers = getattr(self.gateway, "viewers", None)
        if viewers is None or not getattr(viewers, "enabled", False):
            return
        task = asyncio.create_task(
            self._note_viewer(viewers, sender=sender), name="qq-viewer-note"
        )
        self._viewer_tasks.add(task)
        task.add_done_callback(self._viewer_tasks.discard)

    async def _note_viewer(self, viewers: Any, *, sender: str) -> None:
        """记一次出现。写库失败只记日志：识别是加分项，不该影响收消息。"""

        try:
            await viewers.note(platform="qq", sender=sender, now=_now_iso())
        except Exception:  # noqa: BLE001 - 识别坏了不影响聊天
            logger.warning("viewer note failed", exc_info=True)

    # -- 会话循环 ---------------------------------------------------------

    async def _run_forever(self) -> None:
        backoff = self._reconnect_initial_s
        while not self._stop.is_set():
            self.attempts += 1
            try:
                await self._session()
                backoff = self._reconnect_initial_s
            except asyncio.CancelledError:
                raise
            except _SessionFailure as exc:
                self._fail(exc.code)
            except (WebSocketException, OSError, TimeoutError) as exc:
                self._fail("connection_lost", exc)
            except ProtocolError as exc:
                self._fail("protocol_error", exc)
            except Exception as exc:  # noqa: BLE001 - 一次会话失败不许掀翻适配器
                self._fail("unexpected_error", exc)
            self.connected = False
            if self._stop.is_set():
                return
            # A clean close (the platform asked us to reconnect) is not an
            # error: last_error stays None and the phase goes back to
            # "connecting", never a stale "connected" while the socket is gone.
            self._phase = "error" if self.last_error else "connecting"
            await self._sleep(backoff)
            backoff = min(backoff * 2, self._reconnect_max_s)

    async def _sleep(self, seconds: float) -> None:
        """可被 ``close()`` 打断的等待（退避期间退出不该等满一个周期）。"""
        with suppress(TimeoutError):
            async with asyncio.timeout(seconds):
                await self._stop.wait()

    def _fail(self, code: str, exc: BaseException | None = None) -> None:
        self.last_error = code
        self._phase = "error"
        # 只记异常**类名**：异常文本可能带上 URL / 响应体，而请求体里有密钥。
        logger.debug(
            "qq adapter session failed code=%s exc=%s",
            code,
            type(exc).__name__ if exc is not None else "none",
        )

    async def _session(self) -> None:
        """一次 WS 会话：取 token → 取网关地址 → 连 → 心跳 → 收事件。"""
        self._phase = "connecting"
        if self._client is None:
            # trust_env=False：token 与网关地址的请求不该被环境代理
            # 截走——api_base 由用户显式配置（测试里是本机假平台），
            # 凭据也不该经过系统代理。
            self._client = httpx.AsyncClient(
                base_url=self.config.api_base,
                timeout=httpx.Timeout(10.0),
                trust_env=False,
            )
        token = await self._access_token()
        url = await self._gateway_url(token)
        self._last_seq = None
        async with connect(url, proxy=None, open_timeout=15) as ws:
            hello = await self._wait_for_hello(ws)
            self.connected = True
            self.last_error = None
            self._phase = "connected"
            await ws.send(
                json.dumps(identify_frame(token=f"{AUTH_SCHEME} {token}", intents=INTENTS_DEFAULT))
            )
            heartbeat = asyncio.create_task(
                self._heartbeat_loop(ws, hello.heartbeat_interval_ms / 1000.0)
            )
            # The receive loop blocks on a socket that may already be dead, so a
            # heartbeat failure cannot just sit in its own task -- the `finally`
            # below would swallow it and nothing would ever notice. Race them:
            # the first to finish ends the session, and if it was the heartbeat
            # that failed, its `_SessionFailure` is what propagates.
            receive = asyncio.create_task(self._receive_loop(ws, token))
            try:
                done, _pending = await asyncio.wait(
                    {receive, heartbeat}, return_when=asyncio.FIRST_COMPLETED
                )
                for task in done:
                    task.result()
            finally:
                # Cancel both: whichever one is still blocked is done with this
                # socket, and leaving it pending leaks a task per reconnect.
                for task in (receive, heartbeat):
                    task.cancel()
                    with suppress(asyncio.CancelledError, Exception):
                        await task
        self.connected = False

    async def _wait_for_hello(self, ws: Any) -> Hello:
        """Read until the ``op=10`` Hello arrives (bounded).

        Do not assume Hello is the very first frame: the adapter must not hand
        some other frame to ``parse_hello`` and turn a healthy connection into
        a permanent "invalid heartbeat_interval" retry loop. Anything that
        arrives before Hello is dropped -- not identified yet means the
        platform should not be dispatching events to us anyway -- and the wait
        is bounded so a silent socket cannot wedge the session.
        """
        try:
            async with asyncio.timeout(15):
                while True:
                    frame = parse_frame(await ws.recv())
                    if frame["op"] == OP_HELLO:
                        return parse_hello(frame)
        except TimeoutError as exc:
            raise _SessionFailure("hello_timeout") from exc

    async def _access_token(self) -> str:
        """取 access token —— 打**独立的 token 主机**，并查业务 ``code``。

        官方明确：这个接口的业务错误走响应体 ``code``，**HTTP 仍是 200**。只查
        HTTP 状态会把「appid/secret 错了」误报成「响应格式不对」（``token_malformed``），
        既不诚实也会让联调找错方向。这里把 ``code`` 映射成我们自己的错误码：
        频率限制是可重试类，其余是凭证类拒绝。``message`` 文本不落日志、不进状态。
        """
        assert self._client is not None
        try:
            # Separate host from the business OpenAPI base: the token endpoint is
            # api.bot.qq.com, not api.sgroup.qq.com (access-token.html).
            response = await self._client.post(
                f"{self.config.token_base}{TOKEN_PATH}",
                json={"appId": self.config.app_id, "clientSecret": self.config.app_secret},
            )
        except httpx.HTTPError as exc:
            raise _SessionFailure("token_request_failed") from exc
        if response.status_code != 200:
            raise _SessionFailure("token_rejected")
        try:
            payload = response.json()
        except ValueError as exc:
            raise _SessionFailure("token_malformed") from exc
        if not isinstance(payload, Mapping):
            raise _SessionFailure("token_malformed")
        code = payload.get("code")
        if isinstance(code, bool) or not isinstance(code, str | int):
            code = None
        if code is not None:
            # A business error inside a 200. Never surface `message`.
            raise _SessionFailure(
                "token_rate_limited" if str(code) == str(TOKEN_CODE_RATE_LIMITED)
                else "token_rejected"
            )
        token = payload.get("access_token")
        if not isinstance(token, str) or not token:
            raise _SessionFailure("token_malformed")
        return token

    async def _gateway_url(self, token: str) -> str:
        assert self._client is not None
        try:
            response = await self._client.get(
                GATEWAY_PATH, headers={"Authorization": f"{AUTH_SCHEME} {token}"}
            )
        except httpx.HTTPError as exc:
            raise _SessionFailure("gateway_request_failed") from exc
        if response.status_code != 200:
            raise _SessionFailure("gateway_rejected")
        try:
            url = response.json().get("url")
        except ValueError as exc:
            raise _SessionFailure("gateway_malformed") from exc
        if not isinstance(url, str) or not url.startswith(("ws://", "wss://")):
            raise _SessionFailure("gateway_malformed")
        return url

    async def _heartbeat_loop(self, ws: Any, interval_s: float) -> None:
        """Send heartbeats, and **require an answer** (``op=11``).

        The official protocol expects the client to notice when heartbeats stop
        being acknowledged. Sending without checking was the defect: a socket
        that died silently (NAT timeout, partition, wedged peer) keeps `send()`
        succeeding into the void, so `connected` stayed True and the adapter went
        deaf while looking healthy.

        On a missed ACK the loop raises `_SessionFailure("heartbeat_timeout")`,
        which `_session` lets escape -- unwinding the receive loop and handing
        the socket back to `_run_forever` for a reconnect.

        The ACK is consumed *before* each sleep, so a late ACK from the previous
        interval cannot be counted twice.
        """
        while True:
            await asyncio.sleep(interval_s)
            self._heartbeat_ack.clear()
            await ws.send(json.dumps(heartbeat_frame(last_seq=self._last_seq)))
            try:
                async with asyncio.timeout(interval_s):
                    await self._heartbeat_ack.wait()
            except TimeoutError as exc:
                raise _SessionFailure("heartbeat_timeout") from exc

    async def _receive_loop(self, ws: Any, token: str) -> None:
        async for raw in ws:
            frame = parse_frame(raw)
            op = frame["op"]
            if isinstance(frame.get("s"), int):
                self._last_seq = frame["s"]
            if op == OP_DISPATCH:
                self.events_seen += 1
                await self._handle_event(frame, token)
            elif op == OP_HEARTBEAT:
                # 服务端要求立刻心跳（Discord 同构形状）。
                await ws.send(json.dumps(heartbeat_frame(last_seq=self._last_seq)))
            elif op in {OP_RECONNECT, OP_INVALID_SESSION}:
                # 重连：丢掉序号，重新握手（invalidate 时服务端会漏事件，
                # 但网关的 claim 去重保证重放不会重复开跑，`_already_replied`
                # 保证重放也不会重复**发出**同一个气泡——claim 只挡 run，
                # 回复文本还得单独挡一次）。
                if op == OP_INVALID_SESSION:
                    self._last_seq = None
                return
            elif op in {OP_HELLO, OP_HEARTBEAT_ACK}:
                if op == OP_HEARTBEAT_ACK:
                    # The only proof the peer is still there. Ignoring it used to
                    # mean a silently-dead socket never got noticed.
                    self._heartbeat_ack.set()
                continue
            else:
                # 未知 opcode 不掀翻接收循环：客户端可能比服务端旧。
                logger.debug("qq adapter ignoring unknown opcode %s", op)

    # -- 事件 → Core → 回复 ------------------------------------------------

    @staticmethod
    def _reply_route(event: dict[str, Any], message: IncomingMessage) -> tuple[str, str]:
        """发送端点按事件类型分流（单聊按人、群按群）。

        ``event_to_message`` 只认这两种事件，所以这里是全覆盖的；单聊的 target
        就是 ``conversation_key``（= user_openid），群的 target 是
        ``conversation_key``（= group_openid）。群消息**只回 @ 机器人的那些**——
        ``event_to_message`` 已经把非 @ 事件挡在门外。
        """
        if event.get("t") == EVENT_C2C:
            return "c2c", message.conversation_key
        return "group", message.conversation_key

    async def _collect_attachments(self, event: dict[str, Any]) -> list[dict[str, Any]]:
        """把事件里的图片取回来、写进对象仓，返回可挂在消息上的引用。

        取不到的那一条只计数、不中断：一张图下载失败不该让整条消息消失。
        全部取不到且没有文本时，调用方会因为「既没文本也没附件」把事件判为
        无效——诚实的结果如此，不给对方编一句话。
        """

        refs: list[dict[str, Any]] = []
        for source in event_media_sources(event):
            try:
                data = await self._media_fetcher.fetch(source.url)
            except MediaFetchError as exc:
                self.dropped_attachments += 1
                logger.debug("qq adapter could not fetch an attachment: %s", exc.code)
                continue
            except Exception as exc:  # noqa: BLE001 - 一张图的意外不该掀翻会话
                # fetch 的异常面已收口到 MediaFetchError；这里是最后一道网
                # （对端内容触发的任何意外形状），承诺「取不到只计数不中断」。
                self.dropped_attachments += 1
                logger.debug(
                    "qq adapter could not fetch an attachment: %s", type(exc).__name__
                )
                continue
            ref = await self.gateway.store_asset(data, media_type=source.media_type)
            if ref is None:
                self.dropped_attachments += 1
                logger.debug("qq adapter could not store an attachment")
                continue
            refs.append({**ref, "alt": ""})
        return refs

    async def _handle_event(self, event: dict[str, Any], token: str) -> None:
        # 顺序是安全要求：先认出发件人，再决定要不要去取它的图片。未授权的
        # openid 连一次下载都不该触发。
        sender = event_sender(event)
        if sender is None:
            self.rejected_messages += 1
            return
        if not self.config.allows(sender):
            # 未授权 openid 不进 Core（R10）：不 submit、不写库、不落记忆。
            # 日志里也不写 openid 明文。
            self.rejected_messages += 1
            if self.config.pairing:
                # 配对窗口：把这个 openid 记成**候选**，好让用户在桌面上一键采纳。
                # 仍然只是候选——绝不自动信任（本片的安全核心）。
                self._remember_pairing_candidate(sender)
            logger.debug("qq adapter rejected an unauthorized sender")
            return
        # 先判重再下载：重放后平台会重推旧事件，重复的那条连一次图片下载
        # 都不该触发——否则每次重推都会白取一段字节、在对象仓里留下一条
        # 没有任何消息行引用的活跃资产。判重靠进程内的 `_delivered`：同进程
        # 重放完整覆盖；跨重启的重推由 submit 的 duplicate 分支拦下回复，
        # 但字节仍会取一次（对象仓按内容寻址，重复的只是引用行）——彻底
        # 免下载需要持久化的媒体级判重，见 triage 延后清单。
        delivery_key = event_delivery_key(event)
        if delivery_key is not None and delivery_key in self._delivered:
            self.duplicate_messages += 1
            self._delivered.move_to_end(delivery_key)
            return
        # 先做文本侧校验（event_text 与 event_to_message 共用同一份规则）：
        # 文本非法的事件无论如何都会被拒收，不让「必然被拒收的消息」先把
        # 图片写进对象仓再变成无引用资产；空文本是纯图片消息的常态，放行
        # 去下载，有效性由第二轮带附件的构造判定。
        if event_text(event) is None:
            self.rejected_messages += 1
            return
        if delivery_key is not None:
            # 在途去重：同一条事件上一次投递还在跑（或投递失败未 remember）
            # 时又被重推，两次各自下载会写出两份相同资产。
            # 边界：当前接收循环是单会话单任务串行（_receive_loop 的唯一
            # await 点串过 _handle_event，_media_inflight 在同一函数的 finally
            # 里摘除），所以这条分支在线档上不可达；它守的是**将来接收改成
            # 并发**（或出现第二个调用点）时的形状——命中时按重复投递处理：
            # 不下载、不 submit、也不写 _delivered，平台对未确认的事件会
            # 重推，消息不会被丢，只是这一次不重复付下载与回合的成本。
            if delivery_key in self._media_inflight:
                self.duplicate_messages += 1
                return
            self._media_inflight.add(delivery_key)
        try:
            attachments = await self._collect_attachments(event)
            message = event_to_message(
                event, account_id=self.config.app_id, attachments=attachments
            )
        finally:
            if delivery_key is not None:
                self._media_inflight.discard(delivery_key)
        if message is None:
            # 未知类型 / 既没文本也没取到图片：不产生空信封。（文本侧脏数据
            # 已在上面拦下，这里只剩附件全取不到的组合。）
            self.rejected_messages += 1
            return
        self.accepted_messages += 1
        kind, target = self._reply_route(event, message)
        key = (message.conversation_key, message.message_id)
        if key in self._delivered:
            # Already answered and sent: a resumed gateway re-pushes old events.
            self.duplicate_messages += 1
            self._delivered.move_to_end(key)
            return
        self._spawn_viewer_note(sender=message.sender_id)
        self._inflight[key] = message
        try:
            answer = await self._answer(message)
        finally:
            self._inflight.pop(key, None)
        if answer is None:
            self.unanswered_messages += 1
            return
        reply, duplicate = answer
        if duplicate:
            # Core says this message was already processed and hands back the
            # reply it produced then. `_delivered` is process-local and died with
            # the old process, so this is how a replay across a **restart** is
            # spotted -- and a restart is now routine (adopting a pairing openid
            # triggers one), so this is the common path, not a corner case.
            #
            # `duplicate` alone must NOT skip the send: Core's run can complete
            # while the bubble never reached QQ (the platform rejected the send).
            # Sending again is exactly right then -- the reader never saw it. Only
            # an actual send record justifies staying quiet.
            self.duplicate_messages += 1
            if await self._was_sent(message):
                self._remember(key)
                return
        sent = await self._send_reply(
            kind=kind, target=target, token=token, message=message, reply=reply
        )
        if not sent:
            # Do NOT remember a reply the platform refused. `_delivered` is what
            # suppresses the next delivery of this same event, so recording a
            # failed send as delivered turns a transient 429 into "she silently
            # never answers": QQ re-pushes the event and the adapter eats it.
            return
        await self._record_sent(message)
        self._remember(key)

    async def _was_sent(self, message: IncomingMessage) -> bool:
        """这条回复**是不是已经交到平台手上**（跨进程也算）。

        ``status = 'completed'`` 不算数：它说的是「Core 的回合跑完了」，而平台可以
        在回合完成之后才拒绝发送。重放时这两件事必须分开——「已经发过」要跳过
        （否则重复气泡），「回合完成但没发出去」要补发（否则她的话永远不出现）。

        查询失败返回 ``False``（宁可多发一次，不可漏回一条）。
        """
        try:
            route = route_key(message, self.config.app_id)
            return await self.gateway.store.reply_was_sent(route, message.message_id)
        except Exception:
            # 读不到发送记录就按「没发过」处理：重启后可能多发一次气泡，
            # 而重复的成因只能从这条警告里看出来。
            logger.warning(
                "qq adapter could not check the send record; assuming not sent",
                exc_info=True,
            )
            return False

    async def _record_sent(self, message: IncomingMessage) -> None:
        """把「发出去了」落盘，好让**跨重启**的重放也能看出来。

        写失败只留一条警告：这条消息在当前进程里已经由 ``_delivered`` 记住了，
        重启后最多多发一次气泡——比因为存储抖动丢消息好。
        """
        try:
            route = route_key(message, self.config.app_id)
            await self.gateway.store.mark_reply_sent(route, message.message_id)
        except Exception:
            # 写不进去就只留在内存里：重启后最多多发一次气泡，原因留在日志。
            logger.warning("qq adapter could not record the send; in-memory only", exc_info=True)

    async def _already_replied(self, message: IncomingMessage) -> bool:
        """这条消息的回复是否已经处理完**并真的发出去过**。

        重放要跳过的只有「已经发过」这一种；「回合跑完了但气泡没出去」必须补发。
        所以这里问的是发送记录，不是 claim 的 ``completed``——后者会把前一种情况
        和「平台拒绝了发送」混为一谈，让用户永远收不到回复。

        查询失败一律返回 ``False``（宁可多发一次，不可漏回一条）。
        """
        return await self._was_sent(message)

    def _remember(self, key: tuple[str, str]) -> None:
        self._delivered[key] = None
        self._delivered.move_to_end(key)
        while len(self._delivered) > self._delivered_limit:
            self._delivered.popitem(last=False)

    def _remember_pairing_candidate(self, openid: str) -> None:
        """记一个配对候选：去重、有界、满了挤掉最旧的。

        只存 openid 字符串本身，不存消息内容——配对窗口是为了认出「你是谁」，
        不是为了把陌生人的话留下来。窗口关掉后这些候选不再被读出（见 ``status``），
        采纳后适配器会随 Core 重启被重建，候选自然清空。
        """
        if openid in self.pairing_candidates:
            self.pairing_candidates.move_to_end(openid)
            return
        self.pairing_candidates[openid] = None
        while len(self.pairing_candidates) > PAIRING_CANDIDATE_LIMIT:
            self.pairing_candidates.popitem(last=False)

    async def _answer(self, message: IncomingMessage) -> tuple[str, bool] | None:
        """提交给 Core，并按桥接方的文档化契约把 202 重复到出结果。

        ``submit()`` 在回合较慢时返回 **202 + pending**（回合仍在跑，回复还没有）。
        那时**重复同一请求**（同 message_id、同 route）——claim 已经在，重放是
        ``duplicate=True`` 且**不会**第二次开跑；换一个 id 才会重复开跑。等出
        ``200 completed`` 时 ``reply_text`` 才存在。

        ``conversation_busy`` / ``gateway_busy``（`GatewayError.retry`）是**背压**，
        不是拒绝：同一个 route 上前一条的消息还在跑时，HTTP 桥接方拿到的也是
        "retry"。丢掉这条消息等于用户的话永久消失，所以这里在期限内重试；
        其余错误码（binding_not_allowed、idempotency_conflict…）是终局，如实记账。

        返回 ``(回复文本, 是否重复)``：``duplicate=True`` 表示 Core 认为这条消息
        **早先已经处理过**，手上这段文本是当时的回复。调用方据此判断「这句话是
        不是已经发出去过」。这个标记由 Core 给、不需要适配器自己查库——它和
        ``reply_text`` 来自同一次读取，两者不会互相矛盾。
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._reply_timeout_s
        while True:
            try:
                payload, status = await self.gateway.submit(message, self.config.app_id)
            except GatewayError as exc:
                if exc.retry and loop.time() < deadline and not self._stop.is_set():
                    await self._sleep(self._resend_interval_s)
                    continue
                if exc.retry:
                    # Backpressure that outlasted the deadline. The turn is still
                    # running on this route -- nothing was refused and nothing is
                    # lost (QQ re-pushes the event) -- so this is "not yet", not a
                    # failure. Recording it in `last_error` would surface
                    # "conversation_busy" on the settings panel as though she had
                    # failed to answer, when the honest reading is "still working".
                    self.last_error = None
                    logger.debug("qq adapter gave up waiting on backpressure code=%s", exc.code)
                    return None
                self.last_error = exc.code
                logger.debug("qq adapter submit rejected code=%s", exc.code)
                return None
            if status == 200 and isinstance(payload.get("reply_text"), str):
                return str(payload["reply_text"]), bool(payload.get("duplicate"))
            if status != 202:
                self.last_error = str(payload.get("error", {}).get("code") or "unavailable")
                logger.debug("qq adapter submit terminal status=%s", status)
                return None
            if loop.time() >= deadline or self._stop.is_set():
                # Same shape: a 202 means the run is still in flight, so running
                # out of patience is "still busy", not "she failed to answer".
                self.last_error = None
                logger.debug("qq adapter gave up waiting on a running turn")
                return None
            await self._sleep(self._resend_interval_s)

    async def _send_reply(
        self,
        *,
        kind: str,
        target: str,
        token: str,
        message: IncomingMessage,
        reply: str,
    ) -> bool:
        """分片发回，**返回是否真的发出去了**。分片不切断代理对（``split_reply`` 的保证）。

        **分片数封顶**：被动回复单聊最多 4 次、群聊 5 次（``message/overview.html``）。
        按分片数无上限地发，长回复的第 5/6 片必然被对端拒绝；超出的分片在这里
        丢弃并计入 ``truncated_messages``（只放计数，不放正文）。``msg_seq`` 从 1
        连续递增（官方要求 ``msg_id + msg_seq`` 唯一才能多次回复）。

        丢弃时最后一片带上 ``TRUNCATION_NOTICE``：只加计数的话，收信人看到的是
        她的话**中途停住**——读起来像她说完了、只是很短，而不像被截断；她本人
        也永远不会知道自己少说了一截。标记不进正文以外的任何地方（计数里仍只有
        数字，不落正文）。

        返回值只表示**至少一片发出去了**：调用方用它决定要不要把这条消息记成
        已回（见 ``_handle_event``）。全都失败时返回 ``False``，好让平台重推时
        还有第二次机会。
        """
        client = self._client
        if client is None:
            return False
        path = send_path(api_base=self.config.api_base, kind=kind, target=target)
        headers = {"Authorization": f"{AUTH_SCHEME} {token}"}
        limit = passive_reply_limit(kind)
        parts, dropped = split_reply_capped(
            reply, limit=MAX_QQ_TEXT_CHARS, max_parts=limit
        )
        if dropped:
            self.truncated_messages += dropped
            logger.debug("qq adapter truncated %d reply shard(s)", dropped)
        sent_before = self.sent_messages
        for seq, part in enumerate(parts, start=1):
            if self._stop.is_set():
                break
            try:
                response = await client.post(
                    path,
                    # Body shape lives in the protocol module (msg_type included).
                    json=send_body(content=part, msg_id=message.message_id, msg_seq=seq),
                    headers=headers,
                )
            except httpx.HTTPError:
                self.last_error = "send_failed"
                logger.debug("qq adapter send failed (transport)")
                break
            if response.status_code not in {200, 201, 202, 204}:
                self.last_error = "send_rejected"
                logger.debug("qq adapter send rejected status=%s", response.status_code)
                break
            self.sent_messages += 1
        # Any shard that landed counts as "this reply was sent": the alternative
        # is that a mid-reply failure re-sends the opening shards the reader has
        # already seen. `_handle_event` only needs to know whether to *remember*
        # the message, not whether every shard made it.
        return self.sent_messages > sent_before


__all__ = ["QqBotAdapter"]
