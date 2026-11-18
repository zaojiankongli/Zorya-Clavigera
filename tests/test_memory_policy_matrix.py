from __future__ import annotations

from sora.memory.policy import POLICY_RULES, POLICY_VERSION, policy_snapshot
from sora.memory.scope import AccessContext, AccessEngine, MemoryScope


def test_policy_snapshot_lists_eight_rules() -> None:
    snapshot = policy_snapshot()
    assert snapshot["version"] == POLICY_VERSION
    assert len(snapshot["rules"]) == 8
    assert [rule["id"] for rule in POLICY_RULES] == [
        "default_deny",
        "minimal_visibility",
        "knowledge_consistency",
        "spread_irreversible",
        "deletion_complete",
        "auditable",
        "uncertain_conservative",
        "role_boundary",
    ]


def _decide(scene: str, audience: tuple[str, ...], sensitivity: str = "normal"):
    scope = MemoryScope(audience=audience, sensitivity=sensitivity)
    return AccessEngine().decide(scope, AccessContext(scene=scene))


def test_matrix_key_cells() -> None:
    assert _decide("private", ("group:1",)).decision == "deny"
    assert _decide("group", ("private",)).decision == "deny"
    assert _decide("group", ("group:1",)).decision == "allow"
    assert _decide("live", ("public",)).decision == "allow"
    assert _decide("live", ("public",), "sensitive").decision == "hint"
    assert _decide("private", ("private",), "sensitive").decision == "redact"
    assert _decide("private", ("private",), "never_share").decision == "deny"
    assert _decide("public", ("public",)).decision == "allow"
