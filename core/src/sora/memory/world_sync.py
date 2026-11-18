from __future__ import annotations

from typing import Any

from sora.memory.contract import MemoryCandidate


async def sync_world_claims(provider: Any, claims: list[dict[str, Any]]) -> int:
    """把世界知识表的有效主张镜像进记忆 provider 的 world 作用域。"""

    written = 0
    for claim in claims:
        text = str(claim.get("claim") or "").strip()
        if not text:
            continue
        candidate = MemoryCandidate(
            type="fact",
            scope="world",
            privacy="public",
            claim={
                "subject": "world",
                "predicate": "claim",
                "object": text,
                "value": text,
            },
            narrative=text,
            source=str(claim.get("claim_id") or ""),
            confidence=float(claim.get("confidence") or 0.0),
        )
        if await provider.remember(candidate) is not None:
            written += 1
    return written
