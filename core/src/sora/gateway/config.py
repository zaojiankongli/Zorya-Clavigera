from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from sora.config import provider_env_file_settings
from sora.gateway.audience import empty_status
from sora.store.objects import OBJECT_KEY_RE

Channel = Literal["qq", "wechat", "custom", "onebot"]

#: 水群回合的来源标记：只影响记忆写入、提示词与关系副作用，不改会话历史。
GROUP_CHATTER_MARKER = "group-chatter"
#: 群里没叫到她、她也没接话的一句：只进群会话的历史，她下次被叫到时看得见前面
#: 在聊什么。不开回合、不写任何记忆，也不算主人说过话。
GROUP_OBSERVED_MARKER = "group-observed"
#: 群里叫到她（@、唤醒词、回复她的消息）的那一轮。
GROUP_TURN_MARKER = "group-turn"
#: 别人（不是主人）私聊她的那一轮。
PERSON_TURN_MARKER = "person-turn"
#: 这些来源的消息行不是主人说的：主人的作息、缺席、关系轮数都不读它们。
#: 主人自己的消息行 turn_origin 为 NULL。
NOT_OWNER_ORIGINS: frozenset[str] = frozenset(
    {GROUP_CHATTER_MARKER, GROUP_OBSERVED_MARKER, GROUP_TURN_MARKER, PERSON_TURN_MARKER}
)
Identifier = Annotated[str, Field(min_length=1, max_length=128)]
MAX_TEXT_CHARS = 4096
MAX_BODY_BYTES = 32768
MAX_REPLY_CHARS = 16384
#: 一段附件字节的上限（`POST /v1/assets`）。比消息体大得多：消息体是 JSON，
#: 附件是原始字节，两者不该共用一个数字。
MAX_ASSET_BYTES = 8 * 1024 * 1024
#: 一条入站消息最多带几个附件。字节不进请求体（只给对象仓引用），
#: 所以这个上限约束的是「一条消息能有几段内容」，不是带宽。
MAX_ATTACHMENTS = 4



def valid_identifier(value: str) -> str:
    if value != value.strip() or any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError("invalid identifier")
    value.encode("utf-8")
    return value


class Binding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    channel: Channel
    account_id: Identifier
    sender_id: Identifier

    _identifiers = field_validator("account_id", "sender_id")(valid_identifier)


