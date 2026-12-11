# SnowLuma / OneBot v11 接入的协议门与真实 WS 旅程。
#
# QQ 协议实现交给 SnowLuma；这里验的是 Core 这一层的边界：事件形状、
# 动作形状、鉴权、以及「一条 OneBot 私聊能走到真 Core 并拿回回复」。

from __future__ import annotations

import asyncio
import base64
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import text as sql_text
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from sora.app import _UtteranceAssetSink
from sora.application.conversation import ConversationStore
from sora.cognition.store import CognitionStore
from sora.config import resolve_paths
from sora.continuity.vault import Vault
from sora.gateway.adapters.media_fetch import AttachmentFetcher
from sora.gateway.adapters.onebot_bot import OneBotAdapter
from sora.gateway.adapters.onebot_protocol import (
    decode,
    decode_inline_image,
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
    MAX_ASSET_BYTES,
    MAX_ATTACHMENTS,
    MAX_TEXT_CHARS,
    GatewayConfig,
    IncomingMessage,
    OneBotConfig,
)
from sora.gateway.service import LocalChannelGateway
from sora.ipc.server import CoreContext
from sora.ports.model import ModelChunk
from sora.ports.voice import DisabledRecognizer, OpenAICompatibleRecognizer
from sora.presence.group_chatter import GroupChatter
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.objects import LocalObjectStore, object_path_for

TOKEN = "onebot-test-token"
SHELL_TOKEN = "shell-test-token"


def _event(**changes):
    return {
        "post_type": "message",
        "message_type": "private",
        "user_id": 12345,
        "message_id": 77,
        "message": [{"type": "text", "data": {"text": "你好"}}],
        **changes,
    }


def test_an_array_private_event_is_parsed() -> None:
    inbound = parse_message_event(_event())
    assert inbound is not None
    assert inbound.sender_id == "12345"
    assert inbound.conversation_key == "12345"
    assert inbound.message_id == "77"
    assert inbound.text == "你好"
    assert inbound.image_urls == ()
    assert inbound.kind == "private"


def test_a_group_event_uses_the_group_id_as_the_conversation() -> None:
    inbound = parse_message_event(
        _event(message_type="group", group_id=999, user_id=12345)
    )
    assert inbound is not None
    assert inbound.conversation_key == "999"
    assert inbound.sender_id == "12345"


def test_image_segments_become_bounded_urls() -> None:
    inbound = parse_message_event(
        _event(
            message=[
                {"type": "text", "data": {"text": "看图"}},
                {"type": "image", "data": {"url": "https://example.com/a.png"}},
                {"type": "image", "data": {"url": "https://example.com/b.png"}},
                {"type": "image", "data": {"url": "/local/path.png"}},
                {"type": "face", "data": {"id": "1"}},
            ],
        )
    )
    assert inbound is not None
    assert inbound.text == "看图[表情]"
    assert inbound.image_urls == (
        "https://example.com/a.png",
        "https://example.com/b.png",
    )


def test_a_bilibili_share_card_becomes_a_link() -> None:
    card = {
        "app": "com.tencent.structmsg",
        "meta": {"news": {"jumpUrl": "https://b23.tv/abcd1234"}},
    }
    inbound = parse_message_event(
        _event(message=[{"type": "json", "data": {"data": json.dumps(card)}}])
    )
    assert inbound is not None
    assert "https://b23.tv/abcd1234" in inbound.text

    escaped = json.dumps(card).replace("/", "\\/")
    nested = parse_message_event(
        _event(message=[{"type": "json", "data": {"data": escaped}}])
    )
    assert nested is not None
    assert "https://b23.tv/abcd1234" in nested.text


def test_a_string_message_is_compatible_with_string_format() -> None:
    inbound = parse_message_event(_event(message="纯文本"))
    assert inbound is not None and inbound.text == "纯文本"


def test_the_sender_name_prefers_the_group_card() -> None:
    inbound = parse_message_event(
        _event(
            message_type="group",
            group_id=999,
            sender={"user_id": 12345, "card": "群里的小明", "nickname": "小明"},
        )
    )
    assert inbound is not None
    assert inbound.sender_name == "群里的小明"


def test_a_private_sender_name_comes_from_the_nickname() -> None:
    inbound = parse_message_event(_event(sender={"user_id": 12345, "nickname": " 小明 "}))
    assert inbound is not None
    assert inbound.sender_name == "小明"


def test_a_dirty_or_absent_sender_name_stays_empty() -> None:
    for sender in (None, "纯字符串", {"user_id": 12345}, {"nickname": 42}, {"nickname": "   "}):
        inbound = parse_message_event(_event(sender=sender))
        assert inbound is not None
        assert inbound.sender_name == ""


def test_dirty_and_empty_events_are_refused_without_raising() -> None:
    assert parse_message_event({}) is None
    assert parse_message_event(_event(post_type="notice")) is None
    assert parse_message_event(_event(user_id=None)) is None
    assert parse_message_event(_event(message_id="x\x00y")) is None
    assert parse_message_event(_event(message=[])) is None
    assert parse_message_event(_event(message_type="group")) is None
    assert parse_message_event(_event(message=[{"type": "unknown"}])) is None


def test_text_is_truncated_to_the_message_limit() -> None:
    inbound = parse_message_event(_event(message="啊" * (MAX_TEXT_CHARS + 100)))
    assert inbound is not None and len(inbound.text) == MAX_TEXT_CHARS


def test_reply_action_carries_onebot_ids_and_echo() -> None:
    private = parse_message_event(_event())
    assert private is not None
    action = reply_action(private, "嗯。", echo="e-1")
    assert action == {
        "action": "send_private_msg",
        "params": {"user_id": 12345, "message": "嗯。"},
        "echo": "e-1",
    }
    group = parse_message_event(_event(message_type="group", group_id=999))
    assert group is not None
    assert reply_action(group, "嗯。", echo="e-2")["action"] == "send_group_msg"


def test_a_reply_with_media_segments_is_an_array_message() -> None:
    """助手回复带媒体资产时，回复动作的 message 是文本加媒体段的数组。"""

    inbound = parse_message_event(_event())
    assert inbound is not None
    seg = media_segment("image/png", b"abc")
    seg_audio = media_segment("audio/wav", b"def")
    action = reply_action(inbound, "回复文本", echo="e-3", segments=[seg, seg_audio])
    msg = action["params"]["message"]
    assert isinstance(msg, list)
    assert msg[0] == {"type": "text", "data": {"text": "回复文本"}}
    assert msg[1] == {"type": "image", "data": {"file": "base64://YWJj"}}
    assert msg[2] == {"type": "record", "data": {"file": "base64://ZGVm"}}


def test_media_segment_type_follows_the_media_type() -> None:
    assert media_segment("image/png", b"a")["type"] == "image"
    assert media_segment("audio/wav", b"b")["type"] == "record"
    assert media_segment("application/octet-stream", b"c")["type"] == "file"
    assert media_segment("text/plain", b"d")["type"] == "file"
    assert media_segment("image/png", b"a")["data"]["file"].startswith("base64://")


def test_a_reply_without_media_segments_is_plain_text() -> None:
    inbound = parse_message_event(_event())
    assert inbound is not None
    action = reply_action(inbound, "纯文本回复", echo="e-4", segments=None)
    assert action["params"]["message"] == "纯文本回复"
    assert isinstance(action["params"]["message"], str)


def test_api_responses_and_bad_json_are_not_events() -> None:
    assert is_api_response({"retcode": 0, "echo": "e"}) is True
    assert is_api_response(_event()) is False
    assert decode("{not json") is None
    assert decode("[1,2]") is None


def test_onebot_config_is_off_by_default_and_visible_when_half_set(monkeypatch) -> None:
    monkeypatch.setattr("sora.gateway.config.provider_env_file_settings", lambda: {})
    assert OneBotConfig.from_env(environ={}).configured is False
    broken = OneBotConfig.from_env(environ={"SORA_ONEBOT_ENABLED": "1"})
    assert broken.configured is True and broken.error == "invalid_token"
    assert broken.listening is False
    good = OneBotConfig.from_env(
        environ={
            "SORA_ONEBOT_ENABLED": "1",
            "SORA_ONEBOT_TOKEN": "secret-onebot-token-value",
        }
    )
    assert good.listening is True and good.account_id == "onebot"
    assert "secret-onebot-token-value" not in repr(good), "token 不许进 repr"


class EchoModel:
    profile_id = "onebot-test"
    supports_tools = False

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.release = asyncio.Event()
        self.release.set()

    async def stream(self, **kwargs):
        self.calls.append(kwargs)
        yield ModelChunk(text="partial:")
        await self.release.wait()
        yield ModelChunk(text=kwargs["user_text"], done=True)


class _RecordingRuns(RunController):
    """真回合照跑，只把最近一次 send 的参数留下来给断言看。

    它不替换任何行为：网关走的是真正的 submit → _execute → send 链路，
    这里多出来的一件事是把「这条渠道要了什么版面」记在一处。
    """

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.last_send: dict = {}

    async def send(self, **kwargs):
        self.last_send = dict(kwargs)
        return await super().send(**kwargs)


@pytest_asyncio.fixture
async def onebot_gateway(tmp_path: Path, request):
    # 间接参数化：布尔值只开主动开关；字典还可以指定群号。
    param = getattr(request, "param", False)
    if isinstance(param, dict):
        proactive = bool(param.get("proactive", False))
        group_id = str(param.get("group_id", ""))
        group_chatter = bool(param.get("group_chatter", False))
        group_enabled = bool(param.get("group_enabled", True))
        group_allowlist = tuple(str(item) for item in param.get("group_allowlist", ()))
        group_chatter_level = str(param.get("group_chatter_level", "normal"))
        owner_ids = tuple(str(item) for item in param.get("owner_ids", ()))
    else:
        proactive, group_id = bool(param), ""
        group_chatter = False
        group_enabled = True
        group_allowlist = ()
        group_chatter_level = "normal"
        owner_ids = ()
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    conversations = ConversationStore(engine)
    cognition = CognitionStore(engine)
    # 真实对象仓：入站图片字节要真的写入磁盘并留下消息行引用。
    paths = resolve_paths(tmp_path / "data").ensure()
    vault = Vault(paths.vault_path)
    vault.create_privacy("test-pass")
    sink = _UtteranceAssetSink(paths, engine, vault)

    async def health() -> bool:
        return True

    ctx = CoreContext(
        token=SHELL_TOKEN,
        data_dir=str(tmp_path),
        health_fn=health,
        conversations=conversations,
        cognition=cognition,
        utterance_assets=sink,
    )
    model = EchoModel()
    runs = _RecordingRuns(conversations, model, ctx.emit, cognition=cognition)
    ctx.runs = runs
    gateway = LocalChannelGateway(
        ctx,
        engine,
        GatewayConfig(enabled=True, token=TOKEN, port=0, response_wait_s=1),
        group_chatter=GroupChatter(
            level=group_chatter_level, enabled=group_chatter
        ),
        onebot_config=OneBotConfig(
            enabled=True,
            token=TOKEN,
            proactive=proactive,
            proactive_group_id=group_id,
            group_enabled=group_enabled,
            group_allowlist=group_allowlist,
            group_chatter=group_chatter,
            group_chatter_level=group_chatter_level,
            owner_ids=owner_ids,
        ),
    )
    ctx.gateway = gateway
    await gateway.start()
    assert gateway.state == "listening"
    try:
        yield SimpleNamespace(
            engine=engine,
            gateway=gateway,
            model=model,
            paths=paths,
            store=LocalObjectStore(paths, engine, vault),
            adapter=gateway.adapters["onebot"],
            ctx=ctx,
            runs=runs,
        )
    finally:
        await gateway.close()
        for rid in list(runs._active):
            await runs.cancel(rid)
        await dispose_engine(engine)


