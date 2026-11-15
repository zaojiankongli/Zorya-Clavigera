# Twitch 直播弹幕通道（live-presence G3）。
#
# Twitch 的聊天走 IRC over TLS：只读不需要任何凭据，用一个匿名昵称
# （justinfan 加随机数字）就能连。发言才需要 OAuth，而发言不走这条通道——
# 她的回应仍然从 Core 的回合路径出去，由壳或网关决定怎么发。
#
# 三条纪律：
#
# * 默认关：SORA_TWITCH_CHANNEL 明确填了才连。一个装了桌面陪伴的人不该因为
#   装过这个适配器就连去别人的直播间。
# * 只进观众池，不开回合。弹幕是「值不值得回应一句」的素材，不是用户说的话。
# * 断线退避重连：IRC 会被服务端周期断开，这是正常现象，不是错误。

from __future__ import annotations

import asyncio
import logging
import os
import random
import re
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

#: Twitch IRC 的地址与端口（TLS）。
TWITCH_HOST = "irc.chat.twitch.tv"
TWITCH_PORT = 6697

#: 一次连接的读取上限；超过之后重连，避免一条半死的连接一直挂着。
READ_TIMEOUT_S = 300.0
#: 退避重连：从两秒翻倍到一分钟封顶。
MAX_BACKOFF_S = 60.0

#: 一条 IRC 私聊行的形状：`:nick!nick@nick.tmi.twitch.tv PRIVMSG #channel :text`
_PRIVMSG = re.compile(
    r"^:(?P<nick>[^!\s]+)![^\s]*\s+PRIVMSG\s+#(?P<channel>\S+)\s+:(?P<text>.*)$"
)
#: PING 要回 PONG，否则服务端会断开。
_PING = re.compile(r"^PING\s+:(?P<token>.+)$")


@dataclass(frozen=True)
class TwitchChatConfig:
    """Twitch 弹幕通道的设置。默认关；填了频道才连。"""

    channel: str = ""
    error: str | None = None

    @property
    def configured(self) -> bool:
        return bool(self.channel or self.error)

    @property
    def listening(self) -> bool:
        """只有频道名合法的启用态才真的去连。"""

        return bool(self.channel) and self.error is None

    @classmethod
    def from_env(cls, *, environ: Mapping[str, str] | None = None) -> TwitchChatConfig:
        from sora.config import provider_env_file_settings

        env = os.environ if environ is None else environ
        file_settings = provider_env_file_settings()

        def pick(name: str) -> str:
            return (env.get(name, "") or file_settings.get(name, "")).strip()

        raw = pick("SORA_TWITCH_CHANNEL").lower().lstrip("#")
        if not raw:
            return cls()
        if not re.fullmatch(r"[a-z0-9_]{1,25}", raw):
            # 频道名有明确规则；填错时给可见错误，不去猜一个近似的名字。
            return cls(error="invalid_channel")
        return cls(channel=raw)


def parse_privmsg(line: str) -> tuple[str, str, str] | None:
    """解析一行私聊：返回 (频道, 发送者, 正文)，不是私聊行则 None。"""

    match = _PRIVMSG.match(line.strip())
    if match is None:
        return None
    text = match.group("text").strip()
    if not text:
        return None
    return match.group("channel"), match.group("nick"), text


def _now_iso() -> str:
    """当前时刻的 ISO 字符串（带时区）。识别表按它排序与判断「最近」。"""

    from datetime import datetime

    return datetime.now().astimezone().isoformat()


def anonymous_nick() -> str:
    """只读连接的匿名昵称。服务端不校验口令，昵称也就不用保密。"""

    return f"justinfan{random.randint(10000, 99999)}"


def backoff_seconds(attempt: int) -> float:
    """第 attempt 次重连前等多久：两秒翻倍，一分钟封顶。"""

    return min(MAX_BACKOFF_S, 2.0 * (2 ** min(attempt, 5)))


#: USERNOTICE 的 msg-id 到事件种类的映射。其余（比如订阅升级的具体档位）
#: 属于同一类事件的不同说法，归并到 subscription。
MSG_ID_TO_EVENT: dict[str, str] = {
    "sub": "subscription",
    "resub": "subscription",
    "subgift": "subscription",
    "submysterygift": "subscription",
    "giftpaidupgrade": "subscription",
    "raid": "raid",
}


def _tags(line: str) -> dict[str, str]:
    """IRCv3 的 tags 段解析：`@a=b;c=d :nick!... PRIVMSG ...`。"""

    if not line.startswith("@"):
        return {}
    head, _, _rest = line.partition(" ")
    tags: dict[str, str] = {}
    for pair in head[1:].split(";"):
        key, _, value = pair.partition("=")
        if key:
            tags[key] = value
    return tags


def parse_usernotice(line: str) -> tuple[str, str, str, str] | None:
    """解析一条 USERNOTICE：返回 (事件种类, 频道, 发送者, 正文)，否则 None。"""

    tags = _tags(line)
    msg_id = tags.get("msg-id", "")
    event = MSG_ID_TO_EVENT.get(msg_id)
    if event is None:
        return None
    match = re.search(r"PRIVMSG\s+#(\S+)\s+:(.*)$", line)
    if match is None:
        # USERNOTICE 的正文在 : 之后，与 PRIVMSG 同一位置；上面那条正则只认
        # 带 PRIVMSG 关键字的行，这里换成 USERNOTICE 的形状。
        match = re.search(r"USERNOTICE\s+#(\S+)\s*(?::(.*))?$", line)
    if match is None:
        return None
    channel = match.group(1)
    text = (match.group(2) or "").strip()
    sender = tags.get("login") or tags.get("display-name") or "system"
    if not text:
        # 没有正文的事件仍然有意义（一次 raid 本身就是要说的事），给它一句
        # 可读的替代，否则它进不了池。
        text = {"subscription": "订阅了", "raid": "发起了 raid"}.get(event, event)
    return event, channel, sender, text


