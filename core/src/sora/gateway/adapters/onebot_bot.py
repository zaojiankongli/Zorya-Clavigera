# SnowLuma / OneBot v11 反向 WebSocket 适配器。
#
# QQ 原生会话由 SnowLuma 转成 OneBot v11；Core 不再自己实现 QQ 协议。
# SnowLuma 作为 wsClient 连到网关的 /onebot/ws（Universal role），Core 在
# 这条连接上收事件、发动作。连接鉴权用 Authorization: Bearer <token>，
# token 不进 URL、不进日志、不进状态读数。
#
# 与官方 QQ 适配器共用 claim 表、去重、投递与运行时；不复制第二套记忆或
# 状态所有权。默认关闭：SORA_ONEBOT_ENABLED 明确打开且 token 齐全才监听。

from __future__ import annotations

import asyncio
import logging
import re
import secrets
from collections import OrderedDict
from typing import Any
from uuid import uuid4

from sora.gateway.adapters.media_fetch import AttachmentFetcher, MediaFetchError
from sora.gateway.adapters.onebot_protocol import (
    IMAGE_ECHO_PREFIX,
    LOGIN_ECHO_PREFIX,
    RECORD_ECHO_PREFIX,
    OneBotInbound,
    decode,
    get_image_action,
    get_record_action,
    group_action,
    image_url_from_response,
    is_api_response,
    login_info_action,
    media_segment,
    parse_message_event,
    private_action,
    record_audio_from_response,
    reply_action,
    self_id_from_login_info,
)
from sora.gateway.config import (
    GROUP_CHATTER_MARKER,
    MAX_TEXT_CHARS,
    IncomingMessage,
    OneBotConfig,
)
from sora.gateway.http import GatewayError
from sora.ports.voice import transcribe_or_decline

#: 与官方适配器的被动回复等待同一量级；超时是「还没出结果」，不是失败。
DEFAULT_REPLY_TIMEOUT_S = 30.0
DEFAULT_RESEND_INTERVAL_S = 0.15
#: get_image 回包的等待上限；超时后按没有这张图片继续文本回合。
DEFAULT_IMAGE_ACTION_TIMEOUT_S = 3.0
#: 已回复过的事件键有界保留，防平台重推造成第二条气泡。
DELIVERED_LIMIT = 4096
#: 分条回合里相邻两条消息之间的等待（QQ 渠道拟人出站，2026-11-17）：与
#: 官方适配器同值，读起来像人在打字的先后到达。
BUBBLE_GAP_S = 1.2

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    """当前时刻的 ISO 字符串（带时区）。识别表按它排序与判断「最近」。"""

    from datetime import datetime

    return datetime.now().astimezone().isoformat()