class MessageKey(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    channel: Channel
    sender_id: Identifier
    conversation_key: Identifier
    message_id: Identifier

    _identifiers = field_validator("sender_id", "conversation_key", "message_id")(valid_identifier)


class Attachment(BaseModel):
    """入站消息链里的一段附件（AstrBot 借题 §2.2）。

    只带对象仓引用，不带字节：`asset_id` / `object_key` / `media_type` 与
    `messages.media_assets` 的条目同一形状。`alt` 是发送方给的一句话说明，
    模型读得懂，壳可以当占位文案。

    `object_key` 必须是对象仓键的完整形状（前缀 + 内容哈希）：这条引用由
    对端给出，形状不对的键拼出仓外路径，读取就成任意文件读取。
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    asset_id: Identifier
    object_key: Identifier
    media_type: Annotated[str, Field(min_length=1, max_length=128)]
    alt: Annotated[str, Field(max_length=200)] = ""

    @field_validator("object_key")
    @classmethod
    def _full_object_key(cls, value: str) -> str:
        # pydantic 的 pattern 是 search 语义：`../x#sha256:<64hex>` 也能带出
        # 合法子串混过校验。键必须是完整形状，用 fullmatch 锚住。
        if not OBJECT_KEY_RE.fullmatch(value):
            raise ValueError("object_key is not an object-store key")
        return value


class IncomingMessage(MessageKey):
    #: 文本可以为空——**仅当**带附件时：只有图片没有配文是常见的一条消息，
    #: 此时往内容里塞一句「（图片）」等于替对方说话。空文本 + 有附件由
    #: `content_required` 放行；两者都空仍是无效信封。
    text: Annotated[str, Field(max_length=MAX_TEXT_CHARS)] = ""
    #: 群聊里这条消息的发送者显示名，用来在提示词与历史里区分不同成员。
    speaker_name: Annotated[str, Field(max_length=64)] = ""
    #: 入站消息链（AstrBot 借题 §2.2）：一段文本 + 0..N 个附件。
    #: 附件只带**引用**，字节由 Core 从对象仓取——与 `messages.media_assets`
    #: 同一形状，所以下游不需要第二套多模态表达。空列表是常态（纯文本消息）。
    attachments: list[Attachment] = Field(default_factory=list)

    @field_validator("text")
    @classmethod
    def clean_text(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("invalid text")
        # Reject unpaired JSON surrogates before hashing or SQLite storage.
        value.encode("utf-8")
        return value

    @field_validator("attachments")
    @classmethod
    def bounded_attachments(cls, value: list[Attachment]) -> list[Attachment]:
        if len(value) > MAX_ATTACHMENTS:
            raise ValueError("too many attachments")
        kinds = [item.asset_id for item in value]
        if len(set(kinds)) != len(kinds):
            raise ValueError("duplicate attachment")
        return value

    @model_validator(mode="after")
    def content_required(self) -> IncomingMessage:
        if not self.text.strip() and not self.attachments:
            raise ValueError("invalid text")
        return self

    @property
    def modality(self) -> str:
        """这条入站消息怎么到达 Core：按附件类型取 `messages.modality` 的词。

        图片附件 → image，音频附件 → voice，纯文本与未识别的媒体 → text。
        只按媒体类型前缀判定，编码格式与转写结果由后续能力补上。
        """

        if not self.attachments:
            return "text"
        prefixes = set()
        for asset in self.attachments:
            prefixes.add(str(asset.media_type or "").split("/", 1)[0])
        if "audio" in prefixes:
            return "voice"
        if "image" in prefixes:
            return "image"
        return "text"


@dataclass(frozen=True)
class GatewayConfig:
    enabled: bool = False
    token: str = field(default="", repr=False)
    bindings: tuple[Binding, ...] = ()
    port: int = 18791
    timeout_s: float = 60.0
    response_wait_s: float = 30.0
    max_inflight: int = 8
    error: str | None = None

    @classmethod
    def from_env(
        cls, *, shell_token: str, environ: Mapping[str, str] | None = None
    ) -> GatewayConfig:
        env = os.environ if environ is None else environ
        flag = env.get("SORA_GATEWAY_ENABLED", "0")
        if flag == "0":
            return cls()
        if flag != "1":
            return cls(error="invalid_enabled")
        token = env.get("SORA_GATEWAY_TOKEN", "")
        if not re.fullmatch(r"[A-Za-z0-9._~+/=-]{32,256}", token):
            return cls(enabled=True, error="invalid_token")
        if token == shell_token:
            return cls(enabled=True, error="shared_shell_token")
        try:
            raw = json.loads(env.get("SORA_GATEWAY_ALLOWLIST", "[]"))
            if not isinstance(raw, list) or not 1 <= len(raw) <= 64:
                raise ValueError("invalid allowlist")
            bindings = tuple(Binding.model_validate(item) for item in raw)
            if any("*" in (b.account_id, b.sender_id) for b in bindings):
                raise ValueError("wildcards not supported")
            if len(set(bindings)) != len(bindings):
                raise ValueError("duplicate binding")
        except (ValueError, TypeError, ValidationError):
            return cls(enabled=True, error="invalid_allowlist")
        try:
            port = int(env.get("SORA_GATEWAY_PORT", "18791"))
            timeout = int(env.get("SORA_GATEWAY_TIMEOUT_S", "60"))
            if not 0 <= port <= 65535 or not 1 <= timeout <= 120:
                raise ValueError("invalid limits")
        except ValueError:
            return cls(enabled=True, bindings=bindings, error="invalid_limits")
        return cls(
            enabled=True,
            token=token,
            bindings=bindings,
            port=port,
            timeout_s=float(timeout),
            response_wait_s=min(30.0, float(timeout) + 1.0),
        )

    def allows(self, key: MessageKey, account_id: str) -> bool:
        return any(
            b.channel == key.channel and b.account_id == account_id and b.sender_id == key.sender_id
            for b in self.bindings
        )


_TRUTHY_VALUES = {"1", "true", "yes", "on"}
#: 默认打开的开关认的「关」拼写，与 sora.provider_env.SWITCH_FALSY_VALUES 同一份。
_FALSY_VALUES = {"0", "false", "no", "off"}


def _qq_valid_text(value: str, *, limit: int) -> bool:
    """Credentials/identifiers: printable, trimmed, bounded, utf-8 encodable."""
    if not value or len(value) > limit or value != value.strip():
        return False
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True



@dataclass(frozen=True)
class OneBotConfig:
    """SnowLuma / OneBot v11 反向 WebSocket 通道的设置。

    QQ 协议实现交给 SnowLuma：Core 只在网关上监听 ``/onebot/ws``，由
    SnowLuma 的 wsClient 主动连进来。默认关（``SORA_ONEBOT_ENABLED``
    明确打开才监听）；显式启用却没有 token 是**可见错误**，不是半接通。
    token 不进 repr、不进 URL、不进状态读数。
    """

    enabled: bool = False
    token: str = field(default="", repr=False)
    account_id: str = "onebot"
    #: 空表示接受这条已鉴权连接上的所有发送者；连接本身由 token 把关。
    allowed_senders: tuple[str, ...] = ()
    #: 主人的 QQ 号。只有这些号的私聊算「跟主人说话」：写主人的记忆、用主人的
    #: 称呼、收主动开口。别人私聊她走 ``person:onebot:<QQ号>`` 作用域，当普通
    #: 朋友单独记忆。空表示没配置：为了不改变已有部署，所有私聊仍按主人处理，
    #: 读数里 ``owner_configured`` 为假，设置页提示去填。
    owner_ids: tuple[str, ...] = ()
    #: 群聊总开关：关掉后群里任何消息（含 @ 她）都不进入对话；默认开。
    group_enabled: bool = True
    #: 群聊白名单：非空时只处理这些群号，其余群的任何事件都不进入 Core。
    group_allowlist: tuple[str, ...] = ()
    #: 群里没 @ 到她（self_id）的事件只计数、不进 Core；默认开。
    group_require_at: bool = True
    #: 她主动开口时把那句话发给最近一次私聊的 QQ 号；默认关。
    proactive: bool = False
    #: 非空时同一句主动消息额外发到这个 QQ 群；空表示只发私聊。
    proactive_group_id: str = ""
    #: 群里没 @ 到她时，累计够若干条她才插一句（随聊天频率自适应）；默认关。
    group_chatter: bool = False
    #: 水群活跃度档位：quiet / normal / active，映射到冷却、密度与触发条数。
    group_chatter_level: str = "normal"
    #: 每群累计消息数的触发阈值范围：每次插完在 [min,max] 里随机下一个阈值。
    group_chatter_min_messages: int = 6
    group_chatter_max_messages: int = 14
    #: 同群两次插话的最小时间间隔（秒），防止高频群刷屏。
    group_chatter_min_gap_s: float = 20.0
    #: 群里喊到这些词（默认她的名字）就算叫她，立即回应、不受水群节流。
    group_wake_words: tuple[str, ...] = ("早空",)
    error: str | None = None

    @property
    def configured(self) -> bool:
        return bool(self.enabled or self.error)

    @property
    def listening(self) -> bool:
        """只有凭据完整的启用态才打开 WS 监听。"""

        return self.enabled and self.error is None and bool(self.token)

    @classmethod
    def from_env(cls, *, environ: Mapping[str, str] | None = None) -> OneBotConfig:
        env = os.environ if environ is None else environ
        file_settings = provider_env_file_settings()

        def pick(name: str) -> str:
            return (env.get(name, "") or file_settings.get(name, "")).strip()

        # 开关认同一组 truthy 拼写，不各读一套。
        enabled = pick("SORA_ONEBOT_ENABLED").lower() in _TRUTHY_VALUES
        if not enabled:
            return cls()
        token = pick("SORA_ONEBOT_TOKEN")
        if not token or not _qq_valid_text(token, limit=256):
            return cls(enabled=True, error="invalid_token")
        account_id = pick("SORA_ONEBOT_ACCOUNT_ID") or "onebot"
        if not _qq_valid_text(account_id, limit=128):
            return cls(enabled=True, error="invalid_account_id")
        senders = tuple(
            part.strip()
            for part in pick("SORA_ONEBOT_ALLOWED_SENDERS").split(",")
            if part.strip()
        )
        for sender in senders:
            if not _qq_valid_text(sender, limit=128):
                return cls(enabled=True, error="invalid_allowlist")
        owners = tuple(
            part.strip()
            for part in pick("SORA_ONEBOT_OWNER_ID").split(",")
            if part.strip()
        )
        for owner in owners:
            # 写错的主人号不能静默变成「没配置」：那会把所有私聊都当主人。
            if not owner.isdigit() or not _qq_valid_text(owner, limit=128):
                return cls(enabled=True, error="invalid_owner_id")
        # 默认开的开关只有落到显式假值才关：漏键、空串、写错的拼写都保持默认。
        # 反过来判（不在 truthy 集合即关）会把一个错字读成「关掉这道过滤」，群里的
        # 每一条消息都进入对话、进台账，而用户在设置页看到的仍是「开」。
        group_raw = pick("SORA_ONEBOT_GROUP_ENABLED")
        group_enabled = group_raw.lower() not in _FALSY_VALUES
        allow_raw = os.environ.get(
            "SORA_ONEBOT_GROUP_ALLOWLIST", ""
        ) or pick("SORA_ONEBOT_GROUP_ALLOWLIST")
        allowlist = tuple(
            part.strip() for part in allow_raw.split(",") if part.strip()
        )
        for group_id in allowlist:
            if not group_id.isdigit():
                return cls(enabled=True, error="invalid_group_allowlist")
        at_raw = pick("SORA_ONEBOT_GROUP_REQUIRE_AT")
        group_require_at = at_raw.lower() not in _FALSY_VALUES
        chatter = pick("SORA_ONEBOT_GROUP_CHATTER").lower() in _TRUTHY_VALUES
        level_raw = pick("SORA_ONEBOT_GROUP_CHATTER_LEVEL").lower()
        chatter_level = (
            level_raw if level_raw in {"quiet", "normal", "active"} else "normal"
        )

        def _pos_float(name: str, default: float) -> float:
            raw = pick(name)
            try:
                value = float(raw) if raw else default
            except ValueError:
                return default
            return value if value > 0 else default

        def _pos_int(name: str, default: int) -> int:
            raw = pick(name)
            try:
                value = int(raw) if raw else default
            except ValueError:
                return default
            return value if value > 0 else default

        chatter_min_msgs = _pos_int("SORA_ONEBOT_GROUP_CHATTER_MIN_MESSAGES", 6)
        chatter_max_msgs = _pos_int("SORA_ONEBOT_GROUP_CHATTER_MAX_MESSAGES", 14)
        if chatter_max_msgs < chatter_min_msgs:
            chatter_max_msgs = chatter_min_msgs
        chatter_min_gap = _pos_float("SORA_ONEBOT_GROUP_CHATTER_MIN_GAP_S", 20.0)
        wake_raw = pick("SORA_ONEBOT_GROUP_WAKE_WORDS")
        wake_words = (
            tuple(part.strip() for part in wake_raw.split(",") if part.strip())
            if wake_raw
            else ("早空",)
        )
        proactive = pick("SORA_ONEBOT_PROACTIVE").lower() in _TRUTHY_VALUES
        group_id = pick("SORA_ONEBOT_PROACTIVE_GROUP_ID")
        if group_id and (not group_id.isdigit() or not _qq_valid_text(group_id, limit=128)):
            # 显式填了群号却写错：给出可见错误，不静默忽略。
            return cls(enabled=True, error="invalid_proactive_group")
        return cls(
            enabled=True,
            token=token,
            account_id=account_id,
            allowed_senders=senders,
            owner_ids=owners,
            group_enabled=group_enabled,
            group_allowlist=allowlist,
            group_require_at=group_require_at,
            group_chatter=chatter,
            group_chatter_level=chatter_level,
            group_chatter_min_messages=chatter_min_msgs,
            group_chatter_max_messages=chatter_max_msgs,
            group_chatter_min_gap_s=chatter_min_gap,
            group_wake_words=wake_words,
            proactive=proactive,
            proactive_group_id=group_id,
        )


def disabled_status() -> dict:
    return {
        "enabled": False,
        "state": "disabled",
        "platforms": [],
        "binding_count": 0,
        "endpoint": None,
        "inflight": 0,
        "max_inflight": 8,
        "max_text_chars": MAX_TEXT_CHARS,
        "timeout_s": 60.0,
        "error": None,
        "native_adapters": [],
        "adapters": {},
        # 与 LocalChannelGateway.status() 的同一节：一个从没收到过观众消息的
        # 网关和一个空池子，键必须一样，读的人不必分辨拿到的是哪一个。
        "audience": empty_status(),
    }
