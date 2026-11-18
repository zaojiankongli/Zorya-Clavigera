from __future__ import annotations

from pathlib import Path
from typing import Any

from sora.memory.providers.independent.provider import IndependentMemoryProvider
from sora.memory.providers.native.provider import NativeMemoryProvider

MEMORY_PROVIDERS: tuple[str, ...] = ("native", "independent")


def build_memory_provider(
    kind: str,
    engine: Any | None = None,
    db_path: str | Path | None = None,
    embedding: Any | None = None,
    vault_key: bytes | None = None,
):
    if kind == "native":
        if engine is None:
            raise ValueError("native memory provider requires an engine")
        return NativeMemoryProvider(engine)
    if kind == "independent":
        if db_path is None:
            raise ValueError("independent memory provider requires db_path")
        return IndependentMemoryProvider(
            db_path, embedding=embedding, vault_key=vault_key
        )
    raise ValueError(f"unknown memory provider: {kind}")