class TwitchChatAdapter:
    """只读弹幕：连上去，把每条消息丢进观众池。"""

    name = "twitch"

    def __init__(
        self,
        gateway: Any,
        config: TwitchChatConfig,
        *,
        connect: Any | None = None,
    ) -> None:
        self.gateway = gateway
        self.config = config
        self._connect = connect
        self._task: asyncio.Task[None] | None = None
        self._stopped = False
        self.counters = {"lines": 0, "messages": 0, "reconnects": 0}
        #: 写观众识别的后台任务。收尾时要等它们，否则关闭连接后还会写一条。
        self._viewer_tasks: set[asyncio.Task[None]] = set()

    async def _open(self) -> tuple[Any, Any]:
        if self._connect is not None:
            return await self._connect()
        import ssl

        context = ssl.create_default_context()
        return await asyncio.open_connection(TWITCH_HOST, TWITCH_PORT, ssl=context)

    async def run(self) -> None:
        """连接循环。取消是正常的收场方式。"""

        attempt = 0
        while not self._stopped:
            lines_before = self.counters["lines"]
            try:
                reader, writer = await self._open()
                try:
                    await self._serve(reader, writer)
                finally:
                    # 每次会话结束都关掉这半条连接：异常路径不留 socket 给回收。
                    writer.close()
                    with suppress(Exception):
                        await writer.wait_closed()
                if self.counters["lines"] > lines_before:
                    # 只有真的跑过一段才算「连上了」：刚连上就被断开的循环不该把
                    # 退避重置成固定两秒，否则对平台是一场稳定的重连风暴。
                    attempt = 0
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - 断线是常态，不是错误
                logger.warning("twitch chat connection ended: %s", type(exc).__name__)
            if self._stopped:
                return
            self.counters["reconnects"] += 1
            await asyncio.sleep(backoff_seconds(attempt))
            attempt += 1

    async def _serve(self, reader: Any, writer: Any) -> None:
        writer.write((f"NICK {anonymous_nick()}\r\n").encode())
        # tags 让行里带上 msg-id，订阅与 raid 要靠它认出来；命令能力让服务端
        # 把 USERNOTICE 送过来。不请求这两项时事件根本不会到达。
        writer.write(b"CAP REQ :twitch.tv/tags twitch.tv/commands\r\n")
        writer.write((f"JOIN #{self.config.channel}\r\n").encode())
        await writer.drain()
        while not self._stopped:
            raw = await asyncio.wait_for(reader.readline(), timeout=READ_TIMEOUT_S)
            if not raw:
                return
            line = raw.decode("utf-8", "ignore").strip()
            if not line:
                continue
            self.counters["lines"] += 1
            ping = _PING.match(line)
            if ping is not None:
                writer.write((f"PONG :{ping.group('token')}\r\n").encode())
                await writer.drain()
                continue
            if "USERNOTICE" in line:
                notice = parse_usernotice(line)
                if notice is not None:
                    event, channel, nick, text = notice
                    self._ingest(channel=channel, nick=nick, text=text, event=event)
                continue
            parsed = parse_privmsg(line)
            if parsed is None:
                continue
            channel, nick, text = parsed
            self._ingest(channel=channel, nick=nick, text=text)

    def _ingest(self, *, channel: str, nick: str, text: str, event: str = "") -> None:
        audience = getattr(self.gateway, "audience", None)
        if audience is None:
            return
        verdict = audience.ingest(
            platform="twitch",
            room=channel,
            sender=nick,
            text=text,
            event=event,
        )
        if verdict != "accepted":
            return
        self.counters["messages"] += 1
        # 观众识别（G7）：只有真的进了池才记一次出现。被去重或限速挡下的重复消息
        # 不该让「来过几次」往上走——那个数说的是这个人出现过几次，不是刷了几条。
        viewers = getattr(self.gateway, "viewers", None)
        if viewers is None or not getattr(viewers, "enabled", False):
            return
        task = asyncio.create_task(
            self._note_viewer(viewers, platform="twitch", sender=nick),
            name="twitch-viewer-note",
        )
        self._viewer_tasks.add(task)
        task.add_done_callback(self._viewer_tasks.discard)

    async def _note_viewer(self, viewers: Any, *, platform: str, sender: str) -> None:
        """记一次出现。写库失败只记日志：识别是加分项，不该影响收弹幕。"""

        try:
            await viewers.note(platform=platform, sender=sender, now=_now_iso())
        except Exception:  # noqa: BLE001 - 识别坏了不影响聊天
            logger.warning("viewer note failed", exc_info=True)

    async def start(self) -> None:
        """网关的生命周期钩子。不监听就什么都不做。"""

        if self._task is not None:
            return
        if not self.config.listening:
            return
        self._task = asyncio.create_task(self.run(), name="twitch-chat")

    async def close(self) -> None:
        self._stopped = True
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        # 收尾等写识别的任务落地：关闭之后还写一条会让「来过几次」比实际多。
        pending = list(self._viewer_tasks)
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    def mark_unavailable(self, reason: str) -> None:
        """共享存储没准备好时不连：没有观众池可写，连上去也只是空转。"""

        self._stopped = True
        self.config = TwitchChatConfig(channel=self.config.channel, error=reason)

    def status(self) -> dict[str, Any]:
        return {
            "channel": self.config.channel or None,
            "connected": self._task is not None and not self._task.done(),
            "counters": dict(self.counters),
        }
