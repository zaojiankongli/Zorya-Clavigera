from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import socket
from collections import OrderedDict
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from typing import Any

import uvicorn
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.gateway.adapters.onebot_bot import OneBotAdapter
from sora.gateway.adapters.twitch_chat import TwitchChatAdapter, TwitchChatConfig
from sora.gateway.audience import pool_for_cadence
from sora.gateway.config import (
    GROUP_CHATTER_MARKER,
    MAX_REPLY_CHARS,
    MAX_TEXT_CHARS,
    GatewayConfig,
    IncomingMessage,
    MessageKey,
    OneBotConfig,
)
from sora.gateway.http import GatewayError, create_gateway_app
from sora.gateway.store import GatewayStore, route_key

logger = logging.getLogger(__name__)


class _EmbeddedServer(uvicorn.Server):
    @contextmanager
    def capture_signals(self):
        # The desktop IPC server owns process signals and Core shutdown.
        yield


@dataclass
class _Job:
    route: str
    message_id: str
    conversation_id: str
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    reason: str = "cancelled"
    task: asyncio.Task | None = None
    run_id: str | None = None
    #: 入站消息链（AstrBot 借题 §2.2）：附件引用与到达方式。默认值让纯文本
    #: 消息的投递路径与从前逐字节一致。
    modality: str = "text"
    media_assets: list[dict[str, Any]] | None = None
    #: 回合来源：GROUP_CHATTER_MARKER 表示水群回合（记忆与提示词守卫按它判断）。
    turn_origin: str | None = None
    #: 记忆作用域：群聊回合写 `group:<room>`，其它回合写 private。
    memory_scope: str = "private"
    #: 群聊发送者显示名；群回合会把它加在正文前面，历史里能区分成员。
    speaker_name: str = ""
    #: 发送者的稳定标识（``<channel>:<sender_id>``）。名片会改，账号不会：
    #: 不是主人的回合按它认人，记忆不会因为改了群名片就断开。
    speaker_id: str = ""


#: 群里旁听的话每个群只留最近这么多条（她接话时只读最近几十条历史）。
OBSERVED_LINES_KEEP = 200
#: 每进这么多条旁听的话清理一次，而不是每条都清。
OBSERVED_PRUNE_EVERY = 50


#: Accepted-and-queued requests kept per process (the bottom line): evicted rows
#: stay as durable deferred claims and recover through a platform re-push.
PARKED_WAITERS_LIMIT = 4096


def _new_job(
    message: IncomingMessage,
    route: str,
    cid: str,
    turn_origin: str | None = None,
    memory_scope: str | None = None,
) -> _Job:
    """The job one inbound envelope becomes.

    One construction site keeps the attachments/modality mapping identical
    across every dispatch path (fresh submit, re-dispatch of a parked request).
    """
    return _Job(
        route,
        message.message_id,
        cid,
        modality=message.modality,
        media_assets=(
            [
                {
                    "asset_id": item.asset_id,
                    "object_key": item.object_key,
                    "media_type": item.media_type,
                    "alt": item.alt,
                }
                for item in message.attachments
            ]
            or None
        ),
        turn_origin=turn_origin,
        memory_scope=(
            memory_scope
            if memory_scope is not None
            else (
                f"group:{message.conversation_key}"
                if turn_origin == GROUP_CHATTER_MARKER
                else "private"
            )
        ),
        speaker_name=message.speaker_name,
        speaker_id=f"{message.channel}:{message.sender_id}",
    )


