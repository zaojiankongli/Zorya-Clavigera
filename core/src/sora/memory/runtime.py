from __future__ import annotations

from pathlib import Path
from typing import Any

from sora.memory.providers.independent.provider import IndependentMemoryProvider

MEMORY_PROVIDERS: tuple[str, ...] = ("independent",)


def build_memory_provider(
    kind: str,
    db_path: str | Path | None = None,
    embedding: Any | None = None,
    vault_key: bytes | None = None,
):
    if kind != "independent":
        raise ValueError(f"unknown memory provider: {kind}")
    if db_path is None:
        raise ValueError("independent memory provider requires db_path")
    return IndependentMemoryProvider(
        db_path, embedding=embedding, vault_key=vault_key
    )
