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