@pytest.mark.asyncio
async def test_a_real_snowluma_style_connection_gets_a_real_core_reply(onebot_gateway) -> None:
    """真 uvicorn（websockets）+ 真 Core：一条 OneBot 私聊 → 一条 OneBot 动作。"""

    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(_event(), ensure_ascii=False))
        raw = await asyncio.wait_for(ws.recv(), timeout=15)
        action = json.loads(raw)
        assert s.gateway.adapters["onebot"].status()["connected"] is True

    assert action["action"] == "send_private_msg"
    assert action["params"]["user_id"] == 12345
    assert "你好" in action["params"]["message"]
    assert action["echo"]
    adapter = s.gateway.adapters["onebot"]
    assert adapter.status()["accepted_messages"] == 1
    assert adapter.status()["sent_messages"] == 1
    assert s.model.calls, "回复必须来自真 Core 的回合"


@pytest.mark.asyncio
async def test_a_bridge_turn_asks_for_no_speech(onebot_gateway) -> None:
    """QQ 这条渠道只有文字出口：回合必须以 speak=False 开，不合成语音。

    负对照在 test_speech_stream.py：同一个 RunController 在默认版面（桌面壳）
    上确实发出 voice.audio。这里断言的是网关在开回合时把版面交了下去。
    """

    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(_event(), ensure_ascii=False))
        raw = await asyncio.wait_for(ws.recv(), timeout=15)
        action = json.loads(raw)

    assert action["action"] == "send_private_msg"
    assert s.runs.last_send.get("speak") is False


@pytest.mark.asyncio
async def test_a_real_ws_round_sends_an_assistant_media_segment_back(
    onebot_gateway,
) -> None:
    """真 WS + 真对象仓：助手回复带语音资产时回包是文本加 record 段的数组。"""

    s = onebot_gateway
    audio = b"RIFF-WAV-ROUND"
    ref = await s.ctx.utterance_assets.store(audio, media_type="audio/wav")
    assert ref is not None

    async def _submit(message, account_id, **_kwargs):
        return (
            {
                "reply_text": "语音回复",
                "reply_media_assets": [
                    {
                        "asset_id": ref["asset_id"],
                        "object_key": ref["object_key"],
                        "media_type": "audio/wav",
                    }
                ],
            },
            200,
        )

    s.gateway.submit = _submit
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(_event(message_id=201), ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert action["action"] == "send_private_msg"
    message = action["params"]["message"]
    assert isinstance(message, list)
    assert message[0] == {"type": "text", "data": {"text": "语音回复"}}
    assert message[1]["type"] == "record"
    expected = "base64://" + base64.b64encode(audio).decode("ascii")
    assert message[1]["data"]["file"] == expected
    assert s.gateway.adapters["onebot"].status()["sent_messages"] == 1


@pytest.mark.asyncio
async def test_a_burst_reply_is_sent_action_by_action(onebot_gateway) -> None:
    """分条回合逐条到达：回执的每个气泡是一条动作，条与条之间隔一小会儿。

    分条出站（QQ 渠道拟人，2026-11-17）：网关出站带整轮气泡列表，适配器
    逐条发出——收信人读到的是几条先后到达的消息，不是挤成一段的长文。
    """

    s = onebot_gateway

    async def _submit(message, account_id, **_kwargs):
        return (
            {
                "reply_text": "\u4e00\n\u00a7\n\u4e8c\n\u00a7\n\u4e09",
                "reply_bubbles": ["\u4e00", "\u4e8c", "\u4e09"],
            },
            200,
        )

    s.gateway.submit = _submit
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(_event(message_id=301), ensure_ascii=False))
        first = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        second = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        third = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    messages = [a["params"]["message"] for a in (first, second, third)]
    assert messages == ["\u4e00", "\u4e8c", "\u4e09"]
    assert all(a["action"] == "send_private_msg" for a in (first, second, third))
    assert s.gateway.adapters["onebot"].status()["sent_messages"] == 3

@pytest.mark.asyncio
async def test_a_connection_without_the_token_is_refused(onebot_gateway) -> None:
    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    with pytest.raises(ConnectionClosed):
        async with connect(url) as ws:
            await asyncio.wait_for(ws.recv(), timeout=3)
    assert s.gateway.adapters["onebot"].status()["rejected_messages"] >= 1


def test_http_image_urls_are_accepted_only_from_loopback() -> None:
    """公网 http 会在下载门被拒；本机明文 http 是真实媒体来源。"""

    public = parse_message_event(
        _event(
            message=[
                {"type": "text", "data": {"text": "看图"}},
                {"type": "image", "data": {"url": "http://lan.example/a.png"}},
            ],
        )
    )
    assert public is not None
    assert public.image_urls == () and public.text == "看图"
    local = parse_message_event(
        _event(
            message=[
                {"type": "text", "data": {"text": "看图"}},
                {"type": "image", "data": {"url": "http://127.0.0.1:8199/a.png"}},
                {"type": "image", "data": {"url": "http://127.0.0.1.evil.com/a.png"}},
            ],
        )
    )
    assert local is not None
    assert local.image_urls == ("http://127.0.0.1:8199/a.png",)


#: 图片对端的真实字节，由下面的本机 HTTP 服务真实返回。
ONE_PIECE_PNG = b"\x89PNG-onebot-real-bytes"
ONE_PIECE_PNG_ALT = b"\x89PNG-onebot-second-bytes"


@pytest.fixture
def image_server():
    """真 socket 的本机媒体服务：SnowLuma 转存图片的本地来源形状。"""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/a.png":
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.end_headers()
                self.wfile.write(ONE_PIECE_PNG)
            elif self.path == "/b.png":
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.end_headers()
                self.wfile.write(ONE_PIECE_PNG_ALT)
            else:
                self.send_response(403)
                self.end_headers()

        def log_message(self, *_args) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.fixture
