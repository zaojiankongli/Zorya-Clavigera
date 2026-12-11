# OneBot v11 的事件/动作形状（SnowLuma 接入）。
#
# QQ 原生会话由 SnowLuma 转成 OneBot v11；Core 只认这一层的 JSON，不再
# 自己实现 QQ 协议。纯函数模块：无网络、无状态，脏事件一律返回 None
# （一条坏事件不该掀翻接收循环）。
#
# 一手依据：SnowLuma 的 onebot.json 用 messageFormat="array"，所以入站
# message 段优先按数组解析；字符串形态按纯文本兼容。动作沿用 OneBot v11
# 的 send_private_msg / send_group_msg，echo 用来关联 API 响应。

from __future__ import annotations

import base64
import binascii
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

from sora.gateway.config import MAX_ASSET_BYTES, MAX_ATTACHMENTS, MAX_TEXT_CHARS

#: 与 media_fetch 的 URL 上限同一纪律：对端给的短链不该无限长。
MAX_ONEBOT_URL_CHARS = 2048

#: base64:// 段解码后的字节上限，与对象仓上传口同一个数。
MAX_INLINE_IMAGE_BYTES = MAX_ASSET_BYTES

#: 段类型到写入对象仓时所用标注的映射。子类型写 OneBot 来源，编码格式由后续识别能力判定。
MEDIA_SEGMENT_MEDIA_TYPE: dict[str, str] = {
    "record": "audio/onebot",
    "video": "video/onebot",
    "file": "application/octet-stream",
}


@dataclass(frozen=True, slots=True)
class OneBotInbound:
    """一条已经过了形状校验的 OneBot 私聊/群聊消息。"""

    sender_id: str
    conversation_key: str
    message_id: str
    text: str
    image_urls: tuple[str, ...]
    #: 图片段里没有下载地址的 file/file_id，交给 get_image 动作补取。
    pending_image_files: tuple[str, ...]
    #: base64:// 段直接解码出的字节，不需要下载门或动作回包。
    inline_image_bytes: tuple[bytes, ...]
    #: 语音段里没有下载地址的 file/file_id，交给 get_record 转码。
    pending_record_files: tuple[str, ...]
    #: (URL, media_type)：语音/视频/文件段的字节来源，编码格式未识别。
    media_sources: tuple[tuple[str, str], ...]
    kind: Literal["private", "group"]
    #: 群里这条消息是否 @ 到了 self_id（或 @全体）；私聊恒为真。
    at_self: bool
    #: 对方自己填的名字：群名片优先，其次昵称。观众识别用它回答「怎么称呼」。
    sender_name: str = ""
    #: 图片 URL 失效时可用于 get_image 重试的 (url, file_token) 关联。
    image_fallbacks: tuple[tuple[str, str], ...] = ()
    #: 这条消息引用（回复）的那条消息的 message_id；没有引用是空串。
    reply_to: str = ""
    #: 群里 @ 到的别人（不含她自己、不含全体）的 QQ 号，按出现顺序。正文里
    #: 对应的位置是「@<名字>」，段里没带名字时是「@<QQ号>」，由适配器换成名字。
    mentions: tuple[str, ...] = ()


def _decode_base64(raw: str) -> bytes | None:
    if not raw or len(raw) > MAX_INLINE_IMAGE_BYTES * 2:
        return None
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        return None
    if not data or len(data) > MAX_INLINE_IMAGE_BYTES:
        return None
    return data


def decode_inline_image(value: Any) -> bytes | None:
    """base64:// 段直接解码成字节；脏形状与超大段返回 None。"""

    if not isinstance(value, str) or not value.startswith("base64://"):
        return None
    return _decode_base64(value[len("base64://") :].strip())


def get_record_action(file: str, *, echo: str, out_format: str = "wav") -> dict[str, Any]:
    """按 SnowLuma 的动作目录，把语音段缓存标识转成标准格式并取回字节。"""

    return {
        "action": "get_record",
        "params": {"file": file, "out_format": out_format},
        "echo": echo,
    }


def record_audio_from_response(payload: Mapping[str, Any]) -> tuple[bytes, str] | None:
    """从 get_record 回包取转码后的音频字节与标注；脏形状返回 None。"""

    if not isinstance(payload, Mapping) or payload.get("retcode") != 0:
        return None
    if not str(payload.get("echo") or "").startswith(RECORD_ECHO_PREFIX):
        return None
    data = payload.get("data")
    if not isinstance(data, Mapping):
        return None
    out_format = str(data.get("out_format") or "")
    if out_format not in RECORD_OUT_FORMATS:
        return None
    audio = _decode_base64(str(data.get("base64") or ""))
    if audio is None:
        return None
    return audio, f"audio/{out_format}"


