from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime

SCOPE_OWNERS: tuple[str, ...] = ("user", "her", "shared", "third_party")
SCOPE_SUBJECTS: tuple[str, ...] = ("user", "her", "member", "third_party", "world")
SCOPE_AUDIENCES: tuple[str, ...] = ("self", "private", "group", "public")

#: 主人以外的人私聊她时的作用域前缀：``person:<平台账号>``。这个人说过的话只在
#: 跟他本人的私聊里可见；主人的私人记忆（``private``）对他永远不可见。
PERSON_SCOPE_PREFIX = "person:"
GROUP_SCOPE_PREFIX = "group:"


def is_owner_scope(scope: str) -> bool:
    """这一回合是不是在跟主人本人说话。

    只有 ``private`` 是主人：群（``group:<room>``）与别人的私聊
    （``person:<id>``）都不能写主人的断言、情绪、关系与经历，也读不到它们。
    """

    return scope == "private"


def is_person_scope(scope: str) -> bool:
    return scope.startswith(PERSON_SCOPE_PREFIX) and len(scope) > len(PERSON_SCOPE_PREFIX)


def is_group_scope(scope: str) -> bool:
    return scope.startswith(GROUP_SCOPE_PREFIX)


SCOPE_CONTEXTS: tuple[str, ...] = ("private", "group", "live", "solitude", "call")
SCOPE_RELATIONS: tuple[str, ...] = ("stranger", "familiar", "close", "family")
SCOPE_SENSITIVITY: tuple[str, ...] = ("normal", "sensitive", "taboo", "never_share")
SCOPE_INFERENCE: tuple[str, ...] = ("direct", "imply", "admit", "forbidden")
SCOPE_RETENTION: tuple[str, ...] = ("session", "short", "long", "permanent", "expiring")
SCOPE_ROLES: tuple[str, ...] = ("assistant", "friend", "lover", "public")
SCOPE_DEVICES: tuple[str, ...] = ("desktop", "phone", "public_screen")


@dataclass(frozen=True, slots=True)
class MemoryScope:
    owner: str = "user"
    subject: str = "user"
    audience: tuple[str, ...] = ("private",)
    context: str = "private"
    relation: str = "familiar"
    sensitivity: str = "normal"
    inference: str = "direct"
    retention: str = "long"
    role: str = "friend"
    device: str = "desktop"

    def __post_init__(self) -> None:
        checks = (
            (self.owner, SCOPE_OWNERS, "owner"),
            (self.subject, SCOPE_SUBJECTS, "subject"),
            (self.context, SCOPE_CONTEXTS, "context"),
            (self.relation, SCOPE_RELATIONS, "relation"),
            (self.sensitivity, SCOPE_SENSITIVITY, "sensitivity"),
            (self.inference, SCOPE_INFERENCE, "inference"),
            (self.retention, SCOPE_RETENTION, "retention"),
            (self.role, SCOPE_ROLES, "role"),
            (self.device, SCOPE_DEVICES, "device"),
        )
        for value, allowed, label in checks:
            if value not in allowed:
                raise ValueError(f"unknown {label}: {value}")
        if not self.audience:
            raise ValueError("audience must not be empty")
        for entry in self.audience:
            if (
                entry not in SCOPE_AUDIENCES
                and not is_group_scope(entry)
                and not is_person_scope(entry)
            ):
                raise ValueError(f"unknown audience: {entry}")

    def widened(self, audience: tuple[str, ...]) -> MemoryScope:
        return replace(self, audience=audience)

    def narrowed(self, audience: tuple[str, ...]) -> MemoryScope:
        return replace(self, audience=audience)

    def with_sensitivity(self, sensitivity: str) -> MemoryScope:
        return replace(self, sensitivity=sensitivity)


def scope_from_short(value: str) -> MemoryScope:
    if value == "private":
        return MemoryScope(audience=("private",), context="private")
    if value == "world":
        return MemoryScope(audience=("public",), context="live", subject="world")
    if value == "self":
        return MemoryScope(owner="her", subject="her", audience=("self",), role="friend")
    if is_group_scope(value):
        return MemoryScope(audience=(value,), context="group")
    if is_person_scope(value):
        # 别人私聊她：这条记忆属于那个人、关于那个人，只给那个人看。
        return MemoryScope(
            owner="third_party",
            subject="third_party",
            audience=(value,),
            context="private",
        )
    raise ValueError(f"unknown short scope: {value}")


