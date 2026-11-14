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
from sora.capability.tools import ToolRegistry, ToolRuntime


def _build_openai_chat(settings: dict[str, str]) -> Any:
    from sora.ports.model import OpenAICompatibleModel

    # settings arrives from openai_settings(): adapter-shaped already
    # (api_key/base_url/model, defaults applied, legacy key honored).
    return OpenAICompatibleModel(settings)


def _build_omni_chat(settings: dict[str, str]) -> Any:
    from sora.ports.omni import OmniChatModel

    # settings arrives from omni_settings_from_env(): adapter-shaped.
    return OmniChatModel(settings)


def _build_realtime(settings: dict[str, str]) -> Any:
    from sora.ports.omni_realtime import OmniRealtimeSession

    # settings arrives from realtime_settings_from_env(): adapter-shaped.
    return OmniRealtimeSession(settings)


def _build_mimo_tts(settings: dict[str, str]) -> Any:
    from sora.ports.voice import MiMoTTSTemplate

    # settings arrives from mimo_settings(): adapter-shaped (defaults in).
    return MiMoTTSTemplate(settings)


def _build_vision_face(settings: dict[str, str]) -> Any:
    from sora.ports.vision import OpenAICompatibleVision

    # settings arrives from vision_settings(): adapter-shaped
    # (api_key/base_url/model, defaults applied).
    return OpenAICompatibleVision(settings)


def _build_clef(settings: dict[str, str]) -> Any:
    from sora.ports.decision import ClefDecision

    # settings arrives from decision_settings_from_env(): adapter-shaped.
    return ClefDecision(
        account_id=settings["account_id"],
        api_token=settings["api_token"],
        model=settings.get("model", "clef-flash"),
    )


def _build_openai_asr(settings: dict[str, str]) -> Any:
    from sora.ports.voice import OpenAICompatibleRecognizer

    # settings arrives from asr_settings(): adapter-shaped. (The first cut
    # passed SORA_* env names straight through -- the recognizer would have
    # KeyErrored on "base_url" at the first transcription; resolver-shaped
    # payloads close that class of mismatch by construction.)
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
    register_family("openai_vision", _build_vision_face)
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
    """Adapts ToolRuntime to the catalog's DomainRegistry protocol.

    **The number must be the model's number, not the registry's.** This adapter
    previously read ``registry.visible_names()`` -- the synchronous check_fn
    world -- while the real visibility gate lives on ``ToolRuntime`` and is
    async (it queries ``SkillGrowthStore``). The catalog protocol is sync by
    design ("the catalog never learns what a tool is"), so the two could not
    meet and the adapter silently reported capability-gated tools as visible.
    A tool hidden from the model counted as healthy in ``capabilities.list``:
    the diagnostic surface said "she can use this" about a tool the model could
    not see, which is the exact inversion this catalog exists to prevent.

    Now it reads the runtime's published gate reading, so ``healthy`` matches
    ``visible_openai_tool_defs()`` by construction. The runtime is optional so
    a bare registry still adapts (that path has no capability gate to consult,
    and says so rather than guessing).
    """

    def __init__(self, registry: ToolRegistry, runtime: ToolRuntime | None = None) -> None:
        self._registry = registry
        self._runtime = runtime

    def _hidden(self) -> frozenset[str]:
        return self._runtime.hidden_tool_names() if self._runtime is not None else frozenset()

    def entries(self) -> int:
        return len(self._registry.names())

    def healthy_count(self) -> int:
        # visible_names() returns a tuple; subtract via a set rather than
        # relying on sequence ops.
        return len(set(self._registry.visible_names()) - self._hidden())

    def diagnostics(self) -> list[dict[str, Any]]:
        visible = set(self._registry.visible_names()) - self._hidden()
        return [
            {"tool": name, "visible": name in visible}
            for name in self._registry.names()
        ]


def mount_tool_domain(
    catalog: CapabilityCatalog, registry: ToolRegistry, runtime: ToolRuntime | None = None
) -> None:
    """Attach the tool domain once its registry exists (late mount).

    Keeps catalog assembly independent of assembly order inside app startup.
    Pass ``runtime`` so the counts reflect the capability gate; without it the
    adapter can only see the raw registry (see ``_ToolRegistryAdapter``).
    """
    from sora.capability.assembly import _ToolRegistryAdapter

    catalog.mount(
        CapabilityCategory(
            name="tools",
            description="她能做什么动作（工具面）",
            registry=_ToolRegistryAdapter(registry, runtime),
        )
    )


__all__ = ["assemble_catalog", "build_face", "mount_tool_domain"]