def request_digest(message: IncomingMessage) -> str:
    """幂等摘要，覆盖完整信封。

    只摘 text 会让所有纯图片消息共享同一个摘要（文本为空是合法消息），
    附件不同的重推被误判成重复、两条不同的纯图片消息在摘要层无法区分。

    三个稳定性约束：

    - **不含 asset_id**：它是 put_bytes 每次调用新生成的 uuid4，重推重新
      下载后必然变化——放进去会让带附件消息的重推命中
      idempotency_conflict，补发路径被切断。内容寻址的稳定标识是
      object_key。
    - **兼容旧公式**：历史 claim 行持久化的是旧公式 ``sha256(text)`` 且
      从不迁移；平台按惯例重推旧事件，升级后的新公式与之比对会误报
      idempotency_conflict、切断回填。旧公式命中时同样视为重复。
    - **配套 `:func:`text_digest``**：附件是**按投递时刻的网络结果**构造的
      （首次投递下载成功、重推时下载失败 → attachments 退化成纯文本），
      完整摘要会因此不同、命中 409、切断「首次回复没发出去、靠重推
      补发」的路径。冲突判定对「一侧附件缺席」退到 text_digest：缺席是
      网络结果，用户发的东西没有变。
    """

    payload = json.dumps(
        {
            "text": message.text,
            "modality": message.modality,
            "attachments": [
                [a.object_key, a.media_type, a.alt] for a in message.attachments
            ],
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def text_digest(message: IncomingMessage) -> str:
    """去掉附件的幂等摘要：冲突判定的退让层。

    附件缺席（重推时下载失败）不构成「不同的消息」。完整摘要不同但
    text_digest 相同的重推按重复处理，不报 409。

    只摘 **text**：modality 是 attachments 的派生量（有附件即 image），
    同一次缺席会同时改掉两者，把它摘进去会让退让层对纯图片重推失效。
    「同一 identity 下两条不同的纯图片消息」的区分由主键
    (route_key, message_id) 完成——摘要只在同一 identity 的重推上比较，
    此时 text 相同就是同一条用户消息。text-only 消息的 text_digest 与
    legacy 公式同值：两个退让层对纯文本重推命中同一个数，无歧义。
    """

    return hashlib.sha256(message.text.encode("utf-8")).hexdigest()


def legacy_request_digest(message: IncomingMessage) -> str:
    """旧版幂等摘要，只用于识别升级前持久化的 claim 行。

    它必须与 `request_digest` 对纯文本消息算出同一个值（升级前的行就是那么写的），
    所以这里直接调用它：两处各写一份 sha256，将来给其中一个加归一化时另一个不
    会跟着变，旧 claim 行的识别与附件缺席退让就会得出不同的数。
    """

    return request_digest(message)


class LocalChannelGateway:
    def __init__(
        self,
        ctx: Any,
        engine: AsyncEngine,
        config: GatewayConfig,
        *,
        onebot_config: OneBotConfig | None = None,
        group_chatter: Any | None = None,
        desktop_executor: Any | None = None,
        twitch_config: TwitchChatConfig | None = None,
        cadence_name: str = "companion",
    ) -> None:
        self.ctx = ctx
        self.config = config
        self.store = GatewayStore(engine)
        self.state = "misconfigured" if config.error else "disabled"
        if config.enabled and not config.error:
            self.state = "starting"
        self.error = config.error
        self.port: int | None = None
        # Native adapters are outbound (QQ pushes events to us), so they do not
        # go through the loopback listener -- but they do share this gateway's
        # claims, dedupe, admission lock and run ownership. Holding them here
        # (rather than on CoreContext) keeps their lifecycle in one place:
        # start()/close() below.
        self.adapters: dict[str, Any] = {}
        # 观众消息池（R4）：有界、内存、从不写库。群聊里没有提到她的消息进这里，
        # 用来决定「现在值不值得回应一句」；它不是关于用户的事实，也不该是。
        # 池的规模随节奏档（G3）：直播的弹幕量与群聊不是一个量级，用同一组数
        # 会让其中一边要么塞满要么空着。未知档位退回陪伴档。
        self.audience = pool_for_cadence(cadence_name)
        # 群聊发言决策（presence 层纯逻辑）：由装配层构造传入，适配器经它询问。
        self.group_chatter = group_chatter
        # SnowLuma / OneBot v11：QQ 协议实现交给 SnowLuma，Core 只在网关上
        # 监听 /onebot/ws。默认配置从 env/provider-env 文件读（默认关），
        # 测试可以注入构造好的配置。
        self.onebot_config = onebot_config or OneBotConfig.from_env()
        if self.onebot_config.configured:
            self.adapters[OneBotAdapter.name] = OneBotAdapter(self, self.onebot_config)
        # 原生执行器通道（G1）：由装配层建好传进来，因为桌面动作门的端口要在
        # 网关存在之前就成型（工具面第一次统计就看得见它）。None 表示没有执行器，
        # /desktop/ws 以 1008 拒绝，桌面动作停在 unavailable。
        self.desktop_executor = desktop_executor
        # Twitch 弹幕（G3）：只读、无凭据、默认关。它只往观众池里放消息，不开回合。
        self.twitch_config = twitch_config or TwitchChatConfig.from_env()
        if self.twitch_config.configured:
            self.adapters[TwitchChatAdapter.name] = TwitchChatAdapter(self, self.twitch_config)
        # True once the claim tables exist and stale claims are recovered. The
        # HTTP path additionally needs the listener; a native adapter does not,
        # so an unrelated port conflict must not take the QQ path down with it.
        self._dispatch_ready = False
        self._started = False
        self._admission = asyncio.Lock()
        #: 每个群会话自上次清理起进了几条旁听的话。
        self._observed_since_prune: dict[str, int] = {}
        self._jobs: dict[tuple[str, str], _Job] = {}
        # The second message stops here instead of being refused (the bottom
        # line): it has no job while the first turn runs -- only one deferred
        # claim row plus this in-memory waiter; this gateway dispatches it once
        # the previous turn on the route settles. Keyed by identity so eviction
        # cannot reorder two different messages of one route.
        self._parked_waiters: (
            OrderedDict[tuple[str, str], tuple[IncomingMessage, str]]
        ) = OrderedDict()
        # 幂等判定的第三层（附件缺席退让）判为重复的 submit 计数：
        # 完整摘要不同但 text_hash 相同的重推。与适配器侧的
        # duplicate_messages（事件投递判重）是两个不同层的读数。
        self.duplicate_submissions = 0
        self._server: _EmbeddedServer | None = None
        self._server_task: asyncio.Task | None = None
        self._socket: socket.socket | None = None
        if config.enabled and not config.error and (not config.token or config.token == ctx.token):
            self.state, self.error = "misconfigured", "invalid_token"

    @property
    def viewers(self) -> Any:
        """观众识别（G7）：登记表住在 ctx 上（装配时后绑定），适配器经网关读它。

        做成属性：sealed boot 一类路径里网关与登记表的先后并不固定，
        每次读取都拿当下的答案。未装配时返回 None，适配器按「没有识别」处理，
        一行都不写。
        """

        return getattr(self.ctx, "viewers", None)

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.config.enabled,
            "state": self.state,
            "platforms": sorted({binding.channel for binding in self.config.bindings}),
            "binding_count": len(self.config.bindings),
            "endpoint": (
                f"http://127.0.0.1:{self.port}/v1/messages"
                if self.state == "listening" and self.port
                else None
            ),
            "inflight": len(self._jobs),
            "max_inflight": self.config.max_inflight,
            "max_text_chars": MAX_TEXT_CHARS,
            "timeout_s": self.config.timeout_s,
            "error": self.error,
            # Only adapters that are actually enabled (credentials present, or a
            # credential error worth surfacing). Zero config lists nothing.
            "native_adapters": sorted(self.adapters),
            # 观众池的读数（R4）：只报数量与计数器，不报消息内容——内容留在内存里，
            # 不经过 IPC、不进日志，也不该出现在渠道页上。
            "audience": self.audience.stats(),
            "adapters": {
                name: adapter.status() for name, adapter in sorted(self.adapters.items())
            },
        }

    async def desktop_snapshot(self) -> dict:
        conversations = await self.store.desktop_conversations()
        if conversations is None:
            return await self.ctx.conversations.snapshot()
        if not conversations:
            return {"conversation_id": None, "conversations": [], "messages": []}
        snapshot = await self.ctx.conversations.snapshot(conversations[0]["id"])
        snapshot["conversations"] = conversations
        return snapshot

    async def start(self) -> None:
        """Prepare shared storage, open the listener, start every adapter.

        Re-entrant on purpose: adapters can be registered after the first call
        (a platform added at runtime, or a test pointing one at a local fake
        service), and each one still needs the shared claim tables. Everything
        inside is idempotent.
        """
        first = not self._started
        self._started = True
        # Storage is shared: the loopback listener and every outbound adapter
        # take claims from the same tables. Prepare it before either path runs.
        # A gateway whose config was rejected (invalid token/allowlist) has
        # nothing to prepare -- touching the schema for it would be a side
        # effect of a configuration error, which is exactly what the existing
        # zero-config contract forbids.
        if (self.state == "starting" or self.adapters) and not self._dispatch_ready:
            failure = await self._prepare_storage()
            if failure is not None:
                if self.state == "starting":
                    self.state, self.error = "unavailable", failure
                for adapter in self.adapters.values():
                    adapter.mark_unavailable(failure)
                return
        if first and self.state == "starting":
            await self._start_listener()
        for adapter in self.adapters.values():
            await adapter.start()

    async def _prepare_storage(self) -> str | None:
        """Create/recover the claim tables. Error code, or None when ready."""
        if self.ctx.runs is None or self.ctx.conversations is None:
            return "core_unavailable"
        try:
            await self.store.ensure_schema()
            await self.store.recover()
        except Exception:
            # 状态码只说「存储不可用」；是受损、被锁还是没权限，要看日志。
            logger.warning("gateway: storage preparation failed", exc_info=True)
            return "storage_unavailable"
        self._dispatch_ready = True
        return None

    async def _start_listener(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", self.config.port))
            sock.listen(32)
            sock.setblocking(False)
        except OSError:
            # 端口被占、地址不可用或权限不足都会走到这里；状态码一样，原因不同。
            logger.warning(
                "gateway: listener bind failed on port %s", self.config.port, exc_info=True
            )
            sock.close()
            self.state, self.error = "unavailable", "bind_failed"
            return
        self._socket = sock
        config = uvicorn.Config(
            create_gateway_app(self),
            host="127.0.0.1",
            port=self.config.port,
            log_config=None,
            access_log=False,
            proxy_headers=False,
            # OneBot 反向 WS 需要 uvicorn 的 websockets 实现；没有启用时
            # 保持 "none"，监听面不因加通道而变大。
            ws="auto" if self.onebot_config.listening else "none",
            lifespan="off",
            limit_concurrency=32,
            timeout_keep_alive=2,
            timeout_graceful_shutdown=5,
        )
        self._server = _EmbeddedServer(config)
        self._server_task = asyncio.create_task(self._serve(sock))
        for _ in range(500):
            if self._server.started:
                self.port = sock.getsockname()[1]
                self.state = "listening"
                return
            if self._server_task.done():
                break
            await asyncio.sleep(0.01)
        self.state, self.error = "unavailable", "listener_failed"
        self._server.should_exit = True
        await asyncio.gather(self._server_task, return_exceptions=True)
        sock.close()

    async def _serve(self, sock: socket.socket) -> None:
        try:
            await self._server.serve(sockets=[sock])
        except Exception:
            logger.warning("gateway: listener server failed", exc_info=True)
            self.error = "listener_failed"
        finally:
            if self.state not in {"stopping", "stopped"}:
                self.state, self.error = "unavailable", "listener_failed"
                self.port = None

    async def close(self) -> None:
        # Outbound adapters go first: they are the ones with runs in flight, and
        # they stop through the same ``cancel()`` the loopback bridge uses.
        # Closing them is not conditional on the listener ever having started.
        for adapter in self.adapters.values():
            with suppress(Exception):
                await adapter.close()
        self._dispatch_ready = False
        if self.state in {"disabled", "misconfigured", "stopped"}:
            return
        async with self._admission:
            self.state = "stopping"
            jobs = list(self._jobs.values())
            for job in jobs:
                job.reason = "interrupted"
                job.stop.set()
        await asyncio.gather(
            *(job.task for job in jobs if job.task), return_exceptions=True
        )
        if self._server is not None:
            self._server.should_exit = True
        if self._server_task is not None:
            await asyncio.gather(self._server_task, return_exceptions=True)
        if self._socket is not None:
            self._socket.close()
        self.port, self.state = None, "stopped"

    async def store_asset(self, data: bytes, *, media_type: str) -> dict[str, Any] | None:
        """把一段入站附件字节写进对象仓，返回引用（失败返回 None）。

        与 `_UtteranceAssetSink.store` 同一个对象仓、同一套加密与引用记录；
        区别只在 `purpose`：这是入站附件，不是她说过的话。
        """

        sink = getattr(self.ctx, "utterance_assets", None)
        if sink is None:
            return None
        store = getattr(sink, "store_attachment", None)
        if store is None:
            return None
        try:
            return await store(data, media_type=media_type)
        except Exception:  # noqa: BLE001 - 写不进去是一次可计数的失败
            # 对象仓抖动（SQLite 单写者竞争、加密失败）以 None 出边界：
            # 调用方按 dropped_attachments 计数，而不是把一条附件的失败
            # 变成 500 或掀翻适配器接收循环。
            logging.getLogger(__name__).warning("store_attachment failed", exc_info=True)
            return None

    async def submit(
        self,
        message: IncomingMessage,
        account_id: str,
        turn_origin: str | None = None,
        memory_scope: str | None = None,
    ) -> tuple[dict, int]:
        route = route_key(message, account_id)
        identity = (route, message.message_id)
        digest = request_digest(message)
        async with self._admission:
            # Gate on storage readiness, not on the loopback listener's state.
            # A native adapter (QQ pushes events to us) reaches submit() without
            # the HTTP listener ever binding -- that is the whole point of
            # §2.2 -- and `test_adapter_works_without_the_loopback_listener`
            # pins it: the gateway is `disabled` with `port is None` while the
            # adapter still runs a real Core turn. Keying this on
            # `state == "listening"` would make every outbound adapter dead on
            # arrival, and the failure would look like "the reply never came"
            # rather than like a state check.
            if not self._dispatch_ready:
                raise GatewayError("unavailable", 503)
            row = await self.store.get(*identity)
            duplicate = row is not None
            # 旧公式（sha256(text)）命中的历史 claim 行同样视为重复：
            # request_hash 持久化且从不迁移，升级后平台重推旧事件时若只认
            # 新公式，会把已正确回答过的重推误报成 idempotency_conflict、
            # 切断「气泡没发出去靠重推补发」的路径。
            if row is not None and row["request_hash"] not in (
                digest,
                legacy_request_digest(message),
            ):
                # 完整摘要不同 → 可能只是附件这次没下载到（附件是按投递时刻
                # 的网络结果构造的，缺席不等于用户发了别的东西）：claim 行
                # 记下的 text_hash（去掉附件的摘要）相同就按重复处理，不报
                # 409——409 是终局，会切断「首次回复没发出去、靠重推补发」
                # 的路径。旧行没有 text_hash 列（NULL）时保持原 409 语义。
                if row["text_hash"] and row["text_hash"] == text_digest(message):
                    self.duplicate_submissions += 1
                else:
                    raise GatewayError("idempotency_conflict", 409)
            job = self._jobs.get(identity)
            if row and not job and row["status"] in {"pending", "running", "cancelling"}:
                # A disconnected caller can lose control immediately after claim
                # commit. No job owns that claim; never leave retries pending forever.
                await self.store.finish(route, message.message_id, "interrupted")
            if row is not None and not job and row["status"] == "deferred":
                # This request was parked by THIS gateway earlier -- its turn
                # never ran because another turn owned the route, or a restart
                # lost the in-memory waiter. The envelope now in hand IS the
                # message, so re-dispatch it right away when the route is free
                # instead of answering "not yet": a bridge that keeps polling
                # gets its reply without waiting for a platform re-push.
                # Core-side hold parks carry a user message id and stay with
                # their schedule gate; only gateway parks are re-dispatched here.
                if not str(row.get("user_message_id") or ""):
                    await self._redispatch_parked(
                        message, route, turn_origin, memory_scope
                    )
                    job = self._jobs.get(identity)
            elif row is None:
                cid = await self.store.conversation(route, message.channel)
                if any(j.route == route for j in self._jobs.values()) or (
                    self.ctx.runs.active_run_for(cid) is not None
                ):
                    # The second message stops here (the bottom line,
                    # 2026-11-17): one deferred claim row and a 202 answer,
                    # then this gateway dispatches it itself once the previous
                    # turn on the route settles -- in arrival order.
                    await self._park_waiter(
                        message, route, cid, turn_origin, memory_scope
                    )
                elif len(self._jobs) >= self.config.max_inflight:
                    raise GatewayError("gateway_busy", 429, retry=True)
                else:
                    await self.store.claim(
                        route, message.message_id, digest, cid,
                        text_hash=text_digest(message),
                    )
                    job = _new_job(
                        message,
                        route,
                        cid,
                        turn_origin=turn_origin,
                        memory_scope=memory_scope,
                    )
                    job.task = asyncio.create_task(self._execute(job, message.text))
                    self._jobs[identity] = job
        if job and job.task:
            # A disconnected/retried HTTP request never owns the Core run's lifetime.
            await asyncio.wait({job.task}, timeout=self.config.response_wait_s)
        return await self._response(message, route, duplicate=duplicate)

    async def observe(self, message: IncomingMessage, account_id: str) -> bool:
        """群里没叫到她的一句：只进这个群会话的历史，不开回合、不写记忆。

        她下次被 @ 时，历史里就有前面大家在聊什么。行上标
        ``GROUP_OBSERVED_MARKER``：证据、断言、主人的作息与缺席都不读它。
        每个群只留最近 ``OBSERVED_LINES_KEEP`` 条。返回是否写进去了。
        """

        conversations = getattr(self.ctx, "conversations", None)
        if not self._dispatch_ready or conversations is None:
            return False
        from sora.cognition.fence import sanitize_injected_fences
        from sora.gateway.config import GROUP_OBSERVED_MARKER

        body = sanitize_injected_fences(message.text.strip())
        if not body:
            return False
        name = message.speaker_name.strip()
        route = route_key(message, account_id)
        async with self._admission:
            cid = await self.store.conversation(route, message.channel)
        await conversations.insert_message(
            conversation_id=cid,
            role="user",
            content=f"{name}：{body}" if name else body,
            status="complete",
            turn_origin=GROUP_OBSERVED_MARKER,
        )
        seen = self._observed_since_prune.get(cid, 0) + 1
        if seen >= OBSERVED_PRUNE_EVERY:
            seen = 0
            try:
                await conversations.prune_lines(
                    cid, origin=GROUP_OBSERVED_MARKER, keep=OBSERVED_LINES_KEEP
                )
            except Exception:  # noqa: BLE001 - 清理失败只是多留几行
                logger.warning("observed group lines prune failed", exc_info=True)
        self._observed_since_prune[cid] = seen
        return True

    async def cancel(self, key: MessageKey, account_id: str) -> tuple[dict, int]:
        route = route_key(key, account_id)
        identity = (route, key.message_id)
        async with self._admission:
            row = await self.store.get(*identity)
            if row is None:
                raise GatewayError("not_found", 404)
            job = self._jobs.get(identity)
            if job:
                job.stop.set()
            elif row["status"] in {"pending", "running", "cancelling"}:
                await self.store.finish(route, key.message_id, "interrupted")
        if job and job.task:
            await asyncio.wait({job.task}, timeout=self.config.response_wait_s)
        return await self._response(key, route, duplicate=True)

    async def _response(self, key: MessageKey, route: str, *, duplicate: bool) -> tuple[dict, int]:
        row = await self.store.get(route, key.message_id)
        if row is None:
            raise GatewayError("not_found", 404)
        status = row["status"]
        if status == "deferred":
            # The row is `deferred` (that status *is* the park queue, read by
            # `conversation.deferred_messages`), but the bridge vocabulary has
            # no such word: to a sender a parked message is simply not answered
            # yet. Reporting the storage status verbatim would leak an internal
            # state name onto the wire and change the shape every existing
            # bridge already parses, so the wire stays `pending`.
            status = "pending"
        reply = None
        code = row["error_code"]
        if status == "completed":
            outcome = await self.store.outcome(row)
            if (
                not outcome
                or outcome["run_status"] != "complete"
                or outcome["message_status"] != "complete"
                or outcome["reply_text"] is None
            ):
                status, code = "unavailable", "reply_unavailable"
            elif len(outcome["reply_text"]) > MAX_REPLY_CHARS:
                status, code = "failed", "reply_too_large"
            elif self._provider_error(outcome):
                status, code = "failed", "run_failed"
            else:
                reply = outcome["reply_text"]
        payload = {
            **key.model_dump(include={"channel", "sender_id", "conversation_key", "message_id"}),
            "status": status,
            "duplicate": duplicate,
        }
        if reply is not None:
            payload["reply_text"] = reply
            # 这一轮的全部气泡按**说话的顺序**出边界（QQ 渠道拟人出站，
            # 2026-11-17）：桥接方逐条发成几条消息，或整段连起来发——
            # newline 连起来与 reply_text 逐字节相同，两种方式都不丢字。
            bubbles = outcome.get("reply_bubbles") if outcome else None
            if isinstance(bubbles, list) and bubbles:
                payload["reply_bubbles"] = [str(item) for item in bubbles]
            # 助手消息行的媒体资产随回复一起出边界：桥接方（OneBot 等）
            # 据此把音频/图片发回去，而不是只发一段丢了媒体的文本。
            media = outcome.get("reply_media_assets") if outcome else None
            if media:
                # media_assets 是自由文本列：一行历史脏数据不该让一条已经
                # 完成的回复变成 500——桥接方只认 200，那条回复会被整条丢掉。
                assets = media
                if isinstance(media, str):
                    try:
                        assets = json.loads(media)
                    except ValueError:
                        logging.getLogger(__name__).warning(
                            "reply_media_assets is not JSON; sending text only"
                        )
                        assets = None
                if isinstance(assets, list) and assets:
                    payload["reply_media_assets"] = assets
        if code:
            payload["error"] = {"code": code}
        http_status = {
            "completed": 200,
            "pending": 202,
            "running": 202,
            "cancelling": 202,
            # A parked message is **accepted**, not refused: the reply hold means
            # "kept and answered when she is around again". Without this entry
            # the map raised KeyError on the deferred claim, which the HTTP
            # layer surfaced as a 500/409 -- telling the sender their message
            # had failed at exactly the moment the product promises to keep it.
            "deferred": 202,
            "cancelled": 409,
            "interrupted": 409,
            "timed_out": 504,
            "failed": 502,
            "unavailable": 410,
        }[status]
        return payload, http_status

    @staticmethod
    def _provider_error(outcome: dict) -> bool:
        # The existing compatible-model adapter turns transport failures into text.
        # Do not forward its response body/exception diagnostic to a bridge.
        return outcome["provider_profile"] == "openai-compatible-default" and any(
            marker in (outcome["reply_text"] or "")
            for marker in (
                "\uff08\u6a21\u578b\u7f51\u5173\u9519\u8bef ",
                "\uff08\u65e0\u6cd5\u8fde\u63a5\u6a21\u578b\u7f51\u5173\uff1a",
            )
        )

    async def _settle(self, job: _Job) -> str:
        """终局化一条投递并说出它的结算结果。

        返回 "ok" / "failed" / "cancelled"；"" 表示回合还在跑。
        健康看板按这个结果上报：失败的投递不许被记成健康。
        """

        row = await self.store.get(job.route, job.message_id)
        outcome = await self.store.outcome(row) if row and row["run_id"] else None
        if outcome is None:
            return ""
        status = outcome["run_status"]
        if status == "complete" and outcome["message_status"] == "complete":
            if self._provider_error(outcome):
                await self.store.finish(job.route, job.message_id, "failed", "run_failed")
                return "failed"
            await self.store.finish(job.route, job.message_id, "completed")
            return "ok"
        if status == "cancelled":
            await self.store.finish(job.route, job.message_id, "cancelled")
            return "cancelled"
        if status == "error":
            await self.store.finish(job.route, job.message_id, "failed", "run_failed")
            return "failed"
        return ""

    async def _park_waiter(
        self,
        message: IncomingMessage,
        route: str,
        cid: str,
        turn_origin: str | None = None,
        memory_scope: str | None = None,
    ) -> None:
        """Accept-and-queue: the deferred claim row is the queue entry itself."""
        identity = (route, message.message_id)
        await self.store.claim_deferred(
            route,
            message.message_id,
            request_digest(message),
            cid,
            text_hash=text_digest(message),
        )
        self._parked_waiters[identity] = (
            message,
            cid,
            turn_origin,
            memory_scope,
        )
        self._parked_waiters.move_to_end(identity)
        while len(self._parked_waiters) > PARKED_WAITERS_LIMIT:
            self._parked_waiters.popitem(last=False)

    async def _redispatch_parked(
        self,
        message: IncomingMessage,
        route: str,
        turn_origin: str | None = None,
        memory_scope: str | None = None,
    ) -> None:
        """Re-dispatch a parked request from the envelope now in hand.

        Called under the admission lock by ``submit`` when a bridge re-sends a
        request this gateway parked. A route that is still busy leaves the row
        parked for the next wake; ``reactivate``'s guard stops two racers from
        handing the same request to two turns.
        """
        identity = (route, message.message_id)
        if any(job.route == route for job in self._jobs.values()):
            return
        if len(self._jobs) >= self.config.max_inflight:
            return
        row = await self.store.get(route, identity[1])
        if row is None or row["status"] != "deferred":
            return
        if self.ctx.runs.active_run_for(str(row["conversation_id"] or "")) is not None:
            return
        if not await self.store.reactivate(route, identity[1]):
            return
        job = _new_job(
            message,
            route,
            str(row["conversation_id"]),
            turn_origin=turn_origin,
            memory_scope=memory_scope,
        )
        job.task = asyncio.create_task(self._execute(job, message.text))
        self._jobs[identity] = job
        self._parked_waiters.pop(identity, None)

    async def _dispatch_parked(self) -> None:
        """A route just freed: hand the oldest parked request away.

        Called from every job's settle. ONE request per wake keeps a burst
        arriving during one turn answering turn by turn in arrival order.
        Best-effort by contract: a storage blip leaves the rows deferred and
        the next settle retries them.
        """
        if not self._parked_waiters:
            return
        async with self._admission:
            try:
                for identity, entry in list(self._parked_waiters.items()):
                    route = identity[0]
                    message, cid, turn_origin, memory_scope = entry
                    if any(job.route == route for job in self._jobs.values()):
                        continue
                    if len(self._jobs) >= self.config.max_inflight:
                        break
                    if self.ctx.runs.active_run_for(cid) is not None:
                        continue
                    if not await self.store.reactivate(route, identity[1]):
                        self._parked_waiters.pop(identity, None)
                        continue
                    job = _new_job(
                        message,
                        route,
                        cid,
                        turn_origin=turn_origin,
                        memory_scope=memory_scope,
                    )
                    job.task = asyncio.create_task(self._execute(job, message.text))
                    self._jobs[identity] = job
                    self._parked_waiters.pop(identity, None)
                    return
            except Exception:  # noqa: BLE001 - 队列投递失败只留日志，不掀翻结算
                logger.debug("parked requests left queued", exc_info=True)

    async def _execute(self, job: _Job, text: str) -> None:
        if job.memory_scope.startswith("group:") and job.speaker_name:
            text = f"{job.speaker_name}：{text}"
        stop_reason = None
        stop_error = None
        # 健康看板读数：一次投递的结果。None = 既没成功也没失败（被用户停掉）。
        health_ok: bool | None = None
        health_error = ""
        try:
            async with asyncio.timeout(self.config.timeout_s):
                if job.stop.is_set():
                    await self.store.finish(job.route, job.message_id, job.reason)
                    return
                nickname = None
                if self.ctx.onboarding is not None:
                    # 读坏了就让这次投递失败（下面那条 catch 会把这条认领记成
                    # interrupted）：静默换成 None 会让这条消息换个称呼，而外面
                    # 看不出这是读故障。
                    nickname = (await self.ctx.onboarding.snapshot()).nickname
                # 桥接通道只送文字：回合不做语音合成（speak=False）。QQ、
                # Twitch 这些版面上没有播放语音的出口，合成出来的帧没有
                # 任何地方能播，只会在账单与日志里留下一次看不见的调用。
                started = await self.ctx.runs.send(
                    conversation_id=job.conversation_id,
                    text=text,
                    nickname=nickname,
                    modality=job.modality,
                    media_assets=job.media_assets,
                    speak=False,
                    turn_origin=job.turn_origin,
                    memory_scope=job.memory_scope,
                    **(
                        {
                            "speaker_id": job.speaker_id,
                            "speaker_name": job.speaker_name,
                        }
                        if job.memory_scope != "private"
                        else {}
                    ),
                )
                if started.get("deferred"):
                    # The reply hold parked this message: "kept and answered
                    # when she is around again", not a failure. `send` answers
                    # a parked message with `{"deferred": True, ...}` and **no
                    # run_id**, so reading `started["run_id"]` here raised
                    # KeyError, the fail-soft catch below relabelled it
                    # `interrupted`, and a late-night message was told it had
                    # failed. Record the park and return without dispatching:
                    # there is no run to settle.
                    await self.store.attach(job.route, job.message_id, started)
                    health_ok = True
                    return
                job.run_id = started["run_id"]
                await self.store.attach(job.route, job.message_id, started)
                while True:
                    settled = await self._settle(job)
                    if settled == "ok":
                        health_ok = True
                        return
                    if settled == "failed":
                        health_ok = False
                        health_error = "run_failed"
                        return
                    if settled == "cancelled":
                        # 用户停掉的投递既不是成功也不是故障。
                        return
                    if job.stop.is_set():
                        await self._stop_run(job, job.reason)
                        return
                    try:
                        await asyncio.wait_for(job.stop.wait(), timeout=0.05)
                    except TimeoutError:
                        pass
        except TimeoutError:
            # Before send returns, a turn may have been persisted without its run
            # identity. Stop dispatch and retain the claim; never guess a latest run.
            stop_reason = "timed_out" if job.run_id else "interrupted"
            health_ok = False
            health_error = "delivery_timeout"
        except asyncio.CancelledError:
            stop_reason = "interrupted"
        except Exception as exc:  # noqa: BLE001 - 一次投递失败不掀翻适配器
            stop_reason = "failed" if job.run_id else "interrupted"
            stop_error = "run_failed"
            health_ok = False
            health_error = f"{type(exc).__name__}: {exc}"
        finally:
            if stop_reason:
                try:
                    await self._stop_run(job, stop_reason, stop_error)
                except Exception:
                    # A durable pending claim prevents replay even if storage is down.
                    logger.warning("gateway: could not stop the run cleanly", exc_info=True)
                    self.state, self.error = "unavailable", "storage_unavailable"
            self._jobs.pop((job.route, job.message_id), None)
            board = getattr(self.ctx, "health", None)
            if board is not None and health_ok is not None:
                if health_ok:
                    board.report_ok("gateway")
                else:
                    board.report_failure("gateway", health_error or "delivery_failed")
            # A route this gateway freed can now own its parked messages: hand
            # the oldest waiter away. Cancelled mid-shutdown only delays delivery,
            # never drops it (the row survives as a deferred claim).
            try:
                await self._dispatch_parked()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.debug("parked dispatch skipped after settle", exc_info=True)

    async def _stop_run(self, job: _Job, reason: str, error: str | None = None) -> None:
        if job.run_id:
            # 任何终局结果（成功/失败/取消）都算已结算；空串才继续走取消路径。
            if await self._settle(job):
                return
            await self.store.finish(job.route, job.message_id, "cancelling")
            await self.ctx.runs.cancel(job.run_id)
            row = await self.store.get(job.route, job.message_id)
            outcome = await self.store.outcome(row)
            if outcome and outcome["run_status"] == "complete":
                if await self._settle(job):
                    return
        await self.store.finish(job.route, job.message_id, reason, error)