class OneBotAdapter:
    """OneBot v11 反向 WS 通道：被动等待 SnowLuma 连入，事件进同一个 Core。"""

    name = "onebot"

    def __init__(
        self,
        gateway: Any,
        config: OneBotConfig,
        *,
        media_fetcher: AttachmentFetcher | None = None,
        reply_timeout_s: float = DEFAULT_REPLY_TIMEOUT_S,
        resend_interval_s: float = DEFAULT_RESEND_INTERVAL_S,
    ) -> None:
        self.gateway = gateway
        self.config = config
        self._media_fetcher = media_fetcher or AttachmentFetcher()
        self._reply_timeout_s = reply_timeout_s
        self._resend_interval_s = resend_interval_s
        self.state = "ready"
        self.last_error: str | None = None
        self.accepted_messages = 0
        self.rejected_messages = 0
        self.duplicate_messages = 0
        self.sent_messages = 0
        self.dropped_attachments = 0
        self.transcribe_ok = 0
        self.transcribe_failed = 0
        self.unreadable_events = 0
        self.connections = 0
        self.api_errors = 0
        self.group_unmentioned = 0
        self.group_disabled_messages = 0
        self.group_not_allowlisted_messages = 0
        self.proactive_sent = 0
        self.proactive_group_sent = 0
        self.proactive_skipped = 0
        self._delivered: OrderedDict[tuple[str, str], None] = OrderedDict()
        # 每条连接记住最近一次私聊的发送者：主动开口的目标由真实对话决定，
        # 不额外引入「默认收件人」配置（默认关，不打开就不往外发）。
        self._sessions: dict[Any, str | None] = {}
        # 同一条连接上见过的 self_id：偶发事件缺这个字段时群 @ 判定仍可用。
        self._session_self: dict[Any, str | None] = {}
        # 每条连接只查询一次登录账号；回包到达后写入 _session_self。
        self._login_requested: set[Any] = set()
        self.login_info_count = 0
        # get_image 补取下载地址：一张消息里多个 file 各自发动作，回包聚合后派发。
        self._pending_media: dict[str, dict[str, Any]] = {}
        self._pending_echo: dict[str, str] = {}
        self._pending_timers: dict[str, Any] = {}
        self._media_inflight: set[tuple[str, str]] = set()
        # 超时/回包后的派发是后台任务，保留强引用直到完成。
        self._background_tasks: set[Any] = set()
        # 写观众识别的后台任务单独一组：收尾时等它们全部完成，
        # 关闭之后还写一条会让「来过几次」比实际多。
        self._viewer_tasks: set[asyncio.Task[None]] = set()
        self._image_action_timeout_s = DEFAULT_IMAGE_ACTION_TIMEOUT_S
        self.image_actions_sent = 0
        self.image_actions_resolved = 0
        self.image_actions_failed = 0
        self.record_actions_sent = 0
        self.record_actions_resolved = 0
        self.record_actions_failed = 0
        self.inline_images_seen = 0
        self.image_retries_attempted = 0
        self.image_retries_resolved = 0
        self._proactive_delivered: OrderedDict[str, None] = OrderedDict()
        self.group_chatter_spoke = 0
        self.group_chatter_skipped_gap = 0
        self.group_chatter_skipped_busy = 0
        self.group_chatter_skipped_short = 0
        self.group_chatter_skipped_threshold = 0
        self.group_chatter_skipped_burst = 0
        self.group_wake_answered = 0

    # -- 生命周期 ---------------------------------------------------------

    def status(self) -> dict[str, Any]:
        """读数只含计数与错误码；token、地址、QQ 号都不出边界。"""

        return {
            "state": self.state,
            # 与 QQ 适配器读数同形：壳的渠道面板按 connected/error 渲染。
            "connected": self.connections > 0,
            "error": self.last_error,
            "accepted_messages": self.accepted_messages,
            "rejected_messages": self.rejected_messages,
            "duplicate_messages": self.duplicate_messages,
            "sent_messages": self.sent_messages,
            "dropped_attachments": self.dropped_attachments,
            "transcribe_ok": self.transcribe_ok,
            "transcribe_failed": self.transcribe_failed,
            "login_info_count": self.login_info_count,
            "image_actions_sent": self.image_actions_sent,
            "image_actions_resolved": self.image_actions_resolved,
            "image_actions_failed": self.image_actions_failed,
            "record_actions_sent": self.record_actions_sent,
            "record_actions_resolved": self.record_actions_resolved,
            "record_actions_failed": self.record_actions_failed,
            "inline_images_seen": self.inline_images_seen,
            "image_retries_attempted": self.image_retries_attempted,
            "image_retries_resolved": self.image_retries_resolved,
            "unreadable_events": self.unreadable_events,
            "api_errors": self.api_errors,
            "group_unmentioned": self.group_unmentioned,
            "group_disabled_messages": self.group_disabled_messages,
            "group_not_allowlisted_messages": self.group_not_allowlisted_messages,
            "proactive_sent": self.proactive_sent,
            "proactive_group_sent": self.proactive_group_sent,
            "proactive_skipped": self.proactive_skipped,
            "group_chatter_spoke": self.group_chatter_spoke,
            "group_chatter_skipped_gap": self.group_chatter_skipped_gap,
            "group_chatter_skipped_busy": self.group_chatter_skipped_busy,
            "group_chatter_skipped_short": self.group_chatter_skipped_short,
            "group_chatter_skipped_threshold": self.group_chatter_skipped_threshold,
            "group_chatter_skipped_burst": self.group_chatter_skipped_burst,
            "group_wake_answered": self.group_wake_answered,
        }

    async def start(self) -> None:
        # 反向 WS 是被动监听：没有出站连接可开（零 Provider 纪律）。
        # 订阅 Core 的广播，主动开口的事件才能找到这条通道。
        self.gateway.ctx.add_emitter(self._on_core_event)
        self.state = "ready"

    async def close(self) -> None:
        self.gateway.ctx.remove_emitter(self._on_core_event)
        self._sessions.clear()
        self._session_self.clear()
        self._login_requested.clear()
        for timer in self._pending_timers.values():
            timer.cancel()
        self._pending_timers.clear()
        self._pending_media.clear()
        self._pending_echo.clear()
        self._media_inflight.clear()
        for task in self._background_tasks:
            task.cancel()
        self._background_tasks.clear()
        pending = list(self._viewer_tasks)
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        self._viewer_tasks.clear()
        self.state = "stopped"

    def mark_unavailable(self, error: str) -> None:
        self.state = "unavailable"
        self.last_error = error

    def _spawn_viewer_note(self, *, sender: str, display_name: str) -> None:
        """观众识别（G7）：只有真的被接纳才记一次出现。

        两个接纳点共用这一条纪律：进观众池被接纳（群里没提到她的话），
        或开回合被接纳（私聊与 @ 到她的话）。去重、限速、白名单挡下的
        消息走不到这里，「来过几次」与刷了几条无关。
        """

        viewers = getattr(self.gateway, "viewers", None)
        if viewers is None or not getattr(viewers, "enabled", False):
            return
        task = asyncio.create_task(
            self._note_viewer(viewers, sender=sender, display_name=display_name),
            name="onebot-viewer-note",
        )
        self._viewer_tasks.add(task)
        task.add_done_callback(self._viewer_tasks.discard)

    async def _note_viewer(
        self, viewers: Any, *, sender: str, display_name: str
    ) -> None:
        """记一次出现。写库失败只记日志：识别是加分项，不该影响收消息。"""

        try:
            await viewers.note(
                platform="onebot",
                sender=sender,
                display_name=display_name,
                now=_now_iso(),
            )
        except Exception:  # noqa: BLE001 - 识别坏了不影响聊天
            logger.warning("viewer note failed", exc_info=True)

    # -- 连接 -------------------------------------------------------------

    def _authorized(self, websocket: Any) -> bool:
        expected = f"Bearer {self.config.token}".encode()
        provided = str(websocket.headers.get("authorization", "")).encode("utf-8")
        if not secrets.compare_digest(provided, expected):
            return False
        client = getattr(websocket, "client", None)
        host = getattr(client, "host", "") if client is not None else ""
        # ADR-06：不接受来自非 loopback 的通道连接。
        return host in {"127.0.0.1", "::1", "localhost"}

    async def handle(self, websocket: Any) -> None:
        """一条 SnowLuma 连接的整个生命周期（由 http.py 的 WS 路由调用）。"""

        await websocket.accept()
        if not self._authorized(websocket):
            self.rejected_messages += 1
            await websocket.close(code=1008)
            return
        self.connections += 1
        self._sessions[websocket] = None
        self._session_self[websocket] = None
        try:
            async for raw in websocket.iter_text():
                payload = decode(raw)
                if payload is None:
                    self.unreadable_events += 1
                    continue
                if is_api_response(payload):
                    self._note_api_response(payload)
                    self._remember_login_info(websocket, payload)
                    self._resolve_media_response(payload)
                    continue
                self._remember_self_id(websocket, payload)
                inbound = parse_message_event(
                    payload, known_self_id=self._session_self.get(websocket)
                )
                if inbound is None:
                    self.rejected_messages += 1
                    continue
                await self._dispatch(websocket, inbound)
        except Exception as exc:  # noqa: BLE001 - 一条连接断开不掀翻网关
            self.last_error = f"connection_closed: {type(exc).__name__}"
        finally:
            self.connections -= 1
            self._sessions.pop(websocket, None)
            self._session_self.pop(websocket, None)
            self._login_requested.discard(websocket)
            self._drop_pending_for(websocket)

    async def _request_media(
        self,
        websocket: Any,
        inbound: OneBotInbound,
        *,
        override_pending_images: tuple[str, ...] | None = None,
        already_collected: tuple[dict[str, Any], ...] = (),
        already_audio: tuple[tuple[bytes, str] | None, ...] = (),
        retried_tokens: tuple[str, ...] = (),
        skip_urls: tuple[str, ...] = (),
    ) -> None:
        """补取图片地址与语音转码字节；回包到齐或超时后派发。"""

        pending_images = (
            inbound.pending_image_files
            if override_pending_images is None
            else override_pending_images
        )
        pending_records = (
            () if override_pending_images is not None else inbound.pending_record_files
        )
        main_id = uuid4().hex[:12]
        entry: dict[str, Any] = {
            "ws": websocket,
            "inbound": inbound,
            "urls": [],
            "audio": [],
            "remaining": (
                len(pending_images) + len(pending_records)
            ),
            "key": (inbound.conversation_key, inbound.message_id),
            "already_collected": already_collected,
            "already_audio": already_audio,
            "retried_tokens": retried_tokens,
            "skip_urls": skip_urls,
            "is_retry": override_pending_images is not None,
            "target_retry_count": (
                len(pending_images) if override_pending_images is not None else 0
            ),
        }
        self._pending_media[main_id] = entry
        self._media_inflight.add(entry["key"])
        for token in pending_images:
            echo = f"{IMAGE_ECHO_PREFIX}{main_id}-{uuid4().hex[:6]}"
            await self._send_media_action(
                websocket, main_id, entry, echo,
                get_image_action(token, echo=echo), "image",
            )
        for token in pending_records:
            echo = f"{RECORD_ECHO_PREFIX}{main_id}-{uuid4().hex[:6]}"
            await self._send_media_action(
                websocket, main_id, entry, echo,
                get_record_action(token, echo=echo, out_format="wav"), "record",
            )
        if entry["remaining"] <= 0:
            self._finish_media(main_id)
            return
        loop = asyncio.get_running_loop()
        self._pending_timers[main_id] = loop.call_later(
            self._image_action_timeout_s, self._on_image_timeout, main_id
        )

    async def _send_media_action(
        self,
        websocket: Any,
        main_id: str,
        entry: dict[str, Any],
        echo: str,
        action: dict[str, Any],
        kind_name: str,
    ) -> None:
        self._pending_echo[echo] = main_id
        try:
            await websocket.send_json(action)
        except Exception:  # noqa: BLE001 - 一条连接断开不影响其它连接
            self.last_error = "send_failed"
            self._pending_echo.pop(echo, None)
            entry["remaining"] -= 1
            if kind_name == "image":
                self.image_actions_failed += 1
            else:
                self.record_actions_failed += 1
            return
        if kind_name == "image":
            self.image_actions_sent += 1
        else:
            self.record_actions_sent += 1

    def _resolve_media_response(self, payload: Any) -> None:
        """两类动作回包按 echo 前缀归到同一条消息。"""

        echo = str(payload.get("echo") or "") if isinstance(payload, dict) else ""
        main_id = self._pending_echo.pop(echo, None)
        if main_id is None:
            return
        entry = self._pending_media.get(main_id)
        if entry is None:
            return
        if echo.startswith(IMAGE_ECHO_PREFIX):
            url = image_url_from_response(payload)
            if url is None:
                self.image_actions_failed += 1
            else:
                entry["urls"].append(url)
                self.image_actions_resolved += 1
        elif echo.startswith(RECORD_ECHO_PREFIX):
            audio = record_audio_from_response(payload)
            if audio is None:
                self.record_actions_failed += 1
            else:
                entry["audio"].append(audio)
                self.record_actions_resolved += 1
        else:
            return
        entry["remaining"] -= 1
        if entry["remaining"] <= 0:
            self._finish_media(main_id)

    def _finish_media(self, main_id: str) -> None:
        """回包到齐或超时：清掉映射，按已拿到的媒体继续派发。"""

        timer = self._pending_timers.pop(main_id, None)
        if timer is not None:
            timer.cancel()
        entry = self._pending_media.pop(main_id, None)
        if entry is None:
            return
        for echo, mid in list(self._pending_echo.items()):
            if mid == main_id:
                del self._pending_echo[echo]
        # key 留在 _media_inflight 里直到后台派发结束：`_delivered` 要等回复真的
        # 发出去才落笔，中间这段窗口（submit 重放轮询最长约 30 秒）里平台若重推
        # 同一条媒体事件，摘掉 key 会让它重新走一次 _request_media 并开第二个回合。
        task = asyncio.create_task(
            self._dispatch(
                entry["ws"],
                entry["inbound"],
                extra_image_urls=tuple(entry["urls"]),
                extra_audio=tuple(entry["audio"]),
                media_lookup_done=True,
                already_collected=tuple(entry.get("already_collected", ())),
                already_audio=tuple(entry.get("already_audio", ())),
                retried_tokens=tuple(entry.get("retried_tokens", ())),
                skip_urls=tuple(entry.get("skip_urls", ())),
                is_retry_resolution=bool(entry.get("is_retry", False)),
                target_retry_count=int(entry.get("target_retry_count", 0)),
            )
        )
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        task.add_done_callback(lambda _t: self._media_inflight.discard(entry["key"]))

    def _on_image_timeout(self, main_id: str) -> None:
        self._finish_media(main_id)

    def _drop_pending_for(self, websocket: Any) -> None:
        """连接关闭时丢掉还没派发的消息，不往已关闭的连接上发动作。"""

        for main_id, entry in list(self._pending_media.items()):
            if entry["ws"] is not websocket:
                continue
            timer = self._pending_timers.pop(main_id, None)
            if timer is not None:
                timer.cancel()
            del self._pending_media[main_id]
            self._media_inflight.discard(entry["key"])
            for echo, mid in list(self._pending_echo.items()):
                if mid == main_id:
                    del self._pending_echo[echo]

    def _remember_login_info(self, websocket: Any, payload: Any) -> None:
        """登录查询的回包只更新 self_id；QQ 号不进读数或日志。"""

        value = self_id_from_login_info(payload)
        if value is None or websocket not in self._login_requested:
            return
        self._session_self[websocket] = value
        self.login_info_count += 1

    async def _request_login_info(self, websocket: Any) -> None:
        """同一条连接只查询一次；发送失败记在既有 send_failed 读数里。"""

        if websocket in self._login_requested:
            return
        self._login_requested.add(websocket)
        try:
            await websocket.send_json(
                login_info_action(echo=f"{LOGIN_ECHO_PREFIX}{uuid4().hex[:8]}")
            )
        except Exception:  # noqa: BLE001 - 一条连接断开不影响其它连接
            self.last_error = "send_failed"

    def _remember_self_id(self, websocket: Any, payload: Any) -> None:
        """缓存事件自带的 self_id；脏值不覆盖连接上已有的读数。"""

        raw = payload.get("self_id") if isinstance(payload, dict) else None
        if isinstance(raw, bool) or not isinstance(raw, (int, str)):
            return
        value = str(raw)
        if not value or len(value) > 128 or any(ord(c) < 32 for c in value):
            return
        self._session_self[websocket] = value

    def _note_api_response(self, payload: Any) -> None:
        """动作回包的失败要在诊断面看得见；回包内容从不进入读数或日志。"""

        retcode = payload.get("retcode") if isinstance(payload, dict) else None
        if retcode in (0, "0", None):
            return
        self.api_errors += 1
        self.last_error = "onebot_api_failed"

    async def _on_core_event(
        self, type_: str, payload: dict[str, Any], _seq: int
    ) -> None:
        """她主动开口时把那句话发给最近一次私聊的 QQ 号。

        默认关；打开后也只发给真实对话里出现过的发送者，且同一条主动消息
        只发一次。配置了群号时同一句也发到那个群（每次广播只发一条群动作）。
        事件来自 Core 的同一个广播漏斗，桌面与这条通道看到同一句话。
        """

        if not self.config.proactive or type_ != "conversation.message":
            return
        # 用「键存在」识别主动消息：initiative_speaker 的 reason 可能取 None，
        # 普通的 conversation.message 事件不带这个键。
        if payload.get("role") != "assistant" or "initiative_reason" not in payload:
            return
        text = payload.get("content")
        if not isinstance(text, str) or not text.strip():
            self.proactive_skipped += 1
            return
        mid = str(payload.get("id") or f"seq-{_seq}")
        if mid in self._proactive_delivered:
            self.proactive_skipped += 1
            return
        targets = [(ws, sender) for ws, sender in self._sessions.items() if sender]
        group_id = self.config.proactive_group_id
        if not targets and not group_id:
            self.proactive_skipped += 1
            return
        for websocket, sender in targets:
            try:
                await websocket.send_json(
                    private_action(str(sender), text, echo=f"proactive-{mid}")
                )
            except Exception:  # noqa: BLE001 - 一条连接断开不影响其它连接
                self.last_error = "send_failed"
                continue
            self.proactive_sent += 1
        if group_id:
            # 群动作每次广播只发一条：多连接共用其中一条连接作为出口。
            carrier = targets[0][0] if targets else next(iter(self._sessions), None)
            if carrier is None:
                self.proactive_skipped += 1
            else:
                try:
                    await carrier.send_json(
                        group_action(group_id, text, echo=f"proactive-group-{mid}")
                    )
                except Exception:  # noqa: BLE001 - 群动作失败不影响私聊
                    self.last_error = "send_failed"
                else:
                    self.proactive_group_sent += 1
        self._proactive_delivered[mid] = None
        while len(self._proactive_delivered) > DELIVERED_LIMIT:
            self._proactive_delivered.popitem(last=False)

    def _group_wake_allows(self, inbound: OneBotInbound) -> bool:
        """群里有人直接喊到她的名字（如「早空，…」）就算叫她。

        唤醒即时回应，不受水群节流——这是被点名，不是自己凑热闹。
        """

        text = inbound.text
        if not text:
            return False
        for word in self.config.group_wake_words:
            if not word:
                continue
            pattern = (
                rf"(^|[\s，。！？、,.!?；:：]){re.escape(word)}"
                rf"($|[\s，。！？、,.!?；:：])"
            )
            if re.search(pattern, text):
                return True
        return False

    def _group_chatter_allows(self, inbound: OneBotInbound) -> bool:
        """群里没 @ 到她、也没喊她名字时，是否挑这一条自己插一句（水群）。

        决策在 presence 层的 GroupChatter：档位映射冷却、短窗口密度与触发条数，
        强信号（问句/求助/情绪/争执/带媒体）越过累计阈值；这里只负责忙判定与计数。
        """

        chatter = getattr(self.gateway, "group_chatter", None)
        if chatter is None:
            return False
        runs = getattr(self.gateway.ctx, "runs", None)
        if runs is not None and runs.has_active_run():
            self.group_chatter_skipped_busy += 1
            return False
        has_media = bool(
            inbound.image_urls
            or inbound.pending_image_files
            or inbound.inline_image_bytes
            or inbound.media_sources
            or inbound.pending_record_files
        )
        allowed, reason = chatter.should_speak(
            room=inbound.conversation_key,
            text=inbound.text,
            has_media=has_media,
        )
        if not allowed:
            if reason == "skipped_cooldown":
                self.group_chatter_skipped_gap += 1
            elif reason == "skipped_density":
                self.group_chatter_skipped_burst += 1
            elif reason == "skipped_threshold":
                self.group_chatter_skipped_threshold += 1
            elif reason == "skipped_unscored":
                self.group_chatter_skipped_short += 1
            return False
        self.group_chatter_spoke += 1
        return True
    async def _dispatch(
        self,
        websocket: Any,
        inbound: OneBotInbound,
        *,
        extra_image_urls: tuple[str, ...] = (),
        extra_audio: tuple[tuple[bytes, str], ...] = (),
        media_lookup_done: bool = False,
        already_collected: tuple[dict[str, Any], ...] = (),
        already_audio: tuple[tuple[bytes, str] | None, ...] = (),
        retried_tokens: tuple[str, ...] = (),
        skip_urls: tuple[str, ...] = (),
        is_retry_resolution: bool = False,
        target_retry_count: int = 0,
    ) -> None:
        if self.config.allowed_senders and inbound.sender_id not in self.config.allowed_senders:
            self.rejected_messages += 1
            return
        key = (inbound.conversation_key, inbound.message_id)
        if key in self._delivered:
            self.duplicate_messages += 1
            self._delivered.move_to_end(key)
            return
        chatter_turn = False
        if inbound.kind == "group" and not self.config.group_enabled:
            # 群聊总开关关着：群里任何消息（含 @ 她）都不进入对话，私聊照常。
            self.group_disabled_messages += 1
            self.rejected_messages += 1
            return
        if (
            inbound.kind == "group"
            and self.config.group_allowlist
            and inbound.conversation_key not in self.config.group_allowlist
        ):
            # 白名单之外群的一条都不处理：不进对话、不进观众池。
            self.group_not_allowlisted_messages += 1
            self.rejected_messages += 1
            return
        if (
            inbound.kind == "group"
            and self.config.group_require_at
            and not inbound.at_self
        ):
            # 名字唤醒：喊到她就立即回，不受水群节流；否则按频率驱动决定是否插话。
            # 通过后落进下面的正常回合（图片走媒体链路、vision 看图、回复分条发回群）。
            if self._group_wake_allows(inbound):
                self.group_wake_answered += 1
            elif not self._group_chatter_allows(inbound):
                # 连接上还没见过 self_id 时查询登录账号：回包到达后，
                # 同一连接上后续缺字段的群事件就能判定 at 指向谁。
                if self._session_self.get(websocket) is None:
                    await self._request_login_info(websocket)
                # 不接话：不开回合、不写记忆——但这条话仍然可以进观众池，
                # 让「现在值不值得回应一句」有东西可看。池子是内存的，不进数据库。
                self.group_unmentioned += 1
                self.rejected_messages += 1
                audience = getattr(self.gateway, "audience", None)
                if audience is not None:
                    verdict = audience.ingest(
                        platform="onebot",
                        room=inbound.conversation_key,
                        sender=inbound.sender_id,
                        text=inbound.text,
                    )
                    if verdict == "accepted":
                        self._spawn_viewer_note(
                            sender=inbound.sender_id, display_name=inbound.sender_name
                        )
                self._delivered[key] = None
                return
            else:
                chatter_turn = True
            # 通过节流：不 return，继续走正常回合处理。
        if key in self._media_inflight and not media_lookup_done:
            self.duplicate_messages += 1
            return
        if (
            inbound.pending_image_files or inbound.pending_record_files
        ) and not media_lookup_done:
            await self._request_media(websocket, inbound)
            return

        if is_retry_resolution:
            missing_action_urls = target_retry_count - len(extra_image_urls)
            if missing_action_urls > 0:
                self.dropped_attachments += missing_action_urls

        attachments, audio, retry_tokens, new_skip_urls = await self._collect_media(
            inbound,
            extra_image_urls,
            extra_audio,
            already_collected=already_collected,
            already_audio=already_audio,
            retried_tokens=retried_tokens,
            skip_urls=skip_urls,
            is_retry_resolution=is_retry_resolution,
        )

        if retry_tokens and websocket in self._sessions:
            self.image_retries_attempted += len(retry_tokens)
            await self._request_media(
                websocket,
                inbound,
                override_pending_images=tuple(retry_tokens),
                already_collected=tuple(attachments),
                already_audio=tuple(audio),
                retried_tokens=tuple(set(retried_tokens) | set(retry_tokens)),
                skip_urls=tuple(set(skip_urls) | set(new_skip_urls)),
            )
            return

        # 转码回包失败或超时的语音段也要在正文里说明，不能静默消失。
        if media_lookup_done and not is_retry_resolution:
            missing = len(inbound.pending_record_files) - len(extra_audio)
            if missing > 0:
                audio.extend([None] * missing)
        # 拼装后的正文仍受 IncomingMessage.text 的长度上限约束：转写说明加在
        # 已经接近上限的事件文本后面，整条消息会以「脏事件」被丢弃，而附件
        # 引用已经入库，那条消息就变成没人引用的一段字节。
        text = (inbound.text + await self._transcribe_audio(audio))[:MAX_TEXT_CHARS]
        try:
            message = IncomingMessage(
                channel="onebot",
                sender_id=inbound.sender_id,
                conversation_key=inbound.conversation_key,
                message_id=inbound.message_id,
                text=text,
                speaker_name=inbound.sender_name,
                attachments=attachments,
            )
        except Exception:  # noqa: BLE001 - 脏事件只计数，不掀翻连接
            self.rejected_messages += 1
            return
        self.accepted_messages += 1
        self._spawn_viewer_note(
            sender=inbound.sender_id, display_name=inbound.sender_name
        )
        # 群消息不覆盖私聊目标：主动开口只找最近跟她私聊过的人。
        if inbound.kind == "private":
            self._sessions[websocket] = inbound.sender_id
        try:
            reply, media_assets, bubbles = await self._answer(
                message,
                turn_origin=(
                    GROUP_CHATTER_MARKER if chatter_turn else None
                ),
                memory_scope=(
                    f"group:{inbound.conversation_key}"
                    if inbound.kind == "group"
                    else "private"
                ),
            )
        except Exception:  # noqa: BLE001 - 一次回合失败不掀翻连接
            self.last_error = "answer_failed"
            return
        if reply is None:
            return
        segments = await self._outbound_segments(media_assets)
        try:
            if not bubbles:
                await websocket.send_json(
                    reply_action(
                        inbound,
                        reply,
                        echo=f"{inbound.message_id}-{uuid4().hex[:8]}",
                        segments=segments or None,
                    )
                )
                self.sent_messages += 1
            else:
                # 分条回合逐条发出：条与条之间隔一小会儿（QQ 渠道拟人出站，
                # 2026-11-17）；媒体段挂在第一条上，整轮不丢字。
                for index, bubble_text in enumerate(bubbles):
                    if index:
                        await asyncio.sleep(BUBBLE_GAP_S)
                    await websocket.send_json(
                        reply_action(
                            inbound,
                            bubble_text,
                            echo=f"{inbound.message_id}-{uuid4().hex[:8]}",
                            segments=(segments or None) if index == 0 else None,
                        )
                    )
                    self.sent_messages += 1
        except Exception as exc:  # noqa: BLE001 - 发不出去就别记成已发
            self.last_error = f"send_failed: {type(exc).__name__}"
            return
        self._delivered[key] = None
        while len(self._delivered) > DELIVERED_LIMIT:
            self._delivered.popitem(last=False)

    async def _outbound_segments(self, media_assets: list) -> list[dict]:
        """把助手回复的媒体资产读回字节并构造 OneBot 消息段。

        读不到字节的引用跳过并计数。文本部分由 reply_action 单独拼接，
        调用方只需提供媒体段的顺序。
        """

        segs: list[dict] = []
        for asset in media_assets:
            object_key = str(asset.get("object_key") or "")
            media_type = str(asset.get("media_type") or "")
            if not object_key or not media_type:
                self.dropped_attachments += 1
                continue
            try:
                data = self.gateway.ctx.utterance_assets.read(object_key)
            except Exception:  # noqa: BLE001 - 一段媒体读不到不影响其它段
                self.dropped_attachments += 1
                continue
            segs.append(media_segment(media_type, data))
        return segs

    async def _collect_media(
        self,
        inbound: OneBotInbound,
        extra_image_urls: tuple[str, ...] = (),
        extra_audio: tuple[tuple[bytes, str], ...] = (),
        *,
        already_collected: tuple[dict[str, Any], ...] = (),
        already_audio: tuple[tuple[bytes, str] | None, ...] = (),
        retried_tokens: tuple[str, ...] = (),
        skip_urls: tuple[str, ...] = (),
        is_retry_resolution: bool = False,
    ) -> tuple[list[dict[str, Any]], list[tuple[bytes, str] | None], list[str], list[str]]:
        """媒体字节 → 对象仓引用；失败只计数，与官方适配器同一容错等级。

        base64 段直接写入；URL 段走下载门。图片按 image/png 标注，
        语音/视频/文件段的标注来自协议层的段类型，编码格式未识别。
        语音段的字节同时交给识别路，下载失败记 None。
        """

        fallback_map = dict(inbound.image_fallbacks)
        sources: list[tuple[str, str]] = []
        for url in inbound.image_urls:
            if url not in skip_urls:
                sources.append((url, "image/png"))
        for url in extra_image_urls:
            sources.append((url, "image/png"))
        if not already_audio:
            sources.extend(inbound.media_sources)

        refs: list[dict[str, Any]] = list(already_collected)
        seen: set[str] = {
            str(r.get("asset_id")) for r in already_collected if r.get("asset_id")
        }
        audio: list[tuple[bytes, str] | None] = list(already_audio)

        async def keep(data: bytes, media_type: str) -> bool:
            ref = await self.gateway.store_asset(data, media_type=media_type)
            if ref is None:
                self.dropped_attachments += 1
                return False
            asset_id = str(ref.get("asset_id") or "")
            if asset_id not in seen:
                seen.add(asset_id)
                refs.append({**ref, "alt": ""})
            return True

        if not already_collected and not is_retry_resolution:
            for data in inbound.inline_image_bytes:
                await keep(data, "image/png")
            self.inline_images_seen += len(inbound.inline_image_bytes)

        for data, media_type in extra_audio:
            stored = await keep(data, media_type)
            audio.append((data, media_type) if stored else None)

        retry_tokens: list[str] = []
        failed_urls: list[str] = []

        for url, media_type in sources:
            is_audio = media_type.startswith("audio/")
            is_from_retry = is_retry_resolution and url in extra_image_urls
            try:
                data = await self._media_fetcher.fetch(url)
            except MediaFetchError:
                fallback_token = fallback_map.get(url)
                if (
                    fallback_token is not None
                    and fallback_token not in retried_tokens
                    and not is_from_retry
                ):
                    retry_tokens.append(fallback_token)
                    failed_urls.append(url)
                else:
                    self.dropped_attachments += 1
                    if is_audio:
                        audio.append(None)
                continue
            except Exception:  # noqa: BLE001 - 一段媒体的意外不该掀翻会话
                fallback_token = fallback_map.get(url)
                if (
                    fallback_token is not None
                    and fallback_token not in retried_tokens
                    and not is_from_retry
                ):
                    retry_tokens.append(fallback_token)
                    failed_urls.append(url)
                else:
                    self.dropped_attachments += 1
                    if is_audio:
                        audio.append(None)
                continue

            stored = await keep(data, media_type)
            if stored and is_from_retry:
                self.image_retries_resolved += 1
            if is_audio:
                audio.append((data, media_type) if stored else None)

        return refs, audio, retry_tokens, failed_urls

    async def _transcribe_audio(self, audio: list[tuple[bytes, str] | None]) -> str:
        """语音段字节交给已配置的 ASR Provider；未配置或失败时诚实标注。

        字节原样送出，编码格式由 Provider 判定，Core 不解析音频容器。
        """

        if not audio:
            return ""
        recognizer = self.gateway.ctx.recognizer
        transcripts: list[str] = []
        failed = 0
        for item in audio:
            result = None
            if item is not None and recognizer is not None:
                data, mime_type = item
                result = await transcribe_or_decline(
                    recognizer, audio=data, mime_type=mime_type
                )
            transcript = str((result or {}).get("transcript") or "").strip()
            if result is not None and result.get("ok") and transcript:
                transcripts.append(transcript)
                self.transcribe_ok += 1
            else:
                failed += 1
                self.transcribe_failed += 1
        note = ""
        if transcripts:
            note += f"（语音转写：{'；'.join(transcripts)}）"
        if failed:
            note += "（收到一段语音，未能转写）"
        return note

    async def _answer(
        self,
        message: IncomingMessage,
        turn_origin: str | None = None,
        memory_scope: str | None = None,
    ) -> tuple[str | None, list[dict], list[str] | None]:
        """submit 的 202 是「回合还在跑」：重放同一请求等结果，不另开跑。

        返回 (reply_text, media_assets, bubbles)。媒体资产为空时第二个元素是
        空列表，调用方据此决定只发文本还是构造带媒体段的消息数组；``bubbles``
        是这一轮全部气泡按说话顺序的列表（None = 单条回复，与从前逐字节一致），
        有它时分条逐条发出、条与条之间隔一小会儿。
        """

        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._reply_timeout_s
        while True:
            try:
                payload, status = await self.gateway.submit(
                    message,
                    self.config.account_id,
                    turn_origin=turn_origin,
                    memory_scope=memory_scope,
                )
            except GatewayError as exc:
                if exc.retry and loop.time() < deadline:
                    await asyncio.sleep(self._resend_interval_s)
                    continue
                self.last_error = None if exc.retry else exc.code
                return None, [], None
            media = payload.get("reply_media_assets") if status == 200 else None
            if status == 200 and isinstance(payload.get("reply_text"), str):
                reply_text = str(payload["reply_text"])
                if not reply_text.strip() and not media:
                    # 模型偶尔给出空内容：不把空白消息发到群里。短时间内重读
                    # 同一请求；仍然为空才记失败。
                    if loop.time() < deadline:
                        await asyncio.sleep(0.2)
                        continue
                    self.last_error = "empty_reply"
                    return None, [], None
                assets = media if isinstance(media, list) else []
                bubbles = payload.get("reply_bubbles")
                if not isinstance(bubbles, list) or not bubbles:
                    bubbles = None
                return (
                    reply_text,
                    assets,
                    [str(item) for item in bubbles] if bubbles is not None else None,
                )
            if status != 202:
                code = str(payload.get("error", {}).get("code") or "unavailable")
                # 回复已写入但结局读取撞上记忆修订号的短暂窗口时，重试一次
                # 同一请求即可读到稳定后的回复；仍然取不到才按失败处理。
                if code == "reply_unavailable" and loop.time() < deadline:
                    await asyncio.sleep(0.2)
                    continue
                self.last_error = code
                return None, [], None
            if loop.time() >= deadline:
                self.last_error = None
                return None, [], None
            await asyncio.sleep(self._resend_interval_s)


__all__ = ["OneBotAdapter"]
