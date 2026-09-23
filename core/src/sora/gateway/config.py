from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

Channel = Literal["qq", "wechat", "custom"]
Identifier = Annotated[str, Field(min_length=1, max_length=128)]
MAX_TEXT_CHARS = 4096
MAX_BODY_BYTES = 32768
MAX_REPLY_CHARS = 16384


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


class IncomingMessage(MessageKey):
    text: Annotated[str, Field(min_length=1, max_length=MAX_TEXT_CHARS)]

    @field_validator("text")
    @classmethod
    def nonempty_text(cls, value: str) -> str:
        if not value.strip() or "\x00" in value:
            raise ValueError("invalid text")
        # Reject unpaired JSON surrogates before hashing or SQLite storage.
        value.encode("utf-8")
        return value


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
    }
