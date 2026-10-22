from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sora.persona.registry import (
    AGREEMENT_LINES,
    CURRENT_STATE_TEXT,
    DEFAULT_PERSONA_PROFILE_REGISTRY,
    PersonaProfileRegistry,
)

DEFAULT_PROFILE_ID = "conversation-v2"
# Runtime suffixes that are not part of the static persona profile.
_NICKNAME_TEXT = "对方的称呼：「{nickname}」。聊天时自然地用这个称呼，但不要每句都带。"
_OFFLINE_TEXT = (
    "运行模式：离线（未配置对话模型），我只能给出本地占位回复；"
    "须诚实说明这一点，不联网、不假装是云模型。"
)
_ONLINE_TEXT = (
    "运行模式：通过用户配置的模型网关生成回复；"
    "你的身份、记忆与约定都来自本机，不因换模型而改变。"
)


@dataclass
class PersonaSlots:
    """Runtime persona slots rendered through the static profile registry.

    Static persona text (identity/style/current_state/agreements) lives in the
    versioned `conversation-v1` profile; this dataclass only carries per-turn
    runtime state (nickname, offline mode, memory slots, state override).
    """

    nickname: str | None = None
    offline: bool = True
    memory_slots: dict[str, str] = field(
        # Only slots that actually render. Audit G-12: "working" was declared
        # and NEVER rendered -- a slot nobody can see is a promise the prompt
        # does not keep, so it is gone rather than left as a placeholder.
        default_factory=lambda: {
            "user_facts": "",
            "pending_commitments": "",
        }
    )

    def to_prompt(
        self,
        *,
        registry: PersonaProfileRegistry | None = None,
        profile_id: str = DEFAULT_PROFILE_ID,
    ) -> str:
        resolved = (registry or DEFAULT_PERSONA_PROFILE_REGISTRY).select(profile_id)
        if resolved is None:
            raise ValueError(f"persona profile not registered: {profile_id}")
        parts: list[str] = [block.text for block in resolved.sorted_blocks()]
        if self.nickname:
            parts.append(_NICKNAME_TEXT.format(nickname=self.nickname))
        if self.memory_slots.get("user_facts"):
            # She reads this block, so it is written to her: 「你告诉过我的事」
            # instead of the store's name for the slot. The store's vocabulary
            # is not hers, and the prompt is where her voice is assembled.
            parts.append(f"你告诉过我的事：{self.memory_slots['user_facts']}")
        if self.memory_slots.get("pending_commitments"):
            parts.append(f"我们之间还没定下的：{self.memory_slots['pending_commitments']}")
        parts.append(_OFFLINE_TEXT if self.offline else _ONLINE_TEXT)
        return "\n".join(parts)


def build_persona(
    *,
    nickname: str | None = None,
    offline: bool = True,
) -> PersonaSlots:
    # extra_state was removed here (audit G-12): it had no production caller,
    # and a state override that nobody sets is dead weight in the prompt path.
    return PersonaSlots(nickname=nickname, offline=offline)


def _selected_profile_version() -> str:
    """The version of the profile that is actually shipped.

    It used to be the literal "1", which stayed true only while the shipped
    profile was the first one. A persona slice that registers a new profile
    must not have the summary keep reporting the old version.
    """

    profile = DEFAULT_PERSONA_PROFILE_REGISTRY.select(DEFAULT_PROFILE_ID)
    return profile.version if profile is not None else "unknown"


def persona_summary(slots: PersonaSlots) -> dict[str, Any]:
    return {
        "nickname": slots.nickname,
        "offline": slots.offline,
        # The state block is static again (audit G-12: the per-turn override had
        # no caller). The summary quotes the block that actually renders.
        "current_state": CURRENT_STATE_TEXT,
        "agreements": list(AGREEMENT_LINES),
        "memory_slot_keys": list(slots.memory_slots.keys()),
        "profile_id": DEFAULT_PROFILE_ID,
        "profile_version": _selected_profile_version(),
    }