def _image_file_token(value: Any) -> str | None:
    """图片段里没有下载地址的 file/file_id，交给 get_image 补取。"""

    if not isinstance(value, str):
        return None
    token = value.strip()
    if not token or len(token) > MAX_ONEBOT_URL_CHARS:
        return None
    if token.startswith("base64://") or any(ord(c) < 32 for c in token):
        return None
    return token


def _id(value: Any) -> str | None:
    """把 OneBot 的 int/str id 收成受约束的字符串；形状不对返回 None。"""

    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        value = str(value)
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > 128 or any(ord(c) < 32 or ord(c) == 127 for c in text):
        return None
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return text


def _url(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    url = value.strip()
    # 与 media_fetch._parse_target 同一约束：公网 http 会在下载门被拒并
    # 计入 dropped_attachments，变成「收进来又静默丢掉」；本机明文 http
    # 留给同机部署的媒体代理/转存服务，按 loopback 主机名放行。
    if url.startswith("http://"):
        try:
            host = urlsplit(url).hostname
        except ValueError:
            return None
        if host not in {"127.0.0.1", "localhost", "::1"}:
            return None
    elif not url.startswith("https://"):
        return None
    if len(url) > MAX_ONEBOT_URL_CHARS or "\x00" in url or any(ord(c) < 32 for c in url):
        return None
    try:
        url.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return url


def parse_message_event(
    payload: Mapping[str, Any], *, known_self_id: str | None = None
) -> OneBotInbound | None:
    """post_type=message 的私聊/群聊事件 → OneBotInbound。

    - message 是数组时按段解析：text 顺序拼接，image 收 URL / base64 字节 /
      待查缓存键，record 收 URL 或待转码缓存键，video/file 收 URL；
      两类来源合计最多 MAX_ATTACHMENTS 条；其它段（at/face/reply…）忽略，不抛。
    - message 是字符串时按纯文本处理（兼容 string 格式的实现）。
    - 空文本且没有图片 → None：与 IncomingMessage 的 content_required
      同一语义，不给对端编一句话。
    - 文本超长按 MAX_TEXT_CHARS 截断：宁可少一截，也不让整条消息在
      ValidationError 处消失。
    """

    if not isinstance(payload, Mapping):
        return None
    if payload.get("post_type") != "message":
        return None
    kind = payload.get("message_type")
    if kind not in {"private", "group"}:
        return None
    sender_raw = payload.get("sender")
    sender_value = payload.get("user_id")
    if sender_value is None and isinstance(sender_raw, Mapping):
        sender_value = sender_raw.get("user_id")
    sender = _id(sender_value)
    message_id = _id(payload.get("message_id"))
    if sender is None or message_id is None:
        return None
    if kind == "group":
        group_id = _id(payload.get("group_id"))
        if group_id is None:
            return None
        conversation_key = group_id
    else:
        conversation_key = sender

    # 群消息里 @ 到机器人是「有人在跟她说话」的信号。self_id 可以由调用方
    # 从同一条连接上先前见过的事件带入：偶发事件缺少这个字段时仍能判定
    # at 指向谁；两者都没有时保守地按未命中处理。
    self_id = _id(payload.get("self_id")) or known_self_id
    at_self = kind == "private"
    raw = payload.get("message")
    parts: list[str] = []
    images: list[str] = []
    media: list[tuple[str, str]] = []
    pending: list[str] = []
    pending_records: list[str] = []
    inline: list[bytes] = []
    fallbacks: list[tuple[str, str]] = []
    reply_to = ""
    mentions: list[str] = []
    if isinstance(raw, str):
        parts.append(raw)
    elif isinstance(raw, list):
        for segment in raw[: MAX_ATTACHMENTS * 4]:
            if not isinstance(segment, Mapping):
                continue
            seg_type = segment.get("type")
            data = segment.get("data")
            if seg_type in {"json", "xml", "share"}:
                card_url = _share_card_url(
                    data if isinstance(data, Mapping) else {"data": data}
                )
                if card_url is None and isinstance(data, Mapping):
                    raw_url = data.get("url")
                    if isinstance(raw_url, str) and (
                        "bilibili.com" in raw_url or "b23.tv" in raw_url
                    ):
                        card_url = raw_url
                if card_url is not None:
                    parts.append(card_url)
                continue
            if not isinstance(data, Mapping):
                continue
            if seg_type == "text":
                value = data.get("text")
                if isinstance(value, str):
                    parts.append(value)
            elif seg_type == "image":
                raw_url = data.get("url")
                raw_file = data.get("file")
                budget = (
                    len(images) + len(media) + len(pending)
                    + len(inline) + len(pending_records)
                )
                if budget >= MAX_ATTACHMENTS:
                    continue
                inline_data = decode_inline_image(raw_file) or decode_inline_image(raw_url)
                if inline_data is not None:
                    inline.append(inline_data)
                    continue
                url = _url(raw_url) or _url(raw_file)
                file_str = raw_file if isinstance(raw_file, str) else None
                file_token = (
                    _image_file_token(file_str)
                    if file_str and not file_str.startswith(("http://", "https://"))
                    else None
                )
                if url is not None:
                    images.append(url)
                    if file_token is not None:
                        fallbacks.append((url, file_token))
                else:
                    if file_token is not None:
                        pending.append(file_token)
            elif seg_type in MEDIA_SEGMENT_MEDIA_TYPE:
                seg_raw = data.get("url") or data.get("file")
                budget = (
                    len(images) + len(media) + len(pending)
                    + len(inline) + len(pending_records)
                )
                if budget >= MAX_ATTACHMENTS:
                    continue
                url = _url(seg_raw)
                if url is not None:
                    media.append((url, MEDIA_SEGMENT_MEDIA_TYPE[seg_type]))
                elif seg_type == "record":
                    token = _image_file_token(seg_raw)
                    if token is not None:
                        pending_records.append(token)
            elif seg_type == "reply":
                # 引用：只记被引用消息的 id，原文由适配器从见过的消息里找。
                quoted = _id(data.get("id"))
                if quoted is not None and not reply_to:
                    reply_to = quoted
            elif seg_type == "face":
                parts.append("[表情]")
            elif seg_type == "mface":
                summary = data.get("summary")
                label = summary.strip() if isinstance(summary, str) else ""
                parts.append(label if label and len(label) <= 20 else "[表情]")
            elif seg_type == "at" and kind == "group" and self_id is not None:
                target = _id(data.get("qq"))
                if target is None:
                    continue
                if target == self_id:
                    at_self = True
                elif target.lower() == "all":
                    # @全体成员多半是群公告：人不会每条公告都回一句，她也不。
                    parts.append("@全体成员 ")
                else:
                    # @ 别人要留在正文里，否则「@小红 你看这个」只剩「你看这个」，
                    # 她会以为是在跟她说。
                    name = data.get("name")
                    label = name.strip()[:32] if isinstance(name, str) else ""
                    parts.append(f"@{label or target} ")
                    mentions.append(target)
            # 其它段忽略：OneBot 的段类型很多，逐个支持会变成第二套协议实现。
    else:
        return None
    text = "".join(parts).strip()[:MAX_TEXT_CHARS]
    if (
        not text and not images and not media
        and not pending and not pending_records and not inline
    ):
        return None
    return OneBotInbound(
        sender_id=sender,
        conversation_key=conversation_key,
        message_id=message_id,
        text=text,
        image_urls=tuple(images),
        pending_image_files=tuple(pending),
        inline_image_bytes=tuple(inline),
        pending_record_files=tuple(pending_records),
        media_sources=tuple(media),
        kind=kind,
        at_self=at_self,
        sender_name=_sender_name(sender_raw, kind),
        image_fallbacks=tuple(fallbacks),
        reply_to=reply_to,
        mentions=tuple(mentions),
    )


def _share_card_url(data: Mapping[str, Any]) -> str | None:
    """从 QQ 分享卡片里取出 B 站视频链接。

    卡片放在 ``json`` 或 ``xml`` 段的 ``data`` 字段里；只认 B 站域名，
    其它卡片不改变消息形状。
    """

    try:
        raw = json.dumps(data, ensure_ascii=False)
        raw = raw.replace("\\\\/", "/").replace("\\/", "/")
    except (TypeError, ValueError):
        return None
    for match in re.findall(r"https?://[^\s\"'<>\\\\]+", raw):
        if "bilibili.com" in match or "b23.tv" in match:
            return match[:MAX_ONEBOT_URL_CHARS]
    return None


def _sender_name(sender_raw: Any, kind: str) -> str:
    """对方自己填的名字。群里名片优先于昵称；脏形状与缺席一律空串。

    长度与空白的归一由观众登记表做（它有自己的上限），这里只认形状。
    """

    if not isinstance(sender_raw, Mapping):
        return ""
    keys = ("card", "nickname") if kind == "group" else ("nickname",)
    for key in keys:
        value = sender_raw.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def is_api_response(payload: Mapping[str, Any]) -> bool:
    """OneBot API 的回包（带 retcode/echo）不是入站事件。"""

    return (
        isinstance(payload, Mapping)
        and "post_type" not in payload
        and ("retcode" in payload or "echo" in payload)
    )


LOGIN_ECHO_PREFIX = "sora-login-"
#: get_image 动作的回包用这个前缀识别，避免与其它 API 回包串在一起。
IMAGE_ECHO_PREFIX = "sora-image-"
#: get_record 的转码回包用这个前缀识别。
RECORD_ECHO_PREFIX = "sora-record-"
RECORD_OUT_FORMATS = frozenset(
    {"mp3", "amr", "wma", "m4a", "spx", "ogg", "wav", "flac"}
)


def get_image_action(file: str, *, echo: str) -> dict[str, Any]:
    """按 SnowLuma 的动作目录，用图片段的 file 换当前下载地址。"""

    return {"action": "get_image", "params": {"file": file}, "echo": echo}


def image_url_from_response(payload: Mapping[str, Any]) -> str | None:
    """从 get_image 回包的 mediaInfoSchema 取下载地址；脏形状返回 None。"""

    if not isinstance(payload, Mapping) or payload.get("retcode") != 0:
        return None
    if not str(payload.get("echo") or "").startswith(IMAGE_ECHO_PREFIX):
        return None
    data = payload.get("data")
    if not isinstance(data, Mapping):
        return None
    # url 是 mediaInfoSchema 声明的下载地址，可能为空；file 在图片无地址时
    # 只是原文件标识。两者都按同一道 URL 形状校验，本地路径不读。
    return _url(data.get("url")) or _url(data.get("file"))


def login_info_action(*, echo: str) -> dict[str, Any]:
    """OneBot v11 标准动作：查询这条连接上登录的 QQ 号。"""

    return {"action": "get_login_info", "params": {}, "echo": echo}


def self_id_from_login_info(payload: Mapping[str, Any]) -> str | None:
    """从 get_login_info 回包里取 user_id；脏形状返回 None。"""

    if not isinstance(payload, Mapping):
        return None
    if payload.get("retcode") != 0 or not str(payload.get("echo") or "").startswith(
        LOGIN_ECHO_PREFIX
    ):
        return None
    data = payload.get("data")
    if not isinstance(data, Mapping):
        return None
    value = data.get("user_id")
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return None
    text = str(value)
    if not text or len(text) > 128 or any(ord(c) < 32 for c in text):
        return None
    return text


def _onebot_id(value: str) -> int | str:
    """OneBot v11 的 id 是整数；SnowLuma 的 QQ 号是数字，非数字保持字符串。"""

    try:
        return int(value)
    except ValueError:
        return value


def media_segment(media_type: str, data: bytes) -> dict[str, Any]:
    """媒体类型与字节 → OneBot 消息段。

    图片/音频走各自的段类型；其它类型走文件段。字节编码成 base64://
    放在 data.file 字段里，SnowLuma 的 message schema 接受这种形状。
    """

    if media_type.startswith("image"):
        seg_type = "image"
    elif media_type.startswith("audio"):
        seg_type = "record"
    else:
        seg_type = "file"
    encoded = "base64://" + base64.b64encode(data).decode("ascii")
    return {"type": seg_type, "data": {"file": encoded}}


def message_array(text: str, segments: list[dict]) -> list[dict]:
    """文本在前、媒体段在后：OneBot 的 message 数组顺序就是显示顺序。"""

    parts: list[dict] = []
    if text:
        parts.append({"type": "text", "data": {"text": text}})
    parts.extend(segments)
    return parts


def private_action(user_id: str, message: str | list, *, echo: str) -> dict[str, Any]:
    """给一个 QQ 号发消息；text 或带媒体段的数组都走这个构造点。"""

    return {
        "action": "send_private_msg",
        "params": {"user_id": _onebot_id(user_id), "message": message},
        "echo": echo,
    }


def group_action(group_id: str, message: str | list, *, echo: str) -> dict[str, Any]:
    """给一个 QQ 群发消息；text 或带媒体段的数组都走这个构造点。"""

    return {
        "action": "send_group_msg",
        "params": {"group_id": _onebot_id(group_id), "message": message},
        "echo": echo,
    }


def reply_action(
    inbound: OneBotInbound,
    text: str,
    *,
    echo: str,
    segments: list[dict] | None = None,
    quote_id: str | None = None,
) -> dict[str, Any]:
    """把 Core 的回复包成 OneBot 动作（带 echo 关联回包）。

    有媒体段或要引用对方那条消息时，message 是段数组（引用段在最前），
    都没有时保持纯文本。
    """

    message: str | list = text
    if segments or quote_id:
        message = message_array(text, list(segments or []))
        if quote_id:
            message = [{"type": "reply", "data": {"id": str(quote_id)}}, *message]
    if inbound.kind == "group":
        return group_action(inbound.conversation_key, message, echo=echo)
    return private_action(inbound.sender_id, message, echo=echo)


def decode(raw: str) -> Mapping[str, Any] | None:
    """坏 JSON 按脏数据处理，不抛到接收循环外。"""

    try:
        value = json.loads(raw)
    except (ValueError, TypeError):
        return None
    return value if isinstance(value, Mapping) else None
