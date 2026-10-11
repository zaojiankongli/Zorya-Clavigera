"""Bind family builders to the existing adapters; assemble the catalog.

Family builders live here (not in face spec modules) so that AST discovery
imports only pure-data declarations. This module is imported by app assembly
-- after discovery -- and wires each family name to the constructor of the
adapter that already exists in ``sora.ports.*``.

Adapter reuse is deliberate: the registry does not fork the omni/chat/tts
implementations, it routes to them. One adapter per family, declared once,
probed independently.
"""

from __future__ import annotations

from typing import Any

from sora.capability.catalog import (
    CapabilityCatalog,
    CapabilityCategory,
    discover_capabilities,
)
from sora.capability.faces.registry import build_face, register_family
from sora.capability.tools import ToolRegistry


def _build_openai_chat(settings: dict[str, str]) -> Any:
    from sora.ports.model import OpenAICompatibleModel

    resolved = {
        "api_key": settings.get("SORA_OPENAI_API_KEY", ""),
        "base_url": settings.get("SORA_OPENAI_BASE_URL", ""),
        "model": settings.get("SORA_OPENAI_MODEL", ""),
    }
    if not resolved["api_key"] or not resolved["base_url"]:
        # Legacy default endpoint when only a key is present.
        resolved["base_url"] = resolved["base_url"] or "https://api.openai.com/v1"
    return OpenAICompatibleModel(resolved)


def _build_omni_chat(settings: dict[str, str]) -> Any:
    from sora.ports.omni import OmniChatModel

    return OmniChatModel(
        {
            "api_key": settings["SORA_OMNI_API_KEY"],
            "base_url": settings["SORA_OMNI_BASE_URL"],
            "model": settings["SORA_OMNI_MODEL"],
            "voice": settings.get("SORA_OMNI_VOICE", "alloy"),
            "format": settings.get("SORA_OMNI_FORMAT", "wav"),
        }
    )


def _build_realtime(_settings: dict[str, str]) -> Any:
    from sora.ports.omni_realtime import build_realtime_session

    return build_realtime_session()


def _build_mimo_tts(settings: dict[str, str]) -> Any:
    from sora.ports.voice import MiMoTTSTemplate

    return MiMoTTSTemplate(
        {
            "api_key": settings["SORA_MIMO_API_KEY"],
            "base_url": settings.get("SORA_MIMO_BASE_URL", ""),
            "model": settings.get("SORA_MIMO_TTS_MODEL", "mimo-v2.5-tts"),
            "voice": settings.get("SORA_MIMO_TTS_VOICE", "冰糖"),
            "format": settings.get("SORA_MIMO_TTS_FORMAT", "pcm"),
        }
    )


def _build_clef(settings: dict[str, str]) -> Any:
    from sora.ports.decision import ClefDecision

    return ClefDecision(
        account_id=settings["SORA_CLEF_ACCOUNT_ID"],
        api_token=settings["SORA_CLEF_API_TOKEN"],
        model=settings.get("SORA_CLEF_MODEL", "clef-flash"),
    )


def _build_openai_asr(settings: dict[str, str]) -> Any:
    from sora.ports.voice import OpenAICompatibleRecognizer

    return OpenAICompatibleRecognizer(settings)


def _build_offline(_settings: dict[str, str]) -> Any:
    from sora.ports.model import OfflineModel

    return OfflineModel()


def assemble_catalog(
    *, tools_registry: ToolRegistry | None = None
) -> CapabilityCatalog:
    """Discover faces, bind families, mount domain registries -- once.

    Called from app assembly. After this call the catalog is treated as
    immutable for the process (Sora's explicit-assembly divergence from
    Hermes' mutable process-global, per the tool-registry slice ruling).
    """
    discover_capabilities()
    register_family("openai_chat", _build_openai_chat)
    register_family("omni_chat", _build_omni_chat)
    register_family("realtime", _build_realtime)
    register_family("mimo_tts", _build_mimo_tts)
    register_family("clef", _build_clef)
    register_family("openai_asr", _build_openai_asr)
    register_family("offline", _build_offline)

    from sora.capability.faces.registry import faces as face_registry

    catalog = CapabilityCatalog()
    catalog.register(
        CapabilityCategory(
            name="model_faces",
            description="她以什么形态发言与感知（模型面适配器）",
            registry=face_registry,
        )
    )
    if tools_registry is not None:
        catalog.register(
            CapabilityCategory(
                name="tools",
                description="她能做什么动作（工具面）",
                registry=_ToolRegistryAdapter(tools_registry),
            )
        )
    return catalog


class _ToolRegistryAdapter:
    """Adapts ToolRegistry to the catalog's DomainRegistry protocol.

    The tool registry has its own visibility semantics (toolsets + check_fn
    + capability gating); the catalog only needs counts and rows, and the
    counts deliberately reflect what the MODEL can see (available faces of
    visibility), matching the diagnostic surface users care about.
    """

    def __init__(self, registry: ToolRegistry) -> None:
        self._registry = registry

    def entries(self) -> int:
        return len(self._registry.names())

    def healthy_count(self) -> int:
        return len(self._registry.visible_names())

    def diagnostics(self) -> list[dict[str, Any]]:
        visible = set(self._registry.visible_names())
        return [
            {"tool": name, "visible": name in visible}
            for name in self._registry.names()
        ]


def mount_tool_domain(catalog: CapabilityCatalog, registry: ToolRegistry) -> None:
    """Attach the tool domain once its registry exists (late mount).

    Keeps catalog assembly independent of assembly order inside app startup.
    """
    from sora.capability.assembly import _ToolRegistryAdapter

    catalog.mount(
        CapabilityCategory(
            name="tools",
            description="她能做什么动作（工具面）",
            registry=_ToolRegistryAdapter(registry),
        )
    )


__all__ = ["assemble_catalog", "build_face", "mount_tool_domain"]
