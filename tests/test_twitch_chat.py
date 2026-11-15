# G3：Twitch 弹幕接入与观众池规模随节奏档。
#
# 两条边界：只读连接不需要凭据（匿名昵称即可），且它只往观众池里放消息——弹幕是
# 「值不值得回应一句」的素材，不开回合、不写数据库。池的规模随节奏档，因为直播
# 的弹幕量与群聊不是一个量级。

from __future__ import annotations

import asyncio

from sora.gateway.adapters.twitch_chat import (
    TwitchChatAdapter,
    TwitchChatConfig,
    anonymous_nick,
    backoff_seconds,
    parse_privmsg,
    parse_usernotice,
)
from sora.gateway.audience import POOL_SHAPES, AudiencePool, pool_for_cadence


class _Gateway:
    def __init__(self) -> None:
        self.audience = AudiencePool(clock=lambda: 0.0)


class _FakeWriter:
    def __init__(self) -> None:
        self.sent: list[str] = []
        self.closed = False

    def write(self, data: bytes) -> None:
        self.sent.append(data.decode())

    async def drain(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        return None


class _FakeReader:
    """按脚本吐行的读取端，脚本用完就 EOF。"""

    def __init__(self, lines: list[str]) -> None:
        self._lines = [line.encode() + b"\r\n" for line in lines] + [b""]

    async def readline(self) -> bytes:
        if not self._lines:
            return b""
        return self._lines.pop(0)


# --- 配置 ---


def test_the_channel_is_off_by_default() -> None:
    config = TwitchChatConfig.from_env(environ={})
    assert config.listening is False
    assert config.configured is False


def test_a_channel_name_is_normalised() -> None:
    config = TwitchChatConfig.from_env(environ={"SORA_TWITCH_CHANNEL": "#Sora_Ch"})
    assert config.channel == "sora_ch"
    assert config.listening is True


def test_an_invalid_channel_is_a_visible_error() -> None:
    config = TwitchChatConfig.from_env(environ={"SORA_TWITCH_CHANNEL": "not a channel!"})
    assert config.error == "invalid_channel"
    assert config.listening is False, "填错时不去猜一个近似的名字"


# --- 解析 ---


def test_a_privmsg_line_is_parsed() -> None:
    parsed = parse_privmsg(":alice!alice@alice.tmi.twitch.tv PRIVMSG #sora :hello there")
    assert parsed == ("sora", "alice", "hello there")


def test_a_non_message_line_is_ignored() -> None:
    assert parse_privmsg("PING :tmi.twitch.tv") is None
    assert parse_privmsg(":tmi.twitch.tv 001 justinfan1 :Welcome") is None


def test_a_privmsg_with_blank_text_is_ignored() -> None:
    assert parse_privmsg(":bob!bob@bob PRIVMSG #sora :   ") is None


def test_the_anonymous_nick_looks_like_justinfan() -> None:
    nick = anonymous_nick()
    assert nick.startswith("justinfan")
    assert nick[10:].isdigit()


def test_backoff_doubles_then_stops() -> None:
    assert backoff_seconds(0) == 2.0
    assert backoff_seconds(1) == 4.0
    assert backoff_seconds(4) == 32.0
    assert backoff_seconds(10) == 60.0


# --- 连接与入池 ---


def _adapter(gateway: _Gateway, lines: list[str]) -> tuple[TwitchChatAdapter, _FakeWriter]:
    writer = _FakeWriter()

    async def connect():
        return _FakeReader(lines), writer

    adapter = TwitchChatAdapter(
        gateway,
        TwitchChatConfig(channel="sora"),
        connect=connect,
    )
    return adapter, writer


async def test_a_message_lands_in_the_audience_pool() -> None:
    gateway = _Gateway()
    adapter, writer = _adapter(
        gateway,
        [":alice!alice@alice PRIVMSG #sora :你觉得这个游戏怎么样"],
    )
    # 驱动一次连接内的服务循环，不跑 run() 的重连外层：那条循环在 EOF 之后会
    # 退避重睡，测它等于测指数退避，与这里要验的事无关。
    lines = [":alice!alice@alice PRIVMSG #sora :你觉得这个游戏怎么样"]
    await asyncio.wait_for(adapter._serve(_FakeReader(lines), writer), timeout=5)
    # 匿名昵称与 JOIN 发出去了。
    assert any(line.startswith("NICK justinfan") for line in writer.sent)
    assert any(line.startswith("JOIN #sora") for line in writer.sent)
    recent = gateway.audience.recent(now=0.0)
    assert len(recent) == 1
    assert recent[0].platform == "twitch"
    assert recent[0].sender == "alice"
    assert "这个游戏" in recent[0].text
    assert adapter.counters["messages"] == 1


async def test_a_ping_is_answered_with_pong() -> None:
    gateway = _Gateway()
    adapter, writer = _adapter(gateway, [])
    await asyncio.wait_for(
        adapter._serve(_FakeReader(["PING :tmi.twitch.tv"]), writer), timeout=5
    )
    assert any(line.startswith("PONG :tmi.twitch.tv") for line in writer.sent)


async def test_noise_never_reaches_the_pool() -> None:
    gateway = _Gateway()
    adapter, writer = _adapter(gateway, [])
    await asyncio.wait_for(
        adapter._serve(
            _FakeReader(
                [
                    ":spammer!s@s PRIVMSG #sora :加微信看主页",
                    ":bob!b@b PRIVMSG #sora :?",
                ]
            ),
            writer,
        ),
        timeout=5,
    )
    assert gateway.audience.recent(now=0.0) == []
    assert adapter.counters["messages"] == 0


async def test_mark_unavailable_stops_the_channel() -> None:
    gateway = _Gateway()
    adapter, _writer = _adapter(gateway, [])
    adapter.mark_unavailable("storage_unavailable")
    assert adapter.config.listening is False
    await adapter.start()
    assert adapter._task is None


async def test_close_is_idempotent() -> None:
    gateway = _Gateway()
    adapter, _writer = _adapter(gateway, [])
    await adapter.close()
    await adapter.close()


# --- 结构化事件 ---


def test_a_subscription_notice_is_parsed_as_an_event() -> None:
    line = "@msg-id=sub;login=alice :tmi.twitch.tv USERNOTICE #sora :alice 订阅了"
    assert parse_usernotice(line) == ("subscription", "sora", "alice", "alice 订阅了")


def test_a_resub_and_a_gift_are_both_subscriptions() -> None:
    assert parse_usernotice("@msg-id=resub;login=a USERNOTICE #c :续订")[0] == "subscription"
    assert parse_usernotice("@msg-id=subgift;login=a USERNOTICE #c :送出")[0] == "subscription"


def test_a_raid_without_text_still_carries_readable_words() -> None:
    notice = parse_usernotice("@msg-id=raid;login=bob :tmi.twitch.tv USERNOTICE #sora")
    assert notice == ("raid", "sora", "bob", "发起了 raid")


def test_an_unknown_notice_is_not_an_event() -> None:
    assert parse_usernotice("@msg-id=unraid :tmi.twitch.tv USERNOTICE #sora") is None


async def test_a_user_notice_lands_in_the_pool_as_an_event() -> None:
    gateway = _Gateway()
    adapter, writer = _adapter(gateway, [])
    lines = ["@msg-id=sub;login=alice :tmi.twitch.tv USERNOTICE #sora :alice 订阅了"]
    await asyncio.wait_for(adapter._serve(_FakeReader(lines), writer), timeout=5)
    recent = gateway.audience.recent(now=0.0)
    assert len(recent) == 1
    assert recent[0].event == "subscription"
    # 有事件时请求 tags 与 commands，否则服务端不会送 USERNOTICE。
    assert any("CAP REQ" in line and "tags" in line for line in writer.sent)

# --- 池规模随节奏档 ---


def test_the_stage_pool_is_larger_and_shorter_windowed() -> None:
    companion = pool_for_cadence("companion", clock=lambda: 0.0)
    stage = pool_for_cadence("stage", clock=lambda: 0.0)
    assert stage._messages.maxlen > companion._messages.maxlen
    assert stage._window_s < companion._window_s


def test_an_unknown_cadence_falls_back_to_companion() -> None:
    unknown = pool_for_cadence("stagee", clock=lambda: 0.0)
    companion = pool_for_cadence("companion", clock=lambda: 0.0)
    assert unknown._messages.maxlen == companion._messages.maxlen


def test_both_shapes_are_declared() -> None:
    assert set(POOL_SHAPES) == {"companion", "stage"}
    for size, window_s in POOL_SHAPES.values():
        assert size > 0 and window_s > 0

async def test_an_instant_disconnect_does_not_reset_the_backoff(monkeypatch) -> None:
    """连上就被断开的循环要退避着来：固定两秒重试等于对平台的一场稳定风暴。"""

    from sora.gateway.adapters import twitch_chat as module

    gateway = _Gateway()
    delays: list[int] = []
    writers: list[_FakeWriter] = []

    async def connect():
        writer = _FakeWriter()
        writers.append(writer)
        return _FakeReader([]), writer

    adapter = TwitchChatAdapter(gateway, TwitchChatConfig(channel="sora"), connect=connect)

    def record(attempt: int) -> float:
        delays.append(attempt)
        if len(delays) >= 3:
            adapter._stopped = True
        return 0.0

    monkeypatch.setattr(module, "backoff_seconds", record)
    await adapter.run()
    assert delays == [0, 1, 2]
    assert all(writer.closed for writer in writers), "每次会话结束都要关掉这条连接"
