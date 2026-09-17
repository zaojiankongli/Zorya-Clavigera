from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any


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
}


def active_profile_id() -> str:
    return os.environ.get("SORA_MODEL_PROFILE", "offline-v1")


def openai_settings() -> dict[str, str] | None:
    """Return provider settings only if user explicitly configured them."""
    key = os.environ.get("SORA_OPENAI_API_KEY") or os.environ.get("OPENAI_API_KEY")
    if not key:
        return None
    return {
        "api_key": key,
        "base_url": os.environ.get("SORA_OPENAI_BASE_URL", "https://api.openai.com/v1"),
        "model": os.environ.get("SORA_OPENAI_MODEL", "gpt-4o-mini"),
    }


def list_profiles() -> list[dict[str, Any]]:
    active = active_profile_id()
    out = []
    for p in PROFILES.values():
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