@dataclass(frozen=True, slots=True)
class AccessContext:
    scene: str
    participants: tuple[str, ...] = ()
    relations: dict[str, str] = field(default_factory=dict)
    permissions: tuple[str, ...] = ()
    now: datetime | None = None
    surface: str = "text"
    role: str = "friend"
    device: str = "desktop"


ACCESS_DECISIONS: tuple[str, ...] = ("allow", "redact", "hint", "deny", "ignorance")
PROJECTION_VIEWS: tuple[str, ...] = (
    "original",
    "summary",
    "fuzzy",
    "hint",
    "deny",
    "ignorance",
)


@dataclass(frozen=True, slots=True)
class AccessDecision:
    decision: str
    projection: str
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.decision not in ACCESS_DECISIONS:
            raise ValueError(f"unknown decision: {self.decision}")
        if self.projection not in PROJECTION_VIEWS:
            raise ValueError(f"unknown projection: {self.projection}")


class AccessEngine:
    def decide(self, scope: MemoryScope, context: AccessContext) -> AccessDecision:
        reasons: list[str] = []
        if scope.sensitivity == "never_share":
            return AccessDecision("deny", "deny", ("never_share",))
        if scope.role != context.role and scope.role != "public":
            return AccessDecision("deny", "deny", ("role_mismatch",))
        if context.scene == "private":
            # 公开知识（world）在私聊里可用；私人记忆之外的东西不因这条放开。
            if (
                "private" not in scope.audience
                and "self" not in scope.audience
                and "public" not in scope.audience
            ):
                return AccessDecision("deny", "deny", ("audience_denied",))
            reasons.append("private_scene")
            if scope.sensitivity == "sensitive":
                return AccessDecision("redact", "summary", tuple(reasons + ["sensitive"]))
            return AccessDecision("allow", "original", tuple(reasons))
        if context.scene == "group":
            group_keys = [entry for entry in scope.audience if entry.startswith("group:")]
            # 公开知识（audience 含 public）在群里可见；其余非本群受众不可见。
            public_memory = "public" in scope.audience
            if not group_keys and not public_memory:
                return AccessDecision("deny", "deny", ("no_group_audience",))
            if (
                group_keys
                and context.participants
                and not any(key in context.participants for key in group_keys)
                and not public_memory
            ):
                return AccessDecision("deny", "deny", ("group_mismatch",))
            if "sensitive" in {scope.sensitivity, "taboo"}:
                return AccessDecision("hint", "fuzzy", ("sensitive_in_group",))
            if scope.inference == "forbidden":
                return AccessDecision("deny", "deny", ("inference_forbidden",))
            reasons.append("group_allowed")
            return AccessDecision("allow", "original", tuple(reasons))
        if context.scene == "person":
            # 主人以外的人私聊她：只看得到这个人自己的记忆与公开知识。
            # 主人的 private / self 记忆在这里一律拒绝（默认拒绝）。
            person_keys = [entry for entry in scope.audience if is_person_scope(entry)]
            public_memory = "public" in scope.audience
            if public_memory:
                if scope.sensitivity != "normal":
                    return AccessDecision("hint", "fuzzy", ("public_sensitive",))
                return AccessDecision("allow", "original", ("public_allowed",))
            if not person_keys:
                return AccessDecision("deny", "deny", ("no_person_audience",))
            if not context.participants or not any(
                key in context.participants for key in person_keys
            ):
                return AccessDecision("deny", "deny", ("person_mismatch",))
            if scope.inference == "forbidden":
                return AccessDecision("deny", "deny", ("inference_forbidden",))
            if scope.sensitivity == "sensitive":
                return AccessDecision("redact", "summary", ("person_scene", "sensitive"))
            if scope.sensitivity == "taboo":
                return AccessDecision("hint", "fuzzy", ("person_scene", "taboo"))
            return AccessDecision("allow", "original", ("person_scene",))
        if context.scene in {"live", "public"}:
            if "public" not in scope.audience:
                return AccessDecision("deny", "deny", ("public_denied",))
            if scope.sensitivity != "normal":
                return AccessDecision("hint", "fuzzy", ("public_sensitive",))
            reasons.append("public_allowed")
            return AccessDecision("allow", "original", tuple(reasons))
        return AccessDecision("deny", "deny", ("unknown_scene",))


class Projection:
    def render(self, decision: AccessDecision, text: str) -> str:
        if decision.projection == "original":
            return text
        if decision.projection == "summary":
            return text[: max(1, len(text) // 2)]
        if decision.projection == "fuzzy":
            return "好像有这么回事"
        if decision.projection == "hint":
            return "有些事我不太方便展开"
        return ""