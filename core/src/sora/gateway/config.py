from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Annotated, Literal
from urllib.parse import urlsplit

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

# QQ official-bot API bases. Note there are **two different hosts** (confirmed
# against the official docs): business OpenAPI calls (send a message, open the
# gateway) go to ``api.sgroup.qq.com`` (sandbox: ``sandbox.api.sgroup.qq.com``),
# while the access-token call goes to the separate ``api.bot.qq.com``. Mixing
# them up is what sent the token request to the wrong host. Both are overridable
# (``SORA_QQ_API_BASE`` / ``SORA_QQ_TOKEN_BASE_URL``); ``qq_protocol`` keeps the
# same defaults for the pure-protocol side and ``tests/test_qq_adapter.py``
# asserts the two never drift.
QQ_API_BASE_DEFAULT = "https://api.sgroup.qq.com"
QQ_API_BASE_SANDBOX = "https://sandbox.api.sgroup.qq.com"
# access-token.html says api.bot.qq.com; the intro page §8.5 says bots.qq.com.
# The docs disagree, so this stays overridable and the default follows the page
# dedicated to the token endpoint.
QQ_TOKEN_BASE_DEFAULT = "https://api.bot.qq.com"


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


_QQ_SANDBOX_TRUTHY = {"1", "true", "yes", "on"}
#: 默认打开的开关认的「关」拼写，与 sora.provider_env.SWITCH_FALSY_VALUES 同一份。
_QQ_SANDBOX_FALSY = {"0", "false", "no", "off"}
_QQ_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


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


def _qq_valid_api_base(value: str) -> bool:
    """HTTPS anywhere; plain HTTP only against loopback (the fake test server).

    A plaintext ``http://`` base pointing at a real host would put the bearer
    token of every outbound send on the wire, so it is rejected at config time
    rather than discovered later. Loopback stays allowed because the whole
    integration suite runs against ``127.0.0.1`` and never touches QQ.

    ``urlsplit`` itself raises ``ValueError`` on a malformed bracketed netloc
    (``http://[::1].evil.com``, ``http://[]``, an unterminated ``[``). That must
    be a *rejection*, not an exception: this runs during Core startup, so an
    escaping error here would abort the process instead of reporting
    ``invalid_api_base`` and leaving the adapter disabled -- the exact opposite
    of the fail-closed contract above. The ``try`` therefore wraps the parse,
    not just the ``.hostname`` read.
    """
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        return False
    if parts.scheme == "https":
        return True
    try:
        host = (parts.hostname or "").lower()
    except ValueError:
        return False
    return host in _QQ_LOOPBACK_HOSTS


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
    #: 群里没 @ 到她（self_id）的事件只计数、不进 Core；默认开。
    group_require_at: bool = True
    #: 她主动开口时把那句话发给最近一次私聊的 QQ 号；默认关。
    proactive: bool = False
    #: 非空时同一句主动消息额外发到这个 QQ 群；空表示只发私聊。
    proactive_group_id: str = ""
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

        # 与 SORA_QQ_SANDBOX 同一个 truthy 集合，两个通道开关不会各读一套拼写。
        enabled = pick("SORA_ONEBOT_ENABLED").lower() in _QQ_SANDBOX_TRUTHY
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
        # 默认开的开关只有落到显式假值才关：漏键、空串、写错的拼写都保持默认。
        # 反过来判（不在 truthy 集合即关）会把一个错字读成「关掉这道过滤」，群里的
        # 每一条消息都进入对话、进台账，而用户在设置页看到的仍是「开」。
        at_raw = pick("SORA_ONEBOT_GROUP_REQUIRE_AT")
        group_require_at = at_raw.lower() not in _QQ_SANDBOX_FALSY
        proactive = pick("SORA_ONEBOT_PROACTIVE").lower() in _QQ_SANDBOX_TRUTHY
        group_id = pick("SORA_ONEBOT_PROACTIVE_GROUP_ID")
        if group_id and (not group_id.isdigit() or not _qq_valid_text(group_id, limit=128)):
            # 显式填了群号却写错：给出可见错误，不静默忽略。
            return cls(enabled=True, error="invalid_proactive_group")
        return cls(
            enabled=True,
            token=token,
            account_id=account_id,
            allowed_senders=senders,
            group_require_at=group_require_at,
            proactive=proactive,
            proactive_group_id=group_id,
        )
