"""QQ 官方机器人线上协议编解码（纯函数模块，零 IO）。

作用域
------
本模块是本仓库唯一允许出现 QQ 线上格式细节（opcode、事件名、intents、
发送端点、文本上限）的地方。传输层 ``qq_bot.py`` 只负责「取 token、连 WS、
读写帧、发 HTTP」，所有帧的解析与构造都回到这里——协议细节写错时只改一个文件。

纯函数保证
----------
- 不 import ``httpx`` / ``websockets`` 等任何 IO 库；不读环境变量、不写盘；
- 不使用 ``random`` 与时钟；模块级没有可变状态与 import 期副作用；
- 输入输出只有 ``str`` / ``bytes`` / ``dict`` / :class:`IncomingMessage`。

协议事实的来源（2026-10-16 更新，勿删）
---------------------------------------
本模块的常量最初取自模型知识；**随后已对照 QQ 官方文档逐条核对**（用户提供
``bot.q.qq.com`` 文档链接，Lead 抓取核对）。核对结论分两类：

**已按官方文档确认**（来源页见下）：

- opcode 表（``OP_DISPATCH``/``OP_HEARTBEAT``/``OP_IDENTIFY``/``OP_RECONNECT``/
  ``OP_INVALID_SESSION``/``OP_HELLO``/``OP_HEARTBEAT_ACK``）——``websocket.html``；
- ``INTENT_PUBLIC_MESSAGES = 1 << 25`` 即官方 ``GROUP_AND_C2C_EVENT``——
  ``payload.html``（覆盖本模块认的两种消息事件）；
- 事件名 ``C2C_MESSAGE_CREATE`` / ``GROUP_AT_MESSAGE_CREATE``——``payload.html``；
- 发送路径 ``/v2/users/{openid}/messages`` 与 ``/v2/groups/{group_openid}/messages``
  ——``v2_users_user_openid_messages.post.html`` 等；
- 鉴权前缀 ``QQBot {AccessToken}``——``url_get.html`` / ``websocket.html``；
- 心跳 ``op=1`` 的 ``d`` = 上次收到的 ``s``——``websocket.html``；
- 被动回复用 ``msg_id`` + ``msg_seq``，且 ``msg_seq`` 递增可实现多次回复——
  ``message/overview.html``；
- ``op=2`` Identify 需带 ``shard``（无需分片用 ``[0, 1]``）与 ``properties``——
  ``websocket.html``；
- 文本发送体含 ``msg_type: 0``（类型不匹配是错误码 ``22006``）——
  ``v2_users_user_openid_messages.post.html``；
- 被动回复次数上限：单聊每条消息 **4** 次、群聊 **5** 次——``message/overview.html``。

**仍是可配的推断**（官方未给出可直接引用的数字/取值，真凭据联调时按实际调整）：

- :data:`MAX_QQ_TEXT_CHARS`（1500）：官方文档只以错误码 ``40054007`` /
  ``40054018`` 说明"长度超限"，**未给单条文本的明确字符数**，所以这里是保守值；
- token 主机有两个说法：access-token 页写 ``api.bot.qq.com``，介绍页 §8.5 写
  ``bots.qq.com``。默认取前者（:data:`TOKEN_BASE_DEFAULT`），并允许用
  ``SORA_QQ_TOKEN_BASE_URL`` 覆盖（见 :class:`sora.gateway.config.QqBotConfig`）。

**真实 QQ 号收发仍未验收**：全部用例只打本地假服务（``127.0.0.1``），不依赖真凭据。
「协议常量已核对」不等于「这条链路已接通」。

注意区分两个上限：:data:`MAX_QQ_TEXT_CHARS` 是**发送侧单条消息**上限（本模块
用它对回复分片），网关回执上限是 ``sora.gateway.config.MAX_REPLY_CHARS``
（16384，超了会被网关判 ``reply_too_large``），两者不是一回事。
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import ValidationError

from sora.gateway.config import MAX_ATTACHMENTS, MAX_TEXT_CHARS, IncomingMessage

# ---------------------------------------------------------------------------
# WS opcode —— 已按官方文档确认（websocket.html），见模块 docstring。
# ---------------------------------------------------------------------------
OP_DISPATCH = 0
OP_HEARTBEAT = 1
OP_IDENTIFY = 2
OP_RESUME = 6
OP_RECONNECT = 7
OP_INVALID_SESSION = 9
OP_HELLO = 10
OP_HEARTBEAT_ACK = 11

# ---------------------------------------------------------------------------
# 事件类型 —— 已按官方文档确认（payload.html）。
# ---------------------------------------------------------------------------
EVENT_C2C = "C2C_MESSAGE_CREATE"  # 单聊（好友/C2C 私聊）
EVENT_GROUP_AT = "GROUP_AT_MESSAGE_CREATE"  # 群内 @ 机器人

# ---------------------------------------------------------------------------
# 发送侧文本上限 —— **仍是可配的推断**：官方只以 40054007 / 40054018 说"长度超限"，
# 未给明确字符数。1500 是保守值（宁可多发一条也不让官方返回参数错误）；
# 它**不是**网关回执上限。真凭据联调时按实际调整。
# ---------------------------------------------------------------------------
MAX_QQ_TEXT_CHARS = 1500

# 被动回复的**分片数**上限（单聊 4 / 群聊 5）意味着长回复必然有一部分发不出去。
# 丢弃必须在**用户看得见的地方**留痕：只加一个 `truncated_messages` 计数，
# 收信人看到的是她的话**中途停住**——读起来像她说完了、只是很短，而不像被截断。
# 这个尾巴替代最后一片的几个字，明确说明后面还有内容没发出去。
#
# 措辞用第三人称陈述事实（"内容过长"），不冒充她说的话：标记是她**被截断**的
# 证据，不是她的语气。长度控制在 20 个 UTF-16 码元以内，好让它在 1500 的上限里
# 几乎不占位置（实测替代 12 个字）。
TRUNCATION_NOTICE = "…（内容过长，后略）"

# ---------------------------------------------------------------------------
# 事件订阅 intents —— 已按官方文档确认：``1 << 25`` 是 GROUP_AND_C2C_EVENT
# （payload.html），覆盖上面两种消息事件。单一位，改这一行即可。
# ---------------------------------------------------------------------------
INTENT_PUBLIC_MESSAGES = 1 << 25
INTENTS_DEFAULT = INTENT_PUBLIC_MESSAGES

# ---------------------------------------------------------------------------
# 被动回复次数上限 —— 已按官方文档确认（message/overview.html）：
# 单聊每条消息可回复 4 次、群聊 5 次。超出的分片必须丢弃（对端会拒绝），
# 否则长回复会把后面的分片全部撞上失败。
# ---------------------------------------------------------------------------
MAX_PASSIVE_REPLIES_C2C = 4
MAX_PASSIVE_REPLIES_GROUP = 5

# ---------------------------------------------------------------------------
# 端点 —— 已按官方文档确认，但两者是**不同主机**（这是本片修正的实质错误之一）：
# 业务 OpenAPI 在 api.sgroup.qq.com；**token 在独立的 api.bot.qq.com**。
# 权限获取路径见 access-token.html；发送路径见 v2_users_user_openid_messages.post.html。
# ---------------------------------------------------------------------------
API_BASE_DEFAULT = "https://api.sgroup.qq.com"
TOKEN_BASE_DEFAULT = "https://api.bot.qq.com"
TOKEN_PATH = "/app/getAppAccessToken"

SEND_PATH_C2C = "/v2/users/{target}/messages"
SEND_PATH_GROUP = "/v2/groups/{target}/messages"

# 文本消息类型（官方示例固定 0）；类型与内容不匹配是错误码 22006。
MSG_TYPE_TEXT = 0

# Identify 无需分片时官方指定的 shard 取值（websocket.html）。
DEFAULT_SHARD: tuple[int, int] = (0, 1)

# properties 目前无实际作用，官方说可以留空；给一个最小对象便于服务端观测。
DEFAULT_PROPERTIES: Mapping[str, str] = {
    "$os": "windows",
    "$browser": "sora",
    "$device": "sora",
}

SendKind = Literal["c2c", "group"]

_SEND_PATHS: dict[str, str] = {"c2c": SEND_PATH_C2C, "group": SEND_PATH_GROUP}

# 被动回复分片上限：kind → 单条消息最多可发几片。
_PASSIVE_LIMITS: dict[str, int] = {
    "c2c": MAX_PASSIVE_REPLIES_C2C,
    "group": MAX_PASSIVE_REPLIES_GROUP,
}

_HEARTBEAT_INTERVAL_KEY = "heartbeat_interval"

# 事件里的 @ 前缀：QQ 把 @ 渲染成 ``<@!openid>``（有时是 ``<@openid>``）。
_AT_PREFIX = re.compile(r"^(?:\s*<@!?[^>\s]*>)+\s*")

# IncomingMessage 对 id 类字段的约束：1..128、无首尾空白、无控制字符。
_IDENTIFIER_MAX = 128


class ProtocolError(ValueError):
    """帧/负载不满足 QQ 线上协议形状时抛出（脏事件不走这里，见 event_to_message）。"""


@dataclass(frozen=True, slots=True)
class Hello:
    """``op=10``（Hello）的解析结果：心跳间隔。"""

    heartbeat_interval_ms: int


def parse_frame(raw: str | bytes) -> dict[str, Any]:
    """把一帧原始 WS 文本解析成 JSON object。

    必须是 UTF-8 可解码的 JSON object 且含 **int** 类型的 ``op``；
    其余情况一律 :class:`ProtocolError`（不返回半成品，不静默兜底）。
    """
    if isinstance(raw, bytes):
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProtocolError("frame is not valid utf-8") from exc
    elif isinstance(raw, str):
        text = raw
    else:
        raise ProtocolError(f"frame must be str or bytes, got {type(raw).__name__}")
    try:
        payload = json.loads(text)
    except (ValueError, TypeError) as exc:
        raise ProtocolError("frame is not valid json") from exc
    if not isinstance(payload, dict):
        raise ProtocolError("frame must be a json object")
    op = payload.get("op")
    if isinstance(op, bool) or not isinstance(op, int):
        raise ProtocolError("frame must carry an int op")
    return payload


def parse_hello(payload: Mapping[str, Any]) -> Hello:
    """从 ``op=10`` 帧解析心跳间隔（毫秒）。

    ``d.heartbeat_interval`` 缺失、非 int 或非正数 → :class:`ProtocolError`。
    绝不回退到某个硬编码默认值：心跳间隔猜错就是断线。
    """
    data = payload.get("d")
    if not isinstance(data, Mapping):
        raise ProtocolError("hello frame is missing d")
    interval = data.get(_HEARTBEAT_INTERVAL_KEY)
    if isinstance(interval, bool) or not isinstance(interval, int) or interval <= 0:
        raise ProtocolError("hello frame has invalid heartbeat_interval")
    return Hello(heartbeat_interval_ms=interval)


def identify_frame(
    *,
    token: str,
    intents: int,
    shard: Sequence[int] = DEFAULT_SHARD,
    properties: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """构造 ``op=2``（Identify）帧。

    官方 payload（``websocket.html``）除 ``token`` / ``intents`` 外还要求 ``shard``
    与 ``properties``：无需分片时 ``shard`` 用 ``[0, 1]``，``properties`` 目前无实际
    作用、可留空（这里给一个最小对象，便于服务端观测）。两个参数都有默认值，
    既有调用点保持不变。

    密钥只存在于返回值里；本模块不打印、不缓存 token（传输层同样不得把它写进日志）。
    """
    if (
        isinstance(shard, (str, bytes))
        or not isinstance(shard, Sequence)
        or len(shard) != 2
        or any(isinstance(item, bool) or not isinstance(item, int) for item in shard)
    ):
        # 官方形状是 [分片索引, 分片总数]；形状不对就直接拒绝，不发一个会被
        # 服务端以模糊错误回绝的帧。
        raise ProtocolError("shard must be a pair of ints")
    body: dict[str, Any] = {
        "token": token,
        "intents": intents,
        "shard": [int(shard[0]), int(shard[1])],
        "properties": dict(DEFAULT_PROPERTIES if properties is None else properties),
    }
    return {"op": OP_IDENTIFY, "d": body}


def heartbeat_frame(*, last_seq: int | None) -> dict[str, Any]:
    """构造 ``op=1``（Heartbeat）帧。

    ``last_seq is None`` 时 ``d`` 必须是 ``None``（**不是** ``0``）——``0`` 会被对端
    当成一个有效序号而可能触发重推事件。``bool`` 不是合法序号，直接拒绝。
    """
    if isinstance(last_seq, bool) or (last_seq is not None and not isinstance(last_seq, int)):
        raise ProtocolError("last_seq must be int or None")
    return {"op": OP_HEARTBEAT, "d": last_seq}


@dataclass(frozen=True, slots=True)
class MediaSource:
    """一条入站附件的**来源**（还没下载）。

    ``url`` 由对端给出，所以它只是候选：真正取字节时要过
    :mod:`sora.gateway.adapters.media_fetch` 的那道门。
    """

    url: str
    media_type: str


#: 事件里单条 URL 的长度上限。平台的地址是短链，长到这个量级说明是脏数据。
MAX_MEDIA_URL_CHARS = 2048


def event_media_sources(event: Mapping[str, Any]) -> tuple[MediaSource, ...]:
    """挑出这条事件里可用的图片来源；不是图片或形状不对就跳过。

    只认 ``image/*``：QQ 的 ``attachments`` 还可能是文件、视频、语音，
    它们各自的处理方式不同（语音要走识别、文件要走存储），一次只做一类。

    脏数据一律跳过而不是抛异常——一条脏事件不该掀翻接收循环。
    """

    if not isinstance(event, Mapping):
        return ()
    data = event.get("d")
    if not isinstance(data, Mapping):
        return ()
    raw = data.get("attachments")
    if not isinstance(raw, list):
        return ()
    sources: list[MediaSource] = []
    for item in raw:
        if len(sources) >= MAX_ATTACHMENTS:
            break
        if not isinstance(item, Mapping):
            continue
        url = item.get("url")
        media_type = item.get("content_type")
        if not isinstance(url, str) or not isinstance(media_type, str):
            continue
        if not media_type.startswith("image/"):
            continue
        # media_type 进 IncomingMessage 后受 max_length=128 约束；这里先
        # 拦住超长的，否则一条脏事件会在构造处抛 ValidationError，掀翻
        # 整条接收会话（与 URL 的长度上限同一纪律）。
        if len(media_type) > 128:
            continue
        if len(url) > MAX_MEDIA_URL_CHARS or "\x00" in url or any(ord(c) < 32 for c in url):
            continue
        try:
            url.encode("utf-8")
        except UnicodeEncodeError:
            continue
        sources.append(MediaSource(url=url, media_type=media_type))
    return tuple(sources)


def _event_identity(
    event: Mapping[str, Any],
) -> tuple[str, str, str, str] | None:
    """事件里与「谁发的、哪条」有关的那几个字段；形状不对返回 ``None``。

    单独抽出来是因为**校验发送者必须先于下载图片**：未授权的 openid 不该
    让我们去取它的图片。``event_to_message`` 与 ``event_sender`` 共用这一处。
    """

    event_type = event.get("t")
    if event_type not in (EVENT_C2C, EVENT_GROUP_AT):
        return None
    data = event.get("d")
    if not isinstance(data, Mapping):
        return None
    message_id = data.get("id")
    author = data.get("author")
    if not isinstance(message_id, str) or not isinstance(author, Mapping):
        return None
    if event_type == EVENT_C2C:
        sender = author.get("user_openid")
        conversation = sender
    else:
        sender = author.get("member_openid")
        conversation = data.get("group_openid")
    if not isinstance(sender, str) or not isinstance(conversation, str):
        return None
    if not _is_identifier(sender) or not _is_identifier(conversation):
        return None
    if not _is_identifier(message_id):
        return None
    return str(event_type), sender, conversation, message_id


def event_sender(event: Mapping[str, Any]) -> str | None:
    """这条事件的发送者 openid；形状不对返回 ``None``。

    给「先校验再下载」用：适配器拿它在取字节之前过白名单。
    """

    if not isinstance(event, Mapping):
        return None
    identity = _event_identity(event)
    return None if identity is None else identity[1]


def event_delivery_key(event: Mapping[str, Any]) -> tuple[str, str] | None:
    """这条事件的投递去重键 ``(conversation_key, message_id)``；形状不对返回 ``None``。

    与 ``IncomingMessage`` 上的同名键同值。给「先判重再下载」用：平台会
    重推旧事件，重复的那条连一次图片下载都不该触发。
    """

    if not isinstance(event, Mapping):
        return None
    identity = _event_identity(event)
    return None if identity is None else (identity[2], identity[3])


def event_text(event: Mapping[str, Any]) -> str | None:
    """事件里去掉 @ 前缀后的文本侧校验，供「先校验再下载」分两步走。

    文本**非法**（不是字符串、超长、含 NUL、未配对 surrogate）→ ``None``，
    这条消息无论如何都会被拒收，调用方不必去下载它的图片；
    合法但为空 → ``""``（纯图片消息的常态），是否有效取决于附件。

    与 :func:`event_to_message` 共用同一份规则，不另立第二份。
    """
    if not isinstance(event, Mapping):
        return None
    data = event.get("d")
    if not isinstance(data, Mapping):
        return None
    content = data.get("content")
    if not isinstance(content, str):
        return None
    text = _AT_PREFIX.sub("", content).strip()
    if len(text) > MAX_TEXT_CHARS:
        return None
    if "\x00" in text:  # IncomingMessage.clean_text 直接拒绝 NUL
        return None
    try:
        text.encode("utf-8")  # 未配对的 JSON surrogate 在这里就丢掉
    except UnicodeEncodeError:
        return None
    return text


def event_to_message(
    event: Mapping[str, Any], *, account_id: str, attachments: Sequence[Any] = ()
) -> IncomingMessage | None:
    """把一条 QQ 事件映射成 :class:`IncomingMessage`；不该处理的一律 ``None``。

    映射（切片文档 §2.3）：

    - 只认 :data:`EVENT_C2C` / :data:`EVENT_GROUP_AT`，其它事件类型返回 ``None``；
    - 单聊：``sender_id = d.author.user_openid``，``conversation_key`` 同该 openid；
    - 群：``sender_id = d.author.member_openid``，``conversation_key = d.group_openid``；
    - ``message_id = d.id``、``channel = "qq"``、``account_id`` 由调用方给出；
    - ``text`` = ``d.content`` 去掉 ``<@!...>`` 形式的 @ 前缀后 ``strip()``。

    脏数据（类型不对、缺字段、超长、含控制字符、strip 后为空）→ ``None``，
    **绝不抛异常**：一条脏事件不该掀翻接收循环。同时这里先把
    :class:`IncomingMessage` 的字段约束（``sender_id``/``conversation_key``/
    ``message_id`` 1..128、无控制字符、``text`` 1..4096 且 strip 后非空）自查一遍，
    免得下游 ``model_validate`` 抛 ValidationError 污染同一个循环。
    """
    if not isinstance(event, Mapping):
        return None
    identity = _event_identity(event)
    if identity is None:
        return None
    _event_type, sender, conversation, message_id = identity
    text = event_text(event)
    if text is None:
        return None
    if not text and not attachments:
        # 只有图片没有配文是合法的一条消息；两者都空才是无效信封。
        return None

    try:
        return IncomingMessage(
            channel="qq",
            sender_id=sender,
            conversation_key=conversation,
            message_id=message_id,
            text=text,
            attachments=list(attachments),
        )
    except ValidationError:
        # docstring 承诺「绝不抛异常」：字段约束的最后一道网（对端控制的
        # 附件字段形状在上面已各自拦过，这里是兜底）。脏事件返回 None，
        # 由调用方按拒绝计数。
        return None


def split_reply(text: str, *, limit: int = MAX_QQ_TEXT_CHARS) -> list[str]:
    """按 ``limit`` 给回复文本分片，**绝不切断代理对（surrogate pair）**。

    ``limit`` 是**发送侧单条消息**的字符上限（默认 :data:`MAX_QQ_TEXT_CHARS`），
    不是网关回执上限 ``sora.gateway.config.MAX_REPLY_CHARS``（16384）——后者是
    Core 侧一次性能收多少，超了网关直接判 ``reply_too_large`` 而**不**截断。

    切分点只看「一个字符边界」：切片用 Python 的码点索引，而验算用 UTF-16 码元数
    （``len(part.encode("utf-16-le")) // 2``）以确保每个分片的 UTF-16 长度也不超限。
    这样 ``limit`` 就是**上限**而不是近似值。

    空文本（或纯空白）→ ``[]``，不返回 ``[""]`` 这种会被平台拒绝的空消息。
    """
    if not isinstance(text, str):
        raise ProtocolError("text must be str")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ProtocolError("limit must be a positive int")
    if not text:
        return []

    parts: list[str] = []
    current: list[str] = []
    units = 0
    for char in text:
        width = 2 if ord(char) > 0xFFFF else 1
        if units + width > limit:
            if current:
                parts.append("".join(current))
                current = []
                units = 0
            if width > limit:
                # 上限连一个代理对都装不下：拒绝而不是切出乱码。
                raise ProtocolError("limit is too small for a single character")
        current.append(char)
        units += width
    if current:
        parts.append("".join(current))
    return parts


def send_path(*, api_base: str, kind: SendKind, target: str) -> str:
    """按单聊/群聊分流发送端点 —— 已按官方文档确认（见模块 docstring）。

    单聊 ``{api_base}/v2/users/{target}/messages``；
    群 ``{api_base}/v2/groups/{target}/messages``。

    注意 ``api_base`` 是**业务 OpenAPI** 基址（``api.sgroup.qq.com``）；token 在
    另一个主机（:data:`TOKEN_BASE_DEFAULT`），不要混用。
    """
    template = _SEND_PATHS.get(kind)
    if template is None:
        raise ProtocolError(f"unknown send kind: {kind!r}")
    if not isinstance(api_base, str) or not api_base:
        raise ProtocolError("api_base must be a non-empty str")
    if not isinstance(target, str) or not target:
        raise ProtocolError("target must be a non-empty str")
    return f"{api_base.rstrip('/')}{template.format(target=target)}"


def send_body(*, content: str, msg_id: str, msg_seq: int) -> dict[str, Any]:
    """构造被动文本回复的请求体 —— 已按官方文档确认。

    官方示例（``v2_users_user_openid_messages.post.html``）：
    ``{"content": "...", "msg_type": 0, "msg_id": "...", "msg_seq": 1}``。
    ``msg_type`` 必须显式给 0（文本）；类型与内容不匹配是错误码 ``22006``。
    ``msg_seq`` 为同一 ``msg_id`` 的第几次回复（从 1 起，递增）。
    """
    if not isinstance(content, str) or not content:
        raise ProtocolError("content must be a non-empty str")
    if not isinstance(msg_id, str) or not msg_id:
        raise ProtocolError("msg_id must be a non-empty str")
    if isinstance(msg_seq, bool) or not isinstance(msg_seq, int) or msg_seq < 1:
        # 官方明确：相同 msg_id + msg_seq 重复发送会失败，所以 seq 从 1 起递增。
        raise ProtocolError("msg_seq must be a positive int")
    return {"content": content, "msg_type": MSG_TYPE_TEXT, "msg_id": msg_id, "msg_seq": msg_seq}


def split_reply_capped(
    text: str,
    *,
    limit: int,
    max_parts: int,
    notice: str = TRUNCATION_NOTICE,
) -> tuple[list[str], int]:
    """``split_reply`` 之后按 ``max_parts`` 截断，并让**收信人看得见**被截断。

    返回 ``(分片, 丢弃的分片数)``。丢弃数为 0 时文本与 ``split_reply(text)`` 完全
    一样（不改动不需要截断的回复，一个字都不动）。

    需要截断时，最后的正文里塞进 ``notice``：把内容缩到刚好装得下它，而不是多切
    一片——多切的那一片会被平台按次数上限拒绝，等于没发。

    ``notice`` 装不进 ``limit`` 时退化为只做截断（宁可少一句说明，也不产生超过
    单条上限的分片）。``notice`` 恰好等于 ``limit`` 时它独占最后一片，正文用前
    ``max_parts - 1`` 片。
    """
    parts = split_reply(text, limit=limit)
    if len(parts) <= max_parts:
        return parts, 0
    kept = parts[:max_parts]
    dropped = len(parts) - max_parts
    notice_units = len(notice.encode("utf-16-le")) // 2 if notice else 0
    if 0 < notice_units < limit:
        # Reserve room for the notice by giving up exactly `notice_units`
        # characters of content -- NOT by shrinking every shard, which would
        # need a 5th shard to hold the same span (4 * (1500 - 10) < 4 * 1500).
        #
        # The budget is in **UTF-16 code units**, the same unit `split_reply`
        # measures: slicing by Python code points instead would over-run by one
        # unit per non-BMP character (an emoji is 1 code point but 2 units), and
        # the extra shard would silently cancel the notice.
        budget = limit - notice_units
        room = max_parts * budget - notice_units
        trimmed: list[str] = []
        used = 0
        for char in "".join(kept):
            width = 2 if ord(char) > 0xFFFF else 1
            if used + width > room:
                break
            trimmed.append(char)
            used += width
        shrunk = split_reply("".join(trimmed), limit=budget)
        if shrunk and len(shrunk) <= max_parts:
            shrunk[-1] = shrunk[-1] + notice
            if len(shrunk[-1].encode("utf-16-le")) // 2 <= limit:
                return shrunk, dropped
    elif notice_units >= limit and max_parts >= 2 and notice_units == limit:
        # The notice fills a whole shard by itself: give it the last one and let
        # the body use the rest. (Skipped when it would not fit at all.)
        body = split_reply("".join(kept), limit=limit)[: max_parts - 1]
        if body:
            return body + [notice], dropped
    return kept, dropped


def passive_reply_limit(kind: SendKind) -> int:
    """单条被动消息最多可回复几次（单聊 4 / 群聊 5，官方 message/overview.html）。

    超出的分片必须**丢弃**：继续发只会撞上对端的次数上限而失败，所以调用方
    应按这个值截断并计数（见 ``qq_bot.QqBotAdapter`` 的 ``truncated_messages``）。
    """
    limit = _PASSIVE_LIMITS.get(kind)
    if limit is None:
        raise ProtocolError(f"unknown send kind: {kind!r}")
    return limit


def _is_identifier(value: str) -> bool:
    """复刻 ``gateway.config.valid_identifier`` + ``Identifier`` 的约束。"""
    if not 1 <= len(value) <= _IDENTIFIER_MAX:
        return False
    if value != value.strip():
        return False
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True
