from __future__ import annotations

from typing import Any

from sora.memory.providers.native.provider import NativeMemoryProvider

MEMORY_PROVIDERS: tuple[str, ...] = ("native", "independent")


def build_memory_provider(kind: str, engine: Any | None = None):
    if kind == "native":
        if engine is None:
            raise ValueError("native memory provider requires an engine")
        return NativeMemoryProvider(engine)
    if kind == "independent":
        raise ValueError(
            "independent memory provider lives on the memory-independent branch"
        )
    raise ValueError(f"unknown memory provider: {kind}")
