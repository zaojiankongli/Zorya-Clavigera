from __future__ import annotations

from typing import Any

from sora.memory.contract import MemoryCandidate
from sora.memory.scope import scope_from_short


async def sync_world_claims(provider: Any, claims: list[dict[str, Any]]) -> int:
    """把世界知识表的有效主张镜像进记忆 provider 的 world 作用域。

    ``source_kind=private_share`` 表示这条知识来自私聊分享，默认只给私聊用；
    其它来源按公开知识处理，群聊与私聊都能读。
    """

    written = 0
    for claim in claims:
        text = str(claim.get("claim") or "").strip()
        if not text:
            continue
        source_kind = str(claim.get("source_kind") or "")
        visibility = str(
            claim.get("visibility")
            or ("private" if source_kind == "private_share" else "public")
        )
        scope_tags = (
            scope_from_short("world").narrowed(("private",))
            if visibility == "private"
            else None
        )
        candidate = MemoryCandidate(
            type="fact",
            scope="world",
            privacy="private" if visibility == "private" else "public",
            scope_tags=scope_tags,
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