def asr_server(request):
    """真 socket 的本机 ASR 服务：返回转写文本或可控的失败形状。"""

    mode = getattr(request, "param", "ok")

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", 0))
            _ = self.rfile.read(length)
            if self.path != "/audio/transcriptions":
                self.send_response(404)
                self.end_headers()
                return
            if mode == "error":
                self.send_response(500)
                self.end_headers()
                return
            body = json.dumps(
                {"text": "今天天气不错"} if mode == "ok" else {"unexpected": 1}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _recognizer(base_url):
    return OpenAICompatibleRecognizer(
        {"base_url": base_url, "api_key": "local-key", "model": "local-asr"}
    )


@pytest.mark.asyncio
async def test_an_image_segment_lands_in_the_object_store_and_the_message_row(
    onebot_gateway, image_server
) -> None:
    """真 WS + 真 HTTP 服务 + 真对象仓：图片段 → 写入磁盘 + 消息行引用 + 真回复。"""

    s = onebot_gateway
    s.adapter._media_fetcher = AttachmentFetcher(allow_private_hosts=True)
    event = _event(
        message=[
            {"type": "text", "data": {"text": "看图"}},
            {"type": "image", "data": {"url": f"{image_server}/a.png"}},
        ],
        message_id=78,
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert action["action"] == "send_private_msg"
    assert "看图" in action["params"]["message"]
    assert s.adapter.status()["dropped_attachments"] == 0
    async with s.engine.connect() as conn:
        raw = await conn.scalar(
            sql_text(
                "SELECT media_assets FROM messages WHERE role = 'user' "
                "ORDER BY rowid DESC LIMIT 1"
            )
        )
    assets = json.loads(raw)
    assert len(assets) == 1
    key = assets[0]["object_key"]
    assert key.startswith("sha256"), "引用必须是对象仓的内容寻址键"
    assert assets[0]["media_type"] == "image/png"
    stored = object_path_for(s.paths.objects, key)
    # 对象仓按 Vault 加密写入磁盘：磁盘上是 SORAOBJ1 外皮 + 密文，解密读回
    # 必须逐字节等于对端给的 PNG。
    assert stored.exists()
    assert s.store.open_bytes(key) == ONE_PIECE_PNG


@pytest.mark.asyncio
async def test_a_failed_image_download_keeps_the_text_turn(
    onebot_gateway, image_server
) -> None:
    """真服务返回 403：一张图下载失败只计数、不中断文本回合。"""

    s = onebot_gateway
    s.adapter._media_fetcher = AttachmentFetcher(allow_private_hosts=True)
    event = _event(
        message=[
            {"type": "text", "data": {"text": "图没了"}},
            {"type": "image", "data": {"url": f"{image_server}/missing.png"}},
        ],
        message_id=79,
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "图没了" in action["params"]["message"]
    assert s.adapter.status()["dropped_attachments"] == 1
    async with s.engine.connect() as conn:
        raw = await conn.scalar(
            sql_text(
                "SELECT media_assets FROM messages WHERE role = 'user' "
                "ORDER BY rowid DESC LIMIT 1"
            )
        )
    assert raw is None or json.loads(raw) == [], "失败的附件不写进消息行"


def _group_event(**changes):
    defaults = {"message_type": "group", "group_id": 999, "self_id": 88888}
    defaults.update(changes)
    return _event(**defaults)


def test_group_events_report_whether_she_is_mentioned() -> None:
    """群里 @ 到 self_id 才算有人跟她说话（@全体成员 不算）；私聊恒为真。"""

    def inbound(message):
        return parse_message_event(_group_event(message=message))

    plain = inbound([{"type": "text", "data": {"text": "大家早"}}])
    assert plain is not None and plain.at_self is False
    someone_else = inbound(
        [
            {"type": "text", "data": {"text": "早"}},
            {"type": "at", "data": {"qq": 77777}},
        ]
    )
    assert someone_else is not None and someone_else.at_self is False
    at_self = inbound(
        [
            {"type": "at", "data": {"qq": "88888"}},
            {"type": "text", "data": {"text": "在吗"}},
        ]
    )
    assert at_self is not None and at_self.at_self is True
    at_all = inbound(
        [
            {"type": "at", "data": {"qq": "all"}},
            {"type": "text", "data": {"text": "集合"}},
        ]
    )
    assert at_all is not None and at_all.at_self is False
    assert at_all.text.startswith("@全体成员")
    no_self_id = parse_message_event(
        _group_event(
            self_id=None,
            message=[
                {"type": "at", "data": {"qq": "88888"}},
                {"type": "text", "data": {"text": "在吗"}},
            ],
        )
    )
    assert no_self_id is not None and no_self_id.at_self is False
    private = parse_message_event(_event())
    assert private is not None and private.at_self is True


def test_group_mention_filter_defaults_on_and_can_be_turned_off(monkeypatch) -> None:
    monkeypatch.setattr("sora.gateway.config.provider_env_file_settings", lambda: {})
    base = {"SORA_ONEBOT_ENABLED": "1", "SORA_ONEBOT_TOKEN": "t"}
    assert OneBotConfig.from_env(environ=base).group_require_at is True
    assert OneBotConfig.from_env(
        environ={**base, "SORA_ONEBOT_GROUP_REQUIRE_AT": "0"}
    ).group_require_at is False
    assert OneBotConfig.from_env(
        environ={**base, "SORA_ONEBOT_GROUP_REQUIRE_AT": "1"}
    ).group_require_at is True
    # 拼错的取值保持默认开：默认开的开关只有落到显式假值才关，否则一个错字
    # 就让群里每一条消息进入对话。
    assert OneBotConfig.from_env(
        environ={**base, "SORA_ONEBOT_GROUP_REQUIRE_AT": "ture"}
    ).group_require_at is True


@pytest.mark.asyncio
async def test_an_unmentioned_group_event_never_reaches_core(onebot_gateway) -> None:
    """群里没 @ 她的事件只计数：随后一条私聊照常拿到回复。"""

    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(_group_event(message_id=90), ensure_ascii=False))
        await ws.send(json.dumps(_event(message_id=91), ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert action["action"] == "send_private_msg"
    status = s.adapter.status()
    assert status["accepted_messages"] == 1, "群事件没有进入 Core"
    assert status["group_unmentioned"] == 1
    assert not any("大家早" in str(call) for call in s.model.calls)


@pytest.mark.asyncio
async def test_a_mentioned_group_event_gets_a_group_reply(onebot_gateway) -> None:
    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    event = _group_event(
        message_id=92,
        message=[
            {"type": "at", "data": {"qq": "88888"}},
            {"type": "text", "data": {"text": "在吗"}},
        ],
    )
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert action["action"] == "send_group_msg"
    assert action["params"]["group_id"] == 999
    assert s.adapter.status()["group_unmentioned"] == 0


@pytest.mark.parametrize(
    "onebot_gateway",
    [{"group_allowlist": ("999",)}],
    indirect=True,
)
@pytest.mark.asyncio
async def test_a_mentioned_group_inside_the_allowlist_gets_a_reply(
    onebot_gateway,
) -> None:
    s = onebot_gateway
    event = _group_event(
        message_id=93,
        sender={"user_id": 12345, "card": "群友甲", "nickname": "甲"},
        message=[
            {"type": "at", "data": {"qq": "88888"}},
            {"type": "text", "data": {"text": "在吗"}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert action["action"] == "send_group_msg"
    assert s.adapter.status()["group_not_allowlisted_messages"] == 0
    assert s.runs.last_send["memory_scope"] == "group:999"
    assert s.runs.last_send["text"].startswith("群友甲：")


@pytest.mark.parametrize(
    "onebot_gateway",
    [{"group_allowlist": ("123456",)}],
    indirect=True,
)
@pytest.mark.asyncio
async def test_a_group_outside_the_allowlist_sends_nothing(onebot_gateway) -> None:
    s = onebot_gateway
    event = _group_event(
        message_id=94,
        message=[
            {"type": "at", "data": {"qq": "88888"}},
            {"type": "text", "data": {"text": "在吗"}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        await asyncio.sleep(0.6)
        status = s.adapter.status()

    assert status["group_not_allowlisted_messages"] == 1
    assert status["group_unmentioned"] == 0
    assert not s.model.calls


@pytest.mark.parametrize(
    "onebot_gateway",
    [{"group_enabled": False}],
    indirect=True,
)
@pytest.mark.asyncio
async def test_a_group_disabled_sends_nothing_even_when_mentioned(onebot_gateway) -> None:
    """群聊总开关关着：群里 @ 她也不回，只计数。"""

    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    event = _group_event(
        message_id=100,
        message=[
            {"type": "at", "data": {"qq": "88888"}},
            {"type": "text", "data": {"text": "在吗"}},
        ],
    )
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        await asyncio.sleep(0.6)
        status = s.adapter.status()

    assert status["group_disabled_messages"] == 1
    assert status["group_unmentioned"] == 0

@pytest.mark.parametrize(
    "onebot_gateway",
    [{"group_chatter": True, "group_chatter_level": "normal"}],
    indirect=True,
)
@pytest.mark.asyncio
async def test_group_chatter_lets_her_answer_an_unmentioned_group_line(onebot_gateway) -> None:
    """水群开着且间隔允许时，没 @ 她的群消息会开一个回合并回群。"""

    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    event = _group_event(
        message_id=95,
        message=[{"type": "text", "data": {"text": "今天被老板骂了心里好难受"}}],
    )
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert action["action"] == "send_group_msg"
    assert action["params"]["group_id"] == 999
    status = s.adapter.status()
    assert status["group_chatter_spoke"] == 1
    assert status["group_unmentioned"] == 0


@pytest.mark.parametrize(
    "onebot_gateway",
    [{"group_chatter": True, "group_chatter_level": "normal"}],
    indirect=True,
)
@pytest.mark.asyncio
async def test_a_group_chatter_turn_leaves_no_memory_evidence(onebot_gateway) -> None:
    """水群回合只留会话消息行：turn_origin 标记在、原始证据不写。"""

    s = onebot_gateway
    async with s.engine.connect() as conn:
        before = (
            await conn.execute(sql_text("SELECT COUNT(*) FROM interaction_evidence"))
        ).scalar_one()
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    event = _group_event(
        message_id=101,
        message=[{"type": "text", "data": {"text": "今天好难受啊"}}],
    )
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert action["action"] == "send_group_msg"
    async with s.engine.connect() as conn:
        after = (
            await conn.execute(sql_text("SELECT COUNT(*) FROM interaction_evidence"))
        ).scalar_one()
        marked = (
            await conn.execute(
                sql_text(
                    "SELECT COUNT(*) FROM messages WHERE turn_origin = 'group-chatter'"
                )
            )
        ).scalar_one()
    assert after == before
    assert marked >= 1


@pytest.mark.parametrize(
    "onebot_gateway",
    [{"group_chatter": False}],
    indirect=True,
)
@pytest.mark.asyncio
async def test_group_chatter_off_keeps_unmentioned_lines_out(onebot_gateway) -> None:
    """默认关：没 @ 她的群消息只计数，随后一条私聊照常回复。"""

    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    event = _group_event(
        message_id=96,
        message=[{"type": "text", "data": {"text": "今天被老板骂了心里好难受"}}],
    )
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        await ws.send(json.dumps(_event(message_id=97), ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert action["action"] == "send_private_msg"
    status = s.adapter.status()
    assert status["group_unmentioned"] == 1
    assert status["group_chatter_spoke"] == 0


@pytest.mark.parametrize(
    "onebot_gateway",
    [{"group_chatter": True, "group_chatter_level": "normal"}],
    indirect=True,
)
@pytest.mark.asyncio
async def test_group_chatter_respects_the_per_group_gap(onebot_gateway) -> None:
    """挨得太近的第二条被间隔挡下，不产生第二个群回复。"""

    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        first_event = _group_event(
            message_id=98,
            message=[{"type": "text", "data": {"text": "今天晚上吃点什么好呢"}}],
        )
        await ws.send(json.dumps(first_event, ensure_ascii=False))
        first = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        assert first["action"] == "send_group_msg"
        await asyncio.sleep(0.4)
        second_event = _group_event(
            message_id=99,
            message=[{"type": "text", "data": {"text": "要不就叫个外卖算了"}}],
        )
        await ws.send(json.dumps(second_event, ensure_ascii=False))
        await asyncio.sleep(0.5)
        status = s.adapter.status()

    assert status["group_chatter_spoke"] == 1
    assert (
        status["group_chatter_skipped_gap"] + status["group_chatter_skipped_busy"] >= 1
    )


def test_group_wake_word_triggers_even_when_rate_limit_would_hold() -> None:
    """喊到她的名字就算叫她：唤醒判定与水群节流无关。"""

    adapter = OneBotAdapter(
        None,
        OneBotConfig(enabled=True, token="t" * 32, group_chatter=True),
    )
    called = parse_message_event(
        _group_event(message=[{"type": "text", "data": {"text": "早空，你在干嘛呢"}}])
    )
    plain = parse_message_event(
        _group_event(message=[{"type": "text", "data": {"text": "今天天气不错"}}])
    )
    assert called is not None and plain is not None
    assert adapter._group_wake_allows(called) is True
    assert adapter._group_wake_allows(plain) is False


@pytest.mark.asyncio
async def test_a_failed_onebot_action_response_is_visible_in_diagnostics(
    onebot_gateway,
) -> None:
    """动作回包失败要看得见，且回包本身不进 Core。"""

    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps({"retcode": 1400, "echo": "send-1"}))
        await ws.send(json.dumps(_event(message_id=93), ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert action["action"] == "send_private_msg"
    status = s.adapter.status()
    assert status["api_errors"] == 1
    assert status["error"] == "onebot_api_failed"
    assert status["accepted_messages"] == 1, "API 回包没有进入 Core"


def _proactive_event(
    mid: str = "proactive-1", text: str = "想你了", reason: str | None = "return"
) -> dict:
    """与 initiative_speaker 广播的 conversation.message 同形的事件。

    reason 允许为 None：生产路径的 reason_for_initiative 可能返回 None，
    主动消息的身份由「带 initiative_reason 键」判定。
    """

    return {
        "id": mid,
        "conversation_id": "conv-1",
        "role": "assistant",
        "content": text,
        "status": "complete",
        "initiative_reason": reason,
    }


def test_proactive_config_defaults_off_and_can_be_enabled(monkeypatch) -> None:
    monkeypatch.setattr("sora.gateway.config.provider_env_file_settings", lambda: {})
    base = {"SORA_ONEBOT_ENABLED": "1", "SORA_ONEBOT_TOKEN": "t"}
    assert OneBotConfig.from_env(environ=base).proactive is False
    assert OneBotConfig.from_env(
        environ={**base, "SORA_ONEBOT_PROACTIVE": "1"}
    ).proactive is True
    inbound = parse_message_event(_event())
    assert inbound is not None
    assert reply_action(inbound, "嗯。", echo="e") == private_action(
        inbound.sender_id, "嗯。", echo="e"
    )


@pytest.mark.asyncio
async def test_proactive_is_silent_while_the_switch_is_off(onebot_gateway) -> None:
    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await s.ctx.emit("conversation.message", _proactive_event())
        await ws.send(json.dumps(_event(message_id=101), ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "你好" in action["params"]["message"]
    assert s.adapter.status()["proactive_sent"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("onebot_gateway", [True], indirect=True)
async def test_proactive_reaches_the_last_private_sender(onebot_gateway) -> None:
    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        # 先有一次真实私聊，目标才存在。
        await ws.send(json.dumps(_event(message_id=102), ensure_ascii=False))
        reply = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        assert "你好" in reply["params"]["message"]
        await s.ctx.emit("conversation.message", _proactive_event("proactive-2"))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert action["action"] == "send_private_msg"
    assert action["params"]["user_id"] == 12345
    assert action["params"]["message"] == "想你了"
    assert action["echo"].startswith("proactive-")
    assert s.adapter.status()["proactive_sent"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("onebot_gateway", [True], indirect=True)
async def test_the_same_proactive_line_is_sent_once(onebot_gateway) -> None:
    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(_event(message_id=103), ensure_ascii=False))
        await asyncio.wait_for(ws.recv(), timeout=15)
        await s.ctx.emit("conversation.message", _proactive_event("proactive-3"))
        first = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        assert first["params"]["message"] == "想你了"
        # 同一条事件重放：不发第二条。下一条 WS 帧必须是新的私聊回复。
        await s.ctx.emit("conversation.message", _proactive_event("proactive-3"))
        await ws.send(json.dumps(_event(message_id=104), ensure_ascii=False))
        following = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "你好" in following["params"]["message"]
    status = s.adapter.status()
    assert status["proactive_sent"] == 1
    assert status["proactive_skipped"] >= 1


@pytest.mark.asyncio
@pytest.mark.parametrize("onebot_gateway", [True], indirect=True)
async def test_proactive_without_a_private_sender_is_skipped(onebot_gateway) -> None:
    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await s.ctx.emit("conversation.message", _proactive_event("proactive-4"))
        await ws.send(json.dumps(_event(message_id=105), ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "你好" in action["params"]["message"]
    status = s.adapter.status()
    assert status["proactive_sent"] == 0
    assert status["proactive_skipped"] >= 1


@pytest.mark.asyncio
@pytest.mark.parametrize("onebot_gateway", [True], indirect=True)
async def test_a_proactive_line_without_a_reason_still_reaches_qq(onebot_gateway) -> None:
    """reason_for_initiative 取 None 时，主动消息仍要送到 QQ。"""

    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(_event(message_id=106), ensure_ascii=False))
        await asyncio.wait_for(ws.recv(), timeout=15)
        await s.ctx.emit(
            "conversation.message", _proactive_event("proactive-5", reason=None)
        )
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert action["params"]["message"] == "想你了"
    assert s.adapter.status()["proactive_sent"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("onebot_gateway", [True], indirect=True)
async def test_ordinary_assistant_events_never_go_to_qq(onebot_gateway) -> None:
    """普通回合的助手消息不推到 QQ；下一条 WS 帧必须是私聊回复。"""

    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await s.ctx.emit(
            "conversation.message",
            {"id": "ordinary-1", "role": "assistant", "content": "嗯。", "status": "complete"},
        )
        await ws.send(json.dumps(_event(message_id=107), ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "你好" in action["params"]["message"]
    assert s.adapter.status()["proactive_sent"] == 0


def test_proactive_group_config_validates_the_group_id(monkeypatch) -> None:
    """群号留空只发私聊；写错时给出可见错误，不静默忽略。"""

    monkeypatch.setattr("sora.gateway.config.provider_env_file_settings", lambda: {})
    base = {"SORA_ONEBOT_ENABLED": "1", "SORA_ONEBOT_TOKEN": "t"}
    assert OneBotConfig.from_env(environ=base).proactive_group_id == ""
    assert (
        OneBotConfig.from_env(
            environ={**base, "SORA_ONEBOT_PROACTIVE_GROUP_ID": "999"}
        ).proactive_group_id
        == "999"
    )
    bad = OneBotConfig.from_env(
        environ={**base, "SORA_ONEBOT_PROACTIVE_GROUP_ID": "group-abc"}
    )
    assert bad.error == "invalid_proactive_group"
    assert bad.listening is False
    group = parse_message_event(_group_event())
    assert group is not None
    assert reply_action(group, "嗯。", echo="e") == group_action(
        group.conversation_key, "嗯。", echo="e"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "onebot_gateway", [{"proactive": True, "group_id": "999"}], indirect=True
)
async def test_proactive_group_receives_the_same_line(onebot_gateway) -> None:
    """同一句主动消息既到私聊目标，也到显式配置的群。"""

    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(_event(message_id=110), ensure_ascii=False))
        await asyncio.wait_for(ws.recv(), timeout=15)
        await s.ctx.emit("conversation.message", _proactive_event("proactive-6"))
        first = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        second = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert {first["action"], second["action"]} == {"send_private_msg", "send_group_msg"}
    group = next(a for a in (first, second) if a["action"] == "send_group_msg")
    assert group["params"]["group_id"] == 999
    assert group["params"]["message"] == "想你了"
    assert group["echo"].startswith("proactive-group-")
    status = s.adapter.status()
    assert status["proactive_sent"] == 1
    assert status["proactive_group_sent"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "onebot_gateway", [{"proactive": True, "group_id": "999"}], indirect=True
)
async def test_proactive_group_works_without_a_private_sender(onebot_gateway) -> None:
    """没有私聊目标时，配置了群号仍能收到主动消息。"""

    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await s.ctx.emit("conversation.message", _proactive_event("proactive-7"))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        await ws.send(json.dumps(_event(message_id=111), ensure_ascii=False))
        following = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert action["action"] == "send_group_msg"
    assert "你好" in following["params"]["message"]
    status = s.adapter.status()
    assert status["proactive_sent"] == 0
    assert status["proactive_group_sent"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "onebot_gateway", [{"proactive": True, "group_id": "999"}], indirect=True
)
async def test_proactive_group_is_sent_once_on_replay(onebot_gateway) -> None:
    """同一条主动消息重放时群动作也只发一次。"""

    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(_event(message_id=112), ensure_ascii=False))
        await asyncio.wait_for(ws.recv(), timeout=15)
        await s.ctx.emit("conversation.message", _proactive_event("proactive-8"))
        await asyncio.wait_for(ws.recv(), timeout=15)
        group = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        assert group["action"] == "send_group_msg"
        await s.ctx.emit("conversation.message", _proactive_event("proactive-8"))
        await ws.send(json.dumps(_event(message_id=113), ensure_ascii=False))
        following = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "你好" in following["params"]["message"]
    status = s.adapter.status()
    assert status["proactive_group_sent"] == 1
    assert status["proactive_skipped"] >= 1


def test_a_known_self_id_supplies_the_missing_field() -> None:
    """调用方带入连接上见过的 self_id 时，缺字段的群事件仍能判定 at。"""

    event = _group_event(
        self_id=None,
        message=[
            {"type": "at", "data": {"qq": "88888"}},
            {"type": "text", "data": {"text": "在吗"}},
        ],
    )
    assert parse_message_event(event) is not None
    assert parse_message_event(event).at_self is False
    with_known = parse_message_event(event, known_self_id="88888")
    assert with_known is not None and with_known.at_self is True


@pytest.mark.asyncio
async def test_a_group_event_without_self_id_uses_the_connection_cache(
    onebot_gateway,
) -> None:
    """同一连接上先见过 self_id，后续缺字段的群事件按 @ 命中处理。"""

    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(
            json.dumps(_event(message_id=120, self_id=88888), ensure_ascii=False)
        )
        await asyncio.wait_for(ws.recv(), timeout=15)
        await ws.send(
            json.dumps(
                _group_event(
                    self_id=None,
                    message_id=121,
                    message=[
                        {"type": "at", "data": {"qq": "88888"}},
                        {"type": "text", "data": {"text": "在吗"}},
                    ],
                ),
                ensure_ascii=False,
            )
        )
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert action["action"] == "send_group_msg"
    assert action["params"]["group_id"] == 999
    assert s.adapter.status()["group_unmentioned"] == 0


@pytest.mark.asyncio
async def test_a_group_event_without_any_self_id_is_still_filtered(onebot_gateway) -> None:
    """连接上没有见过的 self_id 时，保守拒绝仍在。"""

    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(
            json.dumps(
                _group_event(
                    self_id=None,
                    message_id=122,
                    message=[
                        {"type": "at", "data": {"qq": "88888"}},
                        {"type": "text", "data": {"text": "在吗"}},
                    ],
                ),
                ensure_ascii=False,
            )
        )
        # 连接上还没有 self_id：适配器发起一次登录查询，本条仍按未命中处理。
        probe = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        assert probe["action"] == "get_login_info"
        await ws.send(json.dumps(_event(message_id=123), ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "你好" in action["params"]["message"]
    assert s.adapter.status()["group_unmentioned"] == 1


def _media_asset(media_type: str) -> dict:
    return {
        "asset_id": f"asset-{media_type}",
        "object_key": "sha256e:" + "a" * 64,
        "media_type": media_type,
        "alt": "",
    }


def test_media_segments_are_bounded_and_typed() -> None:
    """record/video/file 段收 (URL, media_type)，非 URL 形状跳过，总数有上限。"""

    inbound = parse_message_event(
        _event(
            message=[
                {"type": "text", "data": {"text": "看"}},
                {"type": "record", "data": {"url": "https://cdn.example/a.silk"}},
                {"type": "video", "data": {"url": "https://cdn.example/b.mp4"}},
                {"type": "file", "data": {"url": "https://cdn.example/c.bin"}},
                {"type": "record", "data": {"file": "/local/path.silk"}},
                {"type": "image", "data": {"url": "https://cdn.example/d.png"}},
                {"type": "file", "data": {"url": "https://cdn.example/e.bin"}},
            ],
        )
    )
    assert inbound is not None
    assert inbound.media_sources == (
        ("https://cdn.example/a.silk", "audio/onebot"),
        ("https://cdn.example/b.mp4", "video/onebot"),
        ("https://cdn.example/c.bin", "application/octet-stream"),
    )
    assert inbound.pending_record_files == ("/local/path.silk",)
    assert inbound.image_urls == ()
    assert (
        len(inbound.media_sources)
        + len(inbound.image_urls)
        + len(inbound.pending_record_files)
        == MAX_ATTACHMENTS
    )


def test_a_media_only_event_is_a_valid_message() -> None:
    inbound = parse_message_event(
        _event(
            message=[{"type": "record", "data": {"url": "https://cdn.example/a.silk"}}],
        )
    )
    assert inbound is not None and inbound.text == ""
    assert len(inbound.media_sources) == 1


def test_incoming_modality_follows_the_attachment_type() -> None:
    def modality(*types: str) -> str:
        return IncomingMessage(
            channel="onebot",
            sender_id="s",
            conversation_key="s",
            message_id="m",
            text="x",
            attachments=[_media_asset(t) for t in types],
        ).modality

    assert modality() == "text"
    assert modality("image/png") == "image"
    assert modality("audio/onebot") == "voice"
    assert modality("image/png", "audio/onebot") == "voice"
    assert modality("video/onebot", "application/octet-stream") == "text"


@pytest.mark.asyncio
async def test_a_record_segment_lands_in_the_object_store_as_voice(
    onebot_gateway, image_server
) -> None:
    """真 HTTP 服务 + 真对象仓：语音段字节写入磁盘，消息 modality 为 voice。"""

    s = onebot_gateway
    s.adapter._media_fetcher = AttachmentFetcher(allow_private_hosts=True)
    event = _event(
        message_id=130,
        message=[
            {"type": "text", "data": {"text": "听这段"}},
            {"type": "record", "data": {"url": f"{image_server}/a.png"}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "听这段" in action["params"]["message"]
    assert s.adapter.status()["dropped_attachments"] == 0
    async with s.engine.connect() as conn:
        row = await conn.execute(
            sql_text(
                "SELECT media_assets, modality FROM messages WHERE role = 'user' "
                "ORDER BY rowid DESC LIMIT 1"
            )
        )
        assets_raw, modality = row.first()
    assets = json.loads(assets_raw)
    assert assets[0]["media_type"] == "audio/onebot"
    assert modality == "voice"
    stored = object_path_for(s.paths.objects, assets[0]["object_key"])
    assert stored.exists() and s.store.open_bytes(assets[0]["object_key"]) == ONE_PIECE_PNG


@pytest.mark.asyncio
async def test_a_failed_media_download_keeps_the_text_turn(
    onebot_gateway, image_server
) -> None:
    """语音下载失败只计数，文本回合照常，消息不带失败引用。"""

    s = onebot_gateway
    s.adapter._media_fetcher = AttachmentFetcher(allow_private_hosts=True)
    event = _event(
        message_id=131,
        message=[
            {"type": "text", "data": {"text": "语音没取到"}},
            {"type": "record", "data": {"url": f"{image_server}/missing.png"}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "语音没取到" in action["params"]["message"]
    assert s.adapter.status()["dropped_attachments"] == 1
    async with s.engine.connect() as conn:
        row = await conn.execute(
            sql_text(
                "SELECT media_assets, modality FROM messages WHERE role = 'user' "
                "ORDER BY rowid DESC LIMIT 1"
            )
        )
        assets_raw, modality = row.first()
    assert assets_raw is None or json.loads(assets_raw) == []
    assert modality == "text"


async def _last_user_row(engine):
    async with engine.connect() as conn:
        row = await conn.execute(
            sql_text(
                "SELECT content, media_assets, modality FROM messages "
                "WHERE role = 'user' ORDER BY rowid DESC LIMIT 1"
            )
        )
        return row.first()


@pytest.mark.asyncio
async def test_a_record_segment_is_transcribed_by_a_real_asr_provider(
    onebot_gateway, image_server, asr_server
) -> None:
    """真本机 ASR 服务 + 真识别器：转写文本进消息行，字节仍在对象仓。"""

    s = onebot_gateway
    s.adapter._media_fetcher = AttachmentFetcher(allow_private_hosts=True)
    s.ctx.recognizer = _recognizer(asr_server)
    event = _event(
        message_id=140,
        message=[
            {"type": "text", "data": {"text": "听这段"}},
            {"type": "record", "data": {"url": f"{image_server}/a.png"}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "今天天气不错" in action["params"]["message"]
    content, assets_raw, modality = await _last_user_row(s.engine)
    assert "语音转写：今天天气不错" in content
    assert json.loads(assets_raw)[0]["media_type"] == "audio/onebot"
    assert modality == "voice"
    status = s.adapter.status()
    assert status["transcribe_ok"] == 1
    assert status["transcribe_failed"] == 0


@pytest.mark.asyncio
async def test_a_disabled_recognizer_never_claims_a_transcript(
    onebot_gateway, image_server
) -> None:
    """零 Provider 时语音段仍进对象仓，正文说明未能转写。"""

    s = onebot_gateway
    s.adapter._media_fetcher = AttachmentFetcher(allow_private_hosts=True)
    s.ctx.recognizer = DisabledRecognizer()
    event = _event(
        message_id=141,
        message=[
            {"type": "text", "data": {"text": "听这段"}},
            {"type": "record", "data": {"url": f"{image_server}/a.png"}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        await asyncio.wait_for(ws.recv(), timeout=15)

    content, assets_raw, modality = await _last_user_row(s.engine)
    assert "未能转写" in content and "语音转写" not in content
    assert json.loads(assets_raw)[0]["media_type"] == "audio/onebot"
    assert modality == "voice"
    status = s.adapter.status()
    assert status["transcribe_ok"] == 0
    assert status["transcribe_failed"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("asr_server", ["error", "no_text"], indirect=True)
async def test_an_asr_failure_is_reported_in_the_message(
    onebot_gateway, image_server, asr_server
) -> None:
    """Provider 报错或回包没有文本时，正文说明未能转写。"""

    s = onebot_gateway
    s.adapter._media_fetcher = AttachmentFetcher(allow_private_hosts=True)
    s.ctx.recognizer = _recognizer(asr_server)
    event = _event(
        message_id=142,
        message=[
            {"type": "text", "data": {"text": "听这段"}},
            {"type": "record", "data": {"url": f"{image_server}/a.png"}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        await asyncio.wait_for(ws.recv(), timeout=15)

    content, _assets_raw, _modality = await _last_user_row(s.engine)
    assert "未能转写" in content and "语音转写" not in content
    status = s.adapter.status()
    assert status["transcribe_ok"] == 0
    assert status["transcribe_failed"] == 1


@pytest.mark.asyncio
async def test_video_and_file_segments_are_not_sent_to_asr(
    onebot_gateway, image_server, asr_server
) -> None:
    """识别路只处理语音段；视频与文件段仍写入对象仓。"""

    s = onebot_gateway
    s.adapter._media_fetcher = AttachmentFetcher(allow_private_hosts=True)
    s.ctx.recognizer = _recognizer(asr_server)
    event = _event(
        message_id=143,
        message=[
            {"type": "text", "data": {"text": "看这些"}},
            {"type": "video", "data": {"url": f"{image_server}/a.png"}},
            {"type": "file", "data": {"url": f"{image_server}/a.png"}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        await asyncio.wait_for(ws.recv(), timeout=15)

    content, assets_raw, modality = await _last_user_row(s.engine)
    assert "语音" not in content
    assert len(json.loads(assets_raw)) == 2
    assert modality == "text"


def test_login_info_action_and_response_shape() -> None:
    """标准动作形状与回包解析：脏形状不给 self_id。"""

    action = login_info_action(echo="sora-login-abc")
    assert action == {"action": "get_login_info", "params": {}, "echo": "sora-login-abc"}
    assert (
        self_id_from_login_info(
            {"retcode": 0, "echo": "sora-login-abc", "data": {"user_id": 88888}}
        )
        == "88888"
    )
    assert (
        self_id_from_login_info(
            {"retcode": 1, "echo": "sora-login-abc", "data": {"user_id": 88888}}
        )
        is None
    )
    assert (
        self_id_from_login_info(
            {"retcode": 0, "echo": "other", "data": {"user_id": 88888}}
        )
        is None
    )
    assert (
        self_id_from_login_info({"retcode": 0, "echo": "sora-login-abc", "data": {}})
        is None
    )
    assert (
        self_id_from_login_info(
            {"retcode": 0, "echo": "sora-login-abc", "data": {"user_id": True}}
        )
        is None
    )


@pytest.mark.asyncio
async def test_a_login_info_reply_supplies_self_id_for_later_group_events(
    onebot_gateway,
) -> None:
    """查询回包到达后，同一连接上缺 self_id 的群事件可以判定 @。"""

    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(
            json.dumps(
                _group_event(
                    self_id=None,
                    message_id=150,
                    message=[{"type": "text", "data": {"text": "早"}}],
                ),
                ensure_ascii=False,
            )
        )
        probe = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        assert probe["action"] == "get_login_info"
        await ws.send(
            json.dumps(
                {
                    "retcode": 0,
                    "echo": probe["echo"],
                    "data": {"user_id": 88888, "nickname": "早空"},
                },
                ensure_ascii=False,
            )
        )
        await ws.send(
            json.dumps(
                _group_event(
                    self_id=None,
                    message_id=151,
                    message=[
                        {"type": "at", "data": {"qq": "88888"}},
                        {"type": "text", "data": {"text": "在吗"}},
                    ],
                ),
                ensure_ascii=False,
            )
        )
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert action["action"] == "send_group_msg"
    assert s.adapter.status()["login_info_count"] == 1


@pytest.mark.asyncio
async def test_login_info_is_requested_only_once_per_connection(onebot_gateway) -> None:
    """同一连接只查询一次：后续群事件不重复发动作帧。"""

    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(
            json.dumps(
                _group_event(
                    self_id=None,
                    message_id=152,
                    message=[{"type": "text", "data": {"text": "早"}}],
                ),
                ensure_ascii=False,
            )
        )
        assert json.loads(await asyncio.wait_for(ws.recv(), timeout=15))["action"] == (
            "get_login_info"
        )
        await ws.send(
            json.dumps(
                _group_event(
                    self_id=None,
                    message_id=153,
                    message=[{"type": "text", "data": {"text": "早"}}],
                ),
                ensure_ascii=False,
            )
        )
        await ws.send(json.dumps(_event(message_id=154), ensure_ascii=False))
        following = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "你好" in following["params"]["message"]
    assert s.adapter.status()["group_unmentioned"] == 2

    status = s.adapter.status()
    assert status["transcribe_ok"] == 0
    assert status["transcribe_failed"] == 0


def _media_info(file: str, url: str) -> dict:
    """SnowLuma mediaInfoSchema 的回包形状。"""

    return {
        "file": file,
        "url": url,
        "file_size": "24",
        "file_name": "a.png",
    }


def test_get_image_action_and_response_shape() -> None:
    assert get_image_action("CACHE-KEY", echo="sora-image-x") == {
        "action": "get_image",
        "params": {"file": "CACHE-KEY"},
        "echo": "sora-image-x",
    }
    ok = {"retcode": 0, "echo": "sora-image-x", "data": {}}
    assert (
        image_url_from_response({**ok, "data": _media_info("k", "https://cdn.example/a.png")})
        == "https://cdn.example/a.png"
    )
    assert (
        image_url_from_response({**ok, "data": _media_info("https://cdn.example/b.png", "")})
        == "https://cdn.example/b.png"
    )
    assert image_url_from_response({**ok, "retcode": 1}) is None
    assert image_url_from_response({**ok, "echo": "other"}) is None
    assert image_url_from_response({**ok, "data": _media_info("k", "/local/a.png")}) is None
    assert image_url_from_response({**ok, "data": "not-an-object"}) is None


def test_non_url_image_files_are_kept_for_lookup() -> None:
    inbound = parse_message_event(
        _event(
            message=[
                {"type": "text", "data": {"text": "看"}},
                {"type": "image", "data": {"file": "CACHE-KEY-1"}},
                {"type": "image", "data": {"file": "base64://AAAA"}},
                {"type": "image", "data": {"url": "https://cdn.example/a.png"}},
            ],
        )
    )
    assert inbound is not None
    assert inbound.pending_image_files == ("CACHE-KEY-1",)
    assert inbound.inline_image_bytes == (b"\x00\x00\x00",)
    assert inbound.image_urls == ("https://cdn.example/a.png",)


@pytest.mark.asyncio
async def test_get_image_response_supplies_a_download_url(
    onebot_gateway, image_server
) -> None:
    """缓存键形状的 image 段经 get_image 补到下载地址，字节写入对象仓。"""

    s = onebot_gateway
    s.adapter._media_fetcher = AttachmentFetcher(allow_private_hosts=True)
    event = _event(
        message_id=160,
        message=[
            {"type": "text", "data": {"text": "看图"}},
            {"type": "image", "data": {"file": "CACHE-KEY-1"}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        probe = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        assert probe["action"] == "get_image"
        assert probe["params"]["file"] == "CACHE-KEY-1"
        await ws.send(
            json.dumps(
                {
                    "retcode": 0,
                    "echo": probe["echo"],
                    "data": _media_info("CACHE-KEY-1", f"{image_server}/a.png"),
                },
                ensure_ascii=False,
            )
        )
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "看图" in action["params"]["message"]
    _content, assets_raw, _modality = await _last_user_row(s.engine)
    assets = json.loads(assets_raw)
    assert assets[0]["media_type"] == "image/png"
    assert s.store.open_bytes(assets[0]["object_key"]) == ONE_PIECE_PNG
    status = s.adapter.status()
    assert status["image_actions_sent"] == 1
    assert status["image_actions_resolved"] == 1


@pytest.mark.asyncio
async def test_two_image_files_are_resolved_before_the_turn(
    onebot_gateway, image_server
) -> None:
    """两个缓存键各发一次动作，回包到齐后一次派发、两个引用。"""

    s = onebot_gateway
    s.adapter._media_fetcher = AttachmentFetcher(allow_private_hosts=True)
    event = _event(
        message_id=161,
        message=[
            {"type": "text", "data": {"text": "看图"}},
            {"type": "image", "data": {"file": "CACHE-KEY-1"}},
            {"type": "image", "data": {"file": "CACHE-KEY-2"}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        first = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        second = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        assert {first["params"]["file"], second["params"]["file"]} == {
            "CACHE-KEY-1",
            "CACHE-KEY-2",
        }
        for probe in (first, second):
            leaf = "/a.png" if probe["params"]["file"] == "CACHE-KEY-1" else "/b.png"
            await ws.send(
                json.dumps(
                    {
                        "retcode": 0,
                        "echo": probe["echo"],
                        "data": _media_info(probe["params"]["file"], f"{image_server}{leaf}"),
                    },
                    ensure_ascii=False,
                )
            )
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "看图" in action["params"]["message"]
    _content, assets_raw, _modality = await _last_user_row(s.engine)
    assert len(json.loads(assets_raw)) == 2
    status = s.adapter.status()
    assert status["image_actions_sent"] == 2
    assert status["image_actions_resolved"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("response", ["empty_url", "retcode", "local_path"])
async def test_a_bad_get_image_response_keeps_the_text_turn(
    onebot_gateway, response
) -> None:
    """回包没有可下载地址时只计数，文本回合照常。"""

    s = onebot_gateway
    event = _event(
        message_id=162,
        message=[
            {"type": "text", "data": {"text": "看图"}},
            {"type": "image", "data": {"file": "CACHE-KEY-1"}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        probe = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        remote_url = "" if response == "empty_url" else (
            "/local/a.png" if response == "local_path" else "https://cdn.example/a.png"
        )
        await ws.send(
            json.dumps(
                {
                    "retcode": 1 if response == "retcode" else 0,
                    "echo": probe["echo"],
                    "data": _media_info("CACHE-KEY-1", remote_url),
                },
                ensure_ascii=False,
            )
        )
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "看图" in action["params"]["message"]
    _content, assets_raw, _modality = await _last_user_row(s.engine)
    assert assets_raw is None or json.loads(assets_raw) == []
    assert s.adapter.status()["image_actions_failed"] == 1


@pytest.mark.asyncio
async def test_an_image_lookup_timeout_keeps_the_text_turn(onebot_gateway) -> None:
    """没有回包时按没有这张图片继续，不把消息挂住。"""

    s = onebot_gateway
    s.adapter._image_action_timeout_s = 0.2
    event = _event(
        message_id=163,
        message=[
            {"type": "text", "data": {"text": "看图"}},
            {"type": "image", "data": {"file": "CACHE-KEY-1"}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        assert json.loads(await asyncio.wait_for(ws.recv(), timeout=15))["action"] == (
            "get_image"
        )
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "看图" in action["params"]["message"]
    status = s.adapter.status()
    assert status["image_actions_sent"] == 1
    assert status["image_actions_resolved"] == 0


@pytest.mark.asyncio
async def test_repeated_image_bytes_keep_one_reference(
    onebot_gateway, image_server
) -> None:
    """两张图片的字节相同时，消息行只留一条引用，回合照常。"""

    s = onebot_gateway
    s.adapter._media_fetcher = AttachmentFetcher(allow_private_hosts=True)
    event = _event(
        message_id=164,
        message=[
            {"type": "text", "data": {"text": "看图"}},
            {"type": "image", "data": {"file": "CACHE-KEY-1"}},
            {"type": "image", "data": {"file": "CACHE-KEY-2"}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        first = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        second = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        for probe in (first, second):
            await ws.send(
                json.dumps(
                    {
                        "retcode": 0,
                        "echo": probe["echo"],
                        "data": _media_info(probe["params"]["file"], f"{image_server}/a.png"),
                    },
                    ensure_ascii=False,
                )
            )
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "看图" in action["params"]["message"]
    _content, assets_raw, _modality = await _last_user_row(s.engine)
    assert len(json.loads(assets_raw)) == 1
    assert s.adapter.status()["image_actions_resolved"] == 2


def test_inline_image_decoding_shapes() -> None:
    """base64 段解码出真实字节；脏形状与超大段返回空值。"""

    encoded = "base64://" + base64.b64encode(ONE_PIECE_PNG).decode("ascii")
    assert decode_inline_image(encoded) == ONE_PIECE_PNG
    assert decode_inline_image("base64://!!!!") is None
    assert decode_inline_image("base64://") is None
    assert decode_inline_image("https://cdn.example/a.png") is None
    assert decode_inline_image("base64://" + "A" * (MAX_ASSET_BYTES * 2 + 1)) is None
    inbound = parse_message_event(
        _event(
            message=[
                {"type": "image", "data": {"file": encoded}},
                {"type": "image", "data": {"file": encoded}},
                {"type": "image", "data": {"file": "CACHE-KEY-1"}},
                {"type": "image", "data": {"url": "https://cdn.example/a.png"}},
                {"type": "image", "data": {"url": "https://cdn.example/b.png"}},
            ],
        )
    )
    assert inbound is not None
    assert len(inbound.inline_image_bytes) == 2
    assert (
        len(inbound.inline_image_bytes)
        + len(inbound.pending_image_files)
        + len(inbound.image_urls)
        == MAX_ATTACHMENTS
    )


@pytest.mark.asyncio
async def test_an_inline_image_segment_skips_the_lookup(onebot_gateway) -> None:
    """base64 段直接写入对象仓，不发动作帧、回复照常。"""

    s = onebot_gateway
    encoded = "base64://" + base64.b64encode(ONE_PIECE_PNG).decode("ascii")
    event = _event(
        message_id=170,
        message=[
            {"type": "text", "data": {"text": "看图"}},
            {"type": "image", "data": {"file": encoded}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "看图" in action["params"]["message"]
    _content, assets_raw, modality = await _last_user_row(s.engine)
    assets = json.loads(assets_raw)
    assert assets[0]["media_type"] == "image/png"
    assert modality == "image"
    assert s.store.open_bytes(assets[0]["object_key"]) == ONE_PIECE_PNG
    status = s.adapter.status()
    assert status["inline_images_seen"] == 1
    assert status["image_actions_sent"] == 0


@pytest.mark.asyncio
async def test_inline_and_lookup_images_arrive_in_one_turn(
    onebot_gateway, image_server
) -> None:
    """一张内联图与一张缓存键图经回包后合成同一个回合。"""

    s = onebot_gateway
    s.adapter._media_fetcher = AttachmentFetcher(allow_private_hosts=True)
    encoded = "base64://" + base64.b64encode(ONE_PIECE_PNG).decode("ascii")
    event = _event(
        message_id=171,
        message=[
            {"type": "text", "data": {"text": "看图"}},
            {"type": "image", "data": {"file": encoded}},
            {"type": "image", "data": {"file": "CACHE-KEY-1"}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        probe = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        assert probe["action"] == "get_image"
        await ws.send(
            json.dumps(
                {
                    "retcode": 0,
                    "echo": probe["echo"],
                    "data": _media_info("CACHE-KEY-1", f"{image_server}/b.png"),
                },
                ensure_ascii=False,
            )
        )
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "看图" in action["params"]["message"]
    _content, assets_raw, _modality = await _last_user_row(s.engine)
    assert len(json.loads(assets_raw)) == 2
    assert s.adapter.status()["inline_images_seen"] == 1


@pytest.mark.asyncio
async def test_a_broken_inline_image_keeps_the_text_turn(onebot_gateway) -> None:
    """脏 base64 不进待查缓存键，也不进对象仓。"""

    s = onebot_gateway
    event = _event(
        message_id=172,
        message=[
            {"type": "text", "data": {"text": "看图"}},
            {"type": "image", "data": {"file": "base64://!!!!"}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "看图" in action["params"]["message"]
    _content, assets_raw, _modality = await _last_user_row(s.engine)
    assert assets_raw is None or json.loads(assets_raw) == []
    assert s.adapter.status()["inline_images_seen"] == 0


def _record_info(file: str, wav: bytes) -> dict:
    """SnowLuma get_record 转码成功时的回包形状。"""

    return {
        **_media_info(file, ""),
        "out_format": "wav",
        "base64": base64.b64encode(wav).decode("ascii"),
    }


def test_get_record_action_and_response_shape() -> None:
    assert get_record_action("VOICE-CACHE", echo="sora-record-x") == {
        "action": "get_record",
        "params": {"file": "VOICE-CACHE", "out_format": "wav"},
        "echo": "sora-record-x",
    }
    ok = {"retcode": 0, "echo": "sora-record-x", "data": _record_info("k", b"RIFF-WAV")}
    assert record_audio_from_response(ok) == (b"RIFF-WAV", "audio/wav")
    assert record_audio_from_response({**ok, "retcode": 1}) is None
    assert record_audio_from_response({**ok, "echo": "other"}) is None
    assert (
        record_audio_from_response(
            {**ok, "data": {**ok["data"], "out_format": "unknown"}}
        )
        is None
    )
    assert (
        record_audio_from_response({**ok, "data": {**ok["data"], "base64": "!!!!"}})
        is None
    )


def test_a_record_cache_id_is_kept_for_transcoding() -> None:
    inbound = parse_message_event(
        _event(
            message=[
                {"type": "text", "data": {"text": "听"}},
                {"type": "record", "data": {"file": "VOICE-CACHE"}},
            ],
        )
    )
    assert inbound is not None
    assert inbound.pending_record_files == ("VOICE-CACHE",)
    assert inbound.media_sources == ()


@pytest.mark.asyncio
async def test_get_record_transcodes_and_feeds_the_asr_provider(
    onebot_gateway, asr_server
) -> None:
    """缓存键语音段转成 WAV 后交给真 ASR 服务，转写文本进消息行。"""

    s = onebot_gateway
    s.ctx.recognizer = _recognizer(asr_server)
    event = _event(
        message_id=180,
        message=[
            {"type": "text", "data": {"text": "听这段"}},
            {"type": "record", "data": {"file": "VOICE-CACHE"}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        probe = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        assert probe["action"] == "get_record"
        assert probe["params"]["out_format"] == "wav"
        await ws.send(
            json.dumps(
                {
                    "retcode": 0,
                    "echo": probe["echo"],
                    "data": _record_info("VOICE-CACHE", b"RIFF-WAV"),
                },
                ensure_ascii=False,
            )
        )
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "今天天气不错" in action["params"]["message"]
    content, assets_raw, modality = await _last_user_row(s.engine)
    assert "语音转写：今天天气不错" in content
    assert json.loads(assets_raw)[0]["media_type"] == "audio/wav"
    assert modality == "voice"
    status = s.adapter.status()
    assert status["record_actions_sent"] == 1
    assert status["record_actions_resolved"] == 1
    assert status["transcribe_ok"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["retcode", "no_base64", "bad_format"])
async def test_a_bad_get_record_response_keeps_the_text_turn(
    onebot_gateway, bad
) -> None:
    """转码回包不可用时正文说明未能转写，文本回合照常。"""

    s = onebot_gateway
    event = _event(
        message_id=181,
        message=[
            {"type": "text", "data": {"text": "听这段"}},
            {"type": "record", "data": {"file": "VOICE-CACHE"}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        probe = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        data = _record_info("VOICE-CACHE", b"RIFF-WAV")
        if bad == "no_base64":
            data.pop("base64")
        elif bad == "bad_format":
            data["out_format"] = "unknown"
        await ws.send(
            json.dumps(
                {
                    "retcode": 1 if bad == "retcode" else 0,
                    "echo": probe["echo"],
                    "data": data,
                },
                ensure_ascii=False,
            )
        )
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "听这段" in action["params"]["message"]
    content, assets_raw, _modality = await _last_user_row(s.engine)
    assert "未能转写" in content and "语音转写" not in content
    assert assets_raw is None or json.loads(assets_raw) == []
    status = s.adapter.status()
    assert status["record_actions_failed"] == 1
    assert status["transcribe_failed"] == 1


@pytest.mark.asyncio
async def test_image_and_record_lookups_finish_one_turn(
    onebot_gateway, image_server, asr_server
) -> None:
    """图片与语音两类动作回包到齐后合成同一个回合。"""

    s = onebot_gateway
    s.adapter._media_fetcher = AttachmentFetcher(allow_private_hosts=True)
    s.ctx.recognizer = _recognizer(asr_server)
    event = _event(
        message_id=182,
        message=[
            {"type": "text", "data": {"text": "看听说"}},
            {"type": "image", "data": {"file": "CACHE-KEY-1"}},
            {"type": "record", "data": {"file": "VOICE-CACHE"}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        first = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        second = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        assert {first["action"], second["action"]} == {"get_image", "get_record"}
        for probe in (first, second):
            data = (
                _media_info("CACHE-KEY-1", f"{image_server}/a.png")
                if probe["action"] == "get_image"
                else _record_info("VOICE-CACHE", b"RIFF-WAV")
            )
            await ws.send(
                json.dumps(
                    {"retcode": 0, "echo": probe["echo"], "data": data},
                    ensure_ascii=False,
                )
            )
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "今天天气不错" in action["params"]["message"]
    content, assets_raw, modality = await _last_user_row(s.engine)
    assets = json.loads(assets_raw)
    assert {a["media_type"] for a in assets} == {"image/png", "audio/wav"}
    assert modality == "voice"
    assert "语音转写：今天天气不错" in content
    status = s.adapter.status()
    assert status["image_actions_resolved"] == 1
    assert status["record_actions_resolved"] == 1


async def _run_onebot_outbound(
    s, event: dict, submit_payload: dict
) -> dict:
    """把一条事件送进适配器的出口路径并返回收到的第一个动作。"""

    sent: list[dict] = []

    class _SinkWebsocket:
        async def send_json(self, action: dict) -> None:
            sent.append(action)

        async def send(self, raw: str) -> None:
            sent.append(json.loads(raw))

    async def _submit(message, account_id, **_kwargs):
        return submit_payload, 200

    s.gateway.submit = _submit
    await s.adapter._dispatch(_SinkWebsocket(), parse_message_event(event))
    assert sent, "出口路径没有发出动作"
    return sent[-1]


@pytest.mark.asyncio
async def test_an_assistant_media_asset_is_sent_back_as_a_segment(
    onebot_gateway,
) -> None:
    """助手回复带语音资产时，出口动作是文本加 record 段的数组。"""

    s = onebot_gateway
    audio = b"RIFF-WAV-BYTES"
    ref = await s.ctx.utterance_assets.store(audio, media_type="audio/wav")
    assert ref is not None
    action = await _run_onebot_outbound(
        s,
        _event(message_id=191),
        {
            "reply_text": "这是回复",
            "reply_media_assets": [
                {
                    "asset_id": ref["asset_id"],
                    "object_key": ref["object_key"],
                    "media_type": "audio/wav",
                }
            ],
        },
    )
    message = action["params"]["message"]
    assert isinstance(message, list)
    assert message[0] == {"type": "text", "data": {"text": "这是回复"}}
    assert message[1]["type"] == "record"
    expected = "base64://" + base64.b64encode(audio).decode("ascii")
    assert message[1]["data"]["file"] == expected
    assert s.adapter.status()["sent_messages"] == 1


@pytest.mark.asyncio
async def test_a_missing_media_asset_degrades_to_a_text_reply(
    onebot_gateway,
) -> None:
    """读不到媒体字节时只发文本，并计数一次丢弃。"""

    s = onebot_gateway
    action = await _run_onebot_outbound(
        s,
        _event(message_id=192),
        {
            "reply_text": "只有文本",
            "reply_media_assets": [
                {"asset_id": "a1", "object_key": "missing-key", "media_type": "audio/wav"}
            ],
        },
    )
    assert action["params"]["message"] == "只有文本"
    assert s.adapter.status()["dropped_attachments"] == 1
    assert s.adapter.status()["sent_messages"] == 1


@pytest.mark.asyncio
async def test_an_assistant_text_reply_without_media_stays_plain_text(
    onebot_gateway,
) -> None:
    """没有媒体资产时出口动作保持纯文本，不凭空造数组。"""

    s = onebot_gateway
    action = await _run_onebot_outbound(
        s,
        _event(message_id=193),
        {"reply_text": "纯文本回复"},
    )
    assert action["params"]["message"] == "纯文本回复"
    assert s.adapter.status()["sent_messages"] == 1


def test_image_fallback_tokens_are_recorded() -> None:
    """带有直链与缓存标识的图片段记录 fallback 关联；纯直链或伪缓存键不记录。"""

    inbound = parse_message_event(
        _event(
            message=[
                {
                    "type": "image",
                    "data": {
                        "url": "https://example.com/expired.png",
                        "file": "CACHE-FALLBACK-1",
                    },
                },
                {"type": "image", "data": {"url": "https://example.com/clean.png"}},
                {
                    "type": "image",
                    "data": {
                        "url": "https://example.com/another.png",
                        "file": "https://example.com/another.png",
                    },
                },
            ],
        )
    )
    assert inbound is not None
    assert inbound.image_urls == (
        "https://example.com/expired.png",
        "https://example.com/clean.png",
        "https://example.com/another.png",
    )
    assert inbound.image_fallbacks == (
        ("https://example.com/expired.png", "CACHE-FALLBACK-1"),
    )


@pytest.mark.asyncio
async def test_expired_image_url_retries_via_get_image_and_recovers(
    onebot_gateway, image_server
) -> None:
    """失效图片直链经 get_image 重新获取下载地址，重试成功后附件正常入库。"""

    s = onebot_gateway
    s.adapter._media_fetcher = AttachmentFetcher(allow_private_hosts=True)
    event = _event(
        message_id=194,
        message=[
            {"type": "text", "data": {"text": "重试图片"}},
            {
                "type": "image",
                "data": {
                    "url": f"{image_server}/missing.png",
                    "file": "CACHE-RETRY-1",
                },
            },
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        probe = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        assert probe["action"] == "get_image"
        assert probe["params"]["file"] == "CACHE-RETRY-1"
        await ws.send(
            json.dumps(
                {
                    "retcode": 0,
                    "echo": probe["echo"],
                    "data": _media_info("CACHE-RETRY-1", f"{image_server}/a.png"),
                },
                ensure_ascii=False,
            )
        )
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "重试图片" in action["params"]["message"]
    status = s.adapter.status()
    assert status["image_retries_attempted"] == 1
    assert status["image_retries_resolved"] == 1
    assert status["dropped_attachments"] == 0
    _content, assets_raw, _modality = await _last_user_row(s.engine)
    assets = json.loads(assets_raw)
    assert len(assets) == 1
    assert assets[0]["media_type"] == "image/png"
    assert s.store.open_bytes(assets[0]["object_key"]) == ONE_PIECE_PNG


@pytest.mark.asyncio
async def test_expired_image_url_retry_failure_drops_cleanly(
    onebot_gateway, image_server
) -> None:
    """失效图片直链重试动作失败时，丢弃计数正确递增，文本回合正常完成。"""

    s = onebot_gateway
    s.adapter._media_fetcher = AttachmentFetcher(allow_private_hosts=True)
    event = _event(
        message_id=195,
        message=[
            {"type": "text", "data": {"text": "重试失败"}},
            {
                "type": "image",
                "data": {
                    "url": f"{image_server}/missing.png",
                    "file": "CACHE-RETRY-FAIL",
                },
            },
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        probe = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        assert probe["action"] == "get_image"
        await ws.send(
            json.dumps(
                {"retcode": 1, "echo": probe["echo"]},
                ensure_ascii=False,
            )
        )
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "重试失败" in action["params"]["message"]
    status = s.adapter.status()
    assert status["image_retries_attempted"] == 1
    assert status["image_retries_resolved"] == 0
    assert status["image_actions_failed"] == 1
    assert status["dropped_attachments"] == 1


@pytest.mark.asyncio
async def test_expired_image_url_second_failure_does_not_loop(
    onebot_gateway, image_server
) -> None:
    """重试获取的新地址仍然下载失败时，不发起循环重试，安全丢弃并完成回合。"""

    s = onebot_gateway
    s.adapter._media_fetcher = AttachmentFetcher(allow_private_hosts=True)
    event = _event(
        message_id=196,
        message=[
            {"type": "text", "data": {"text": "二次失败"}},
            {
                "type": "image",
                "data": {
                    "url": f"{image_server}/missing.png",
                    "file": "CACHE-RETRY-2ND",
                },
            },
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        probe = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        assert probe["action"] == "get_image"
        await ws.send(
            json.dumps(
                {
                    "retcode": 0,
                    "echo": probe["echo"],
                    "data": _media_info("CACHE-RETRY-2ND", f"{image_server}/missing_second.png"),
                },
                ensure_ascii=False,
            )
        )
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert "二次失败" in action["params"]["message"]
    status = s.adapter.status()
    assert status["image_retries_attempted"] == 1
    assert status["image_retries_resolved"] == 0
    assert status["dropped_attachments"] == 1


def test_a_connection_from_another_host_is_refused_even_with_the_token() -> None:
    """ADR-06：通道只接本机连接。令牌对、来源不在本机，同样拒绝。"""

    adapter = OneBotAdapter(None, OneBotConfig(enabled=True, token=TOKEN))

    def ws(host: str, token: str = TOKEN):
        return SimpleNamespace(
            headers={"authorization": f"Bearer {token}"},
            client=SimpleNamespace(host=host),
        )

    assert adapter._authorized(ws("127.0.0.1")) is True
    assert adapter._authorized(ws("::1")) is True
    assert adapter._authorized(ws("localhost")) is True
    assert adapter._authorized(ws("10.0.0.9")) is False, "非本机来源必须拒绝"
    assert adapter._authorized(ws("127.0.0.1", "wrong")) is False
    assert adapter._authorized(
        SimpleNamespace(headers={"authorization": f"Bearer {TOKEN}"}, client=None)
    ) is False, "拿不到来源的连接按非本机处理"


def test_group_allowlist_is_parsed_and_validated() -> None:
    base = {"SORA_ONEBOT_ENABLED": "1", "SORA_ONEBOT_TOKEN": "t" * 32}
    allowed = OneBotConfig.from_env(
        environ={**base, "SORA_ONEBOT_GROUP_ALLOWLIST": "1072103618"}
    )
    assert allowed.group_allowlist == ("1072103618",)
    assert allowed.error is None

    two = OneBotConfig.from_env(
        environ={**base, "SORA_ONEBOT_GROUP_ALLOWLIST": "1072103618, 123456"}
    )
    assert two.group_allowlist == ("1072103618", "123456")

    bad = OneBotConfig.from_env(
        environ={**base, "SORA_ONEBOT_GROUP_ALLOWLIST": "1072103618,room"}
    )
    assert bad.error == "invalid_group_allowlist"


# --- 主人与朋友（身份与作用域，2026-11-23） --------------------------------


async def _owner_ledger_counts(engine) -> dict[str, int]:
    """主人那几张表的行数：证据、事件证据、断言。不是主人的回合一行都不该加。"""

    counts: dict[str, int] = {}
    async with engine.connect() as conn:
        for table in ("interaction_evidence", "evidence_events", "assertions"):
            counts[table] = (
                await conn.execute(sql_text(f"SELECT COUNT(*) FROM {table}"))
            ).scalar_one()
    return counts


def test_owner_id_config_is_parsed_and_validated(monkeypatch) -> None:
    """主人号留空沿用旧行为；写错时是可见错误，不能静默变成「所有人都是主人」。"""

    monkeypatch.setattr("sora.gateway.config.provider_env_file_settings", lambda: {})
    base = {"SORA_ONEBOT_ENABLED": "1", "SORA_ONEBOT_TOKEN": "t"}
    assert OneBotConfig.from_env(environ=base).owner_ids == ()
    assert OneBotConfig.from_env(
        environ={**base, "SORA_ONEBOT_OWNER_ID": " 11111 , 22222 "}
    ).owner_ids == ("11111", "22222")
    bad = OneBotConfig.from_env(environ={**base, "SORA_ONEBOT_OWNER_ID": "me"})
    assert bad.error == "invalid_owner_id"
    assert bad.listening is False


@pytest.mark.parametrize(
    "onebot_gateway",
    [{"owner_ids": ("11111",), "proactive": True}],
    indirect=True,
)
@pytest.mark.asyncio
async def test_a_friend_private_chat_gets_its_own_scope(onebot_gateway) -> None:
    """不是主人的人私聊她：单独的 person 作用域，主人的台账一行不加，也不成为主动开口的收件人。"""

    s = onebot_gateway
    before = await _owner_ledger_counts(s.engine)
    event = _event(
        message_id=201,
        sender={"user_id": 12345, "nickname": "小明"},
        message=[{"type": "text", "data": {"text": "我叫小明，我喜欢奶茶"}}],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        targets = [sender for sender in s.adapter._sessions.values() if sender]

    assert action["action"] == "send_private_msg"
    assert action["params"]["user_id"] == 12345
    assert s.runs.last_send["memory_scope"] == "person:onebot:12345"
    assert s.runs.last_send["speaker_id"] == "onebot:12345"
    assert s.runs.last_send["speaker_name"] == "小明"
    assert targets == []
    status = s.adapter.status()
    assert status["owner_configured"] is True
    assert status["private_friend_turns"] == 1
    assert await _owner_ledger_counts(s.engine) == before
    # 提示词里没有主人的称呼，并且说明了对方不是主人。
    system = str(s.model.calls[-1].get("system") or "")
    assert "私聊补充" in system
    assert "「小明」" in system


@pytest.mark.parametrize(
    "onebot_gateway",
    [{"owner_ids": ("12345",)}],
    indirect=True,
)
@pytest.mark.asyncio
async def test_the_owner_private_chat_stays_the_owner(onebot_gateway) -> None:
    """主人自己私聊她：仍是 private，证据照常写。"""

    s = onebot_gateway
    before = await _owner_ledger_counts(s.engine)
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(_event(message_id=202), ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        targets = [sender for sender in s.adapter._sessions.values() if sender]

    assert action["action"] == "send_private_msg"
    assert s.runs.last_send["memory_scope"] == "private"
    assert "speaker_id" not in s.runs.last_send
    assert targets == ["12345"]
    after = await _owner_ledger_counts(s.engine)
    assert after["interaction_evidence"] > before["interaction_evidence"]
    assert s.adapter.status()["private_friend_turns"] == 0


@pytest.mark.asyncio
async def test_without_an_owner_id_every_private_chat_is_the_owner(onebot_gateway) -> None:
    """没配主人号：沿用旧行为，读数说明没配置。"""

    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(_event(message_id=203), ensure_ascii=False))
        await asyncio.wait_for(ws.recv(), timeout=15)

    assert s.runs.last_send["memory_scope"] == "private"
    assert s.adapter.status()["owner_configured"] is False


@pytest.mark.asyncio
async def test_a_mentioned_group_turn_does_not_write_the_owner_memory(onebot_gateway) -> None:
    """群里 @ 她说「我叫小明」：不是主人在说话，主人的证据与断言一行不加。"""

    s = onebot_gateway
    before = await _owner_ledger_counts(s.engine)
    event = _group_event(
        message_id=204,
        sender={"user_id": 12345, "card": "小明", "nickname": "明"},
        message=[
            {"type": "at", "data": {"qq": "88888"}},
            {"type": "text", "data": {"text": "我叫小明，我喜欢奶茶"}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert action["action"] == "send_group_msg"
    assert s.runs.last_send["memory_scope"] == "group:999"
    assert s.runs.last_send["speaker_id"] == "onebot:12345"
    assert await _owner_ledger_counts(s.engine) == before


# --- 群聊上下文（2026-11-23） --------------------------------------------


def test_reply_mentions_and_stickers_are_kept_in_the_text() -> None:
    """引用记下被引用的 id；@ 别人留在正文里；表情变成「[表情]」。"""

    inbound = parse_message_event(
        _group_event(
            message=[
                {"type": "reply", "data": {"id": "555"}},
                {"type": "at", "data": {"qq": "77777", "name": "小红"}},
                {"type": "text", "data": {"text": "你看这个"}},
                {"type": "face", "data": {"id": "1"}},
            ]
        )
    )
    assert inbound is not None
    assert inbound.reply_to == "555"
    assert inbound.mentions == ("77777",)
    assert inbound.text == "@小红 你看这个[表情]"
    assert inbound.at_self is False
    sticker = parse_message_event(
        _event(message=[{"type": "mface", "data": {"summary": "[狗头]"}}])
    )
    assert sticker is not None and sticker.text == "[狗头]"


async def _count_rows(engine, origin: str) -> int:
    async with engine.connect() as conn:
        return (
            await conn.execute(
                sql_text("SELECT COUNT(*) FROM messages WHERE turn_origin = :o"),
                {"o": origin},
            )
        ).scalar_one()


@pytest.mark.asyncio
async def test_unmentioned_group_lines_become_history_for_the_next_turn(
    onebot_gateway,
) -> None:
    """没 @ 她的话进群会话历史：下一次被 @ 时模型看得见；不写证据，也不算主人开口。"""

    s = onebot_gateway
    before = await _owner_ledger_counts(s.engine)
    chatter = _group_event(
        message_id=311,
        user_id=23456,
        sender={"user_id": 23456, "card": "小红"},
        message=[{"type": "text", "data": {"text": "周末一起去爬山吧"}}],
    )
    asked = _group_event(
        message_id=312,
        sender={"user_id": 12345, "card": "小明"},
        message=[
            {"type": "at", "data": {"qq": "88888"}},
            {"type": "text", "data": {"text": "你去不去"}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(chatter, ensure_ascii=False))
        await ws.send(json.dumps(asked, ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert action["action"] == "send_group_msg"
    assert s.adapter.status()["group_lines_observed"] == 1
    history = str(s.model.calls[-1].get("history") or "")
    assert "小红：周末一起去爬山吧" in history
    assert await _count_rows(s.engine, "group-observed") == 1
    assert await _count_rows(s.engine, "group-turn") >= 1
    assert await _owner_ledger_counts(s.engine) == before
    assert await s.ctx.conversations.last_user_message_at() is None


@pytest.mark.asyncio
async def test_a_reply_to_her_message_counts_as_talking_to_her(onebot_gateway) -> None:
    """回复她说过的话、没 @ 她：也当成在叫她，并且她读得到引用的是哪句。"""

    s = onebot_gateway
    first = _group_event(
        message_id=321,
        message=[
            {"type": "at", "data": {"qq": "88888"}},
            {"type": "text", "data": {"text": "在吗"}},
        ],
    )
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(first, ensure_ascii=False))
        sent = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        # SnowLuma 的回包带回这条消息在 QQ 上的 message_id。
        await ws.send(
            json.dumps(
                {"status": "ok", "retcode": 0, "data": {"message_id": 9001}, "echo": sent["echo"]}
            )
        )
        follow = _group_event(
            message_id=322,
            message=[
                {"type": "reply", "data": {"id": "9001"}},
                {"type": "text", "data": {"text": "真的假的"}},
            ],
        )
        await ws.send(json.dumps(follow, ensure_ascii=False))
        action = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))

    assert action["action"] == "send_group_msg"
    assert s.adapter.status()["group_reply_answered"] == 1
    assert "（回复你说的「" in s.runs.last_send["text"]
    assert s.runs.last_send["text"].endswith("真的假的")


@pytest.mark.asyncio
async def test_at_all_does_not_wake_her(onebot_gateway) -> None:
    """@全体成员 多半是公告：只旁听，不开回合。"""

    s = onebot_gateway
    url = f"ws://127.0.0.1:{s.gateway.port}/onebot/ws"
    event = _group_event(
        message_id=331,
        message=[
            {"type": "at", "data": {"qq": "all"}},
            {"type": "text", "data": {"text": "今晚八点开会"}},
        ],
    )
    async with connect(url, additional_headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
        await ws.send(json.dumps(event, ensure_ascii=False))
        await asyncio.sleep(0.6)
        status = s.adapter.status()

    assert not s.model.calls
    assert status["group_unmentioned"] == 1
    assert status["group_lines_observed"] == 1