@dataclass(frozen=True)
class QqBotConfig:
    """QQ official-bot adapter settings. **Credentials absent means disabled.**

    Fail-closed by construction, like ``GatewayConfig``: no credentials and no
    outbound connection is ever opened, and ``native_adapters`` never lists
    ``qq``. A *partially* configured or malformed credential set is reported as
    ``error`` instead of quietly connecting -- an honest "not working" beats a
    half-connected adapter.

    ``app_secret`` and ``app_id`` are excluded from ``repr`` so a traceback or a
    debug log cannot carry them; nothing here is ever placed in a status
    payload (the adapter status reports counts, never values).
    """

    enabled: bool = False
    app_id: str = field(default="", repr=False)
    app_secret: str = field(default="", repr=False)
    api_base: str = QQ_API_BASE_DEFAULT
    # The access-token endpoint lives on its own host (access-token.html);
    # keeping it a separate field is what stops it being sent to ``api_base``.
    token_base: str = QQ_TOKEN_BASE_DEFAULT
    sandbox: bool = False
    # QQ openids allowed into Core. Empty means "authorize nobody"; the adapter
    # then does **not** connect at all (see ``from_env``) -- unless ``pairing``
    # opens the one-time discovery window below.
    allowed_senders: tuple[str, ...] = ()
    # One-time openid discovery window (opt-in, default off). Only ever true
    # together with an EMPTY ``allowed_senders``: with a list configured the
    # flag is ignored, so it can never become "anyone may come in".
    #
    # Why it exists: the user's own openid is only learnable from their first
    # message, and the strict adapter refused to connect without a list -- so
    # there was no way to ever receive that first message. While the window is
    # open the adapter connects, unknown senders are recorded as *candidates*
    # and still never reach Core (no dispatch, no memory). Adopting a candidate
    # from the authenticated desktop turns the window off.
    pairing: bool = False
    error: str | None = None

    @property
    def configured(self) -> bool:
        """Whether the user **attempted** to configure this adapter.

        Credentials present, or a config error worth surfacing. Zero
        credentials is neither: it is the untouched default, and it must not
        make ``qq`` appear in ``native_adapters`` (R11). A credential error, on
        the other hand, has to be visible -- otherwise the only symptom is
        silence.
        """
        return bool(self.enabled or self.error)

    @classmethod
    def from_env(
        cls,
        *,
        environ: Mapping[str, str] | None = None,
        bindings: tuple[Binding, ...] = (),
    ) -> QqBotConfig:
        """Resolve credentials from env > local provider config file.

        Primary source is the environment (the shell injects the decrypted
        values at spawn); the ``provider-env.json`` file is the fallback so a
        script or an embedded run resolves the same values as the app. Same
        precedence as every other provider (``omni_settings_from_env``).
        """
        env = os.environ if environ is None else environ
        file_settings = provider_env_file_settings()

        def pick(name: str) -> str:
            return (env.get(name, "") or file_settings.get(name, "")).strip()

        app_id = pick("SORA_QQ_APP_ID")
        app_secret = pick("SORA_QQ_APP_SECRET")
        if not app_id and not app_secret:
            # Zero credentials is "not configured", not a failure: the caller
            # must be able to tell "you never set this up" from "it broke".
            return cls()
        if not _qq_valid_text(app_id, limit=128) or not _qq_valid_text(app_secret, limit=256):
            # Partial/malformed: do not keep half of a credential pair around.
            return cls(error="invalid_credentials")

        sandbox = pick("SORA_QQ_SANDBOX").lower() in _QQ_SANDBOX_TRUTHY
        api_base = pick("SORA_QQ_API_BASE") or (
            QQ_API_BASE_SANDBOX if sandbox else QQ_API_BASE_DEFAULT
        )
        api_base = api_base.rstrip("/")
        if not _qq_valid_api_base(api_base):
            return cls(error="invalid_api_base")
        # Same validation as api_base, and the same fail-closed reasoning: a
        # plaintext http:// token host would put the app secret on the wire.
        token_base = (pick("SORA_QQ_TOKEN_BASE_URL") or QQ_TOKEN_BASE_DEFAULT).rstrip("/")
        if not _qq_valid_api_base(token_base):
            return cls(error="invalid_token_base_url")

        # Opt-in only: absent/anything unrecognized means off. Same truthy set
        # as SORA_QQ_SANDBOX so two QQ switches cannot disagree about "1".
        pairing = pick("SORA_QQ_PAIRING").lower() in _QQ_SANDBOX_TRUTHY

        try:
            senders = cls._allowed_senders(env, file_settings, bindings)
        except (ValueError, TypeError):
            return cls(error="invalid_allowlist")
        if not senders:
            # Zero authorized senders. By default this refuses to connect: an
            # adapter that connects and then drops every event on the floor
            # would only look alive.
            #
            # ``SORA_QQ_PAIRING`` is the one exception, and it is opt-in. It has
            # to connect, because the user's own openid is only learnable from
            # the first incoming message -- the strict rule above made that
            # first message unreachable. The window is honest about itself
            # (``pairing=True``) and still admits nobody: unknown senders become
            # candidates for the user to adopt, never Core traffic.
            if pairing:
                return cls(
                    enabled=True,
                    app_id=app_id,
                    app_secret=app_secret,
                    api_base=api_base,
                    token_base=token_base,
                    sandbox=sandbox,
                    pairing=True,
                )
            return cls(
                app_id=app_id,
                app_secret=app_secret,
                api_base=api_base,
                token_base=token_base,
                sandbox=sandbox,
                error="no_authorized_senders",
            )
        return cls(
            enabled=True,
            app_id=app_id,
            app_secret=app_secret,
            api_base=api_base,
            token_base=token_base,
            sandbox=sandbox,
            allowed_senders=senders,
            # A configured list wins: pairing is ignored so the flag can never
            # widen an already-restricted adapter into "anyone may enter".
            pairing=False,
        )

    @staticmethod
    def _allowed_senders(
        env: Mapping[str, str],
        file_settings: Mapping[str, str],
        bindings: tuple[Binding, ...],
    ) -> tuple[str, ...]:
        """``SORA_QQ_ALLOWED_SENDERS`` (JSON list) else the qq bindings' senders.

        Reusing ``GatewayConfig.bindings`` means an identity the user already
        allowlisted for the loopback bridge keeps that meaning here -- the same
        owner across platforms, per desktop-channel-gateway §"One user's
        companion". Order is preserved and duplicates collapse.
        """
        raw = env.get("SORA_QQ_ALLOWED_SENDERS") or file_settings.get(
            "SORA_QQ_ALLOWED_SENDERS", ""
        )
        if raw:
            parsed = json.loads(raw)
            if not isinstance(parsed, list) or not 1 <= len(parsed) <= 64:
                raise ValueError("invalid allowlist")
            candidates = parsed
        else:
            candidates = [b.sender_id for b in bindings if b.channel == "qq"]
        senders: list[str] = []
        for item in candidates:
            if not isinstance(item, str) or not _qq_valid_text(item, limit=128):
                raise ValueError("invalid allowlist entry")
            if "*" in item:  # wildcards are not a supported identity
                raise ValueError("wildcards not supported")
            if item not in senders:
                senders.append(item)
        return tuple(senders)

    def allows(self, sender_id: str) -> bool:
        """Whether this QQ openid may enter Core. Empty list denies everyone."""
        return sender_id in self.allowed_senders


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
