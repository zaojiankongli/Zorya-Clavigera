from __future__ import annotations

POLICY_VERSION = "access-v1"

POLICY_RULES: tuple[dict[str, str], ...] = (
    {
        "id": "default_deny",
        "version": POLICY_VERSION,
        "description": "没有明确授权的受众不返回记忆。",
    },
    {
        "id": "minimal_visibility",
        "version": POLICY_VERSION,
        "description": "只给当前场景需要的最小受众可见。",
    },
    {
        "id": "knowledge_consistency",
        "version": POLICY_VERSION,
        "description": "知情者列表与记忆受众保持一致。",
    },
    {
        "id": "spread_irreversible",
        "version": POLICY_VERSION,
        "description": "传播后的受众不能收缩。",
    },
    {
        "id": "deletion_complete",
        "version": POLICY_VERSION,
        "description": "遗忘后不保留任何索引或引用。",
    },
    {
        "id": "auditable",
        "version": POLICY_VERSION,
        "description": "每条记忆都能追溯到所有者与来源。",
    },
    {
        "id": "uncertain_conservative",
        "version": POLICY_VERSION,
        "description": "敏感或禁忌内容在不确定时按更保守的投影处理。",
    },
    {
        "id": "role_boundary",
        "version": POLICY_VERSION,
        "description": "角色不越界读取其他角色的记忆。",
    },
)


def policy_snapshot() -> dict:
    return {"version": POLICY_VERSION, "rules": list(POLICY_RULES)}
