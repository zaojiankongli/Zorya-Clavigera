from __future__ import annotations

from typing import Any

from sora.memory.scope import SCOPE_ROLES


def check_invariants(graphs: dict[str, Any]) -> list[str]:
    violations: list[str] = []
    knowledge = graphs.get("knowledge", {})
    spread = graphs.get("spread", {})
    ownership = graphs.get("ownership", {})
    for item_id, audience in knowledge.items():
        detail = spread.get(item_id, {})
        sensitivity = str(detail.get("sensitivity") or "normal")
        role = str(detail.get("role") or "friend")
        context = str(detail.get("context") or "private")
        if not audience:
            violations.append(f"default_deny:{item_id}:empty_audience")
        if set(audience) != set(detail.get("audience") or audience):
            violations.append(f"knowledge_consistency:{item_id}:audience_mismatch")
        if "public" in audience and context != "live":
            violations.append(f"minimal_visibility:{item_id}:public_outside_live")
        if "public" in audience and sensitivity != "normal":
            violations.append(f"uncertain_conservative:{item_id}:sensitive_public")
        if role not in SCOPE_ROLES:
            violations.append(f"role_boundary:{item_id}:unknown_role")
        owner = ownership.get(item_id, {})
        if not str(owner.get("owner") or "").strip():
            violations.append(f"auditable:{item_id}:missing_owner")
    return violations

def check_spread_monotonic(
    history: dict[str, list[list[str]]],
    current: dict[str, list[str]],
) -> list[str]:
    violations: list[str] = []
    for item_id, audiences in history.items():
        current_set = set(current.get(item_id, []))
        for previous in audiences:
            previous_set = set(previous)
            if current_set < previous_set:
                violations.append(
                    f"spread_irreversible:{item_id}:audience_shrank"
                )
                break
    return violations


async def check_deletion_completeness(db_path) -> list[str]:  # type: ignore[no-untyped-def]
    from pathlib import Path

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(f"sqlite+aiosqlite:///{Path(db_path)}")
    try:
        async with engine.connect() as conn:
            inactive = set(
                (
                    await conn.execute(
                        text(
                            "SELECT id FROM memory_items "
                            "WHERE state <> 'active'"
                        )
                    )
                ).scalars().all()
            )
            embedded = set(
                (
                    await conn.execute(
                        text("SELECT item_id FROM memory_embeddings")
                    )
                ).scalars().all()
            )
    finally:
        await engine.dispose()
    return [
        f"deletion_completeness:{item_id}:embedding_remains"
        for item_id in sorted(inactive & embedded)
    ]
