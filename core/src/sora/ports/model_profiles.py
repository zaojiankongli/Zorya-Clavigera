from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from sora.config import provider_env_file_settings


@dataclass(frozen=True, slots=True)
class ModelProfile:
    id: str
    kind: str  # offline | pydantic_ai_test | openai_compatible
    label: str
    requires_key: bool
    capabilities: dict[str, bool]


PROFILES: dict[str, ModelProfile] = {
    "offline-v1": ModelProfile(
        id="offline-v1",
        kind="offline",
        label="离线确定性模型（零网络）",
        requires_key=False,
        capabilities={"stream": True, "tools": False, "structured": False},
    ),
    "pydantic-ai-test": ModelProfile(
        id="pydantic-ai-test",
        kind="pydantic_ai_test",
        label="Pydantic AI TestModel（本地联调）",
        requires_key=False,
        capabilities={"stream": True, "tools": True, "structured": True},
    ),
    "openai-compatible-default": ModelProfile(
        id="openai-compatible-default",
        kind="openai_compatible",
        label="OpenAI 兼容网关（需用户配置 Key）",
        requires_key=True,
        capabilities={"stream": True, "tools": True, "structured": False},
    ),
    "omni-compatible": ModelProfile(
        id="omni-compatible",
        kind="omni_compatible",
        label="Omni 语音模型（chat audio，需用户配置 Key）",
        requires_key=True,
        capabilities={"stream": True, "tools": False, "structured": False},
    ),
}


def active_profile_id() -> str:
    # Env stays primary; the local provider config file is the shared fallback
    # so the shell, Core and offline scripts resolve the same profile.
    return (
        os.environ.get("SORA_MODEL_PROFILE", "")
        or provider_env_file_settings().get("SORA_MODEL_PROFILE", "")
        or "offline-v1"
    )


def openai_settings() -> dict[str, str] | None:
    """Return provider settings only if user explicitly configured them."""
    file_settings = provider_env_file_settings()

    def pick(name: str) -> str:
        return os.environ.get(name, "") or file_settings.get(name, "")

    key = (
        os.environ.get("SORA_OPENAI_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or file_settings.get("SORA_OPENAI_API_KEY", "")
    )
    if not key:
        return None
    settings = {
        "api_key": key,
        "base_url": pick("SORA_OPENAI_BASE_URL") or "https://api.openai.com/v1",
        "model": pick("SORA_OPENAI_MODEL") or "gpt-4o-mini",
    }
    # Present ONLY when configured, so the unset shape stays exactly the three
    # adapter-shaped keys other code and tests already rely on. A hand-edited
    # provider-env.json reaches the adapter the same way the key/base/model do; the
    # adapter resolves its own default (60 s) when this key is absent.
    timeout = pick("SORA_OPENAI_TIMEOUT_S")
    if timeout:
        settings["timeout_s"] = timeout
    return settings


_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})


def controlled_call_disables_thinking() -> bool:
    """Whether the user asked controlled calls to switch the thinking chain off.

    Measured on SiliconFlow ``Qwen/Qwen3.5-27B``: with a ceiling of 32 the gateway
    still billed 204 ``completion_tokens``, because the reasoning chain (202 of
    them) is not bounded by ``max_tokens``. Top-level ``enable_thinking: false``
    does bound it (204 -> 1), while the plausible-looking
    ``chat_template_kwargs: {"enable_thinking": false}`` is accepted and ignored
    (171 billed). Default is off: a gateway that rejects unknown body fields must
    not break because this adapter decided to send one.
    """

    file_settings = provider_env_file_settings()
    raw = (
        os.environ.get("SORA_OPENAI_DISABLE_THINKING", "")
        or file_settings.get("SORA_OPENAI_DISABLE_THINKING", "")
    )
    return raw.strip().lower() in _TRUE_VALUES


def list_profiles() -> list[dict[str, Any]]:
    active = active_profile_id()
    out = []
    from sora.ports.omni import omni_settings_from_env

    omni_available = omni_settings_from_env() is not None
    for p in PROFILES.values():
        if p.id == "omni-compatible":
            available = not p.requires_key or omni_available
        else:
            available = not p.requires_key or openai_settings() is not None
        out.append(
            {
                "id": p.id,
                "label": p.label,
                "kind": p.kind,
                "requires_key": p.requires_key,
                "capabilities": p.capabilities,
                "available": available,
                "active": p.id == active,
            }
        )
    return out
