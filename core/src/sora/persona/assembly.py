from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class PersonaSlots:
    """Persona v2 content slots for M1 assembly (not full memory system)."""

    identity: str = (
        "我是早空（Sora）：本地数字伴侣。我重视连续性、诚实与边界；"
        "不会假装记得未发生的事，也不会为了讨好而改写核心立场。"
    )
    agreements: list[str] = field(
        default_factory=lambda: [
            "未配置的能力明确说「没有」。",
            "不把离线回复说成云模型输出。",
            "不宣布 Shared Episode；共同经历需要后续记忆/共同注意契约。",
        ]
    )
    current_state: str = "可使用本轮提供的记忆与状态；没有可靠依据时承认不确定。"
    memory_slots: dict[str, str] = field(
        default_factory=lambda: {
            "working": "",
            "user_facts": "",
            "pending_commitments": "",
        }
    )
    nickname: str | None = None
    offline: bool = True

    def to_prompt(self) -> str:
        parts = [self.identity, f"当前状态：{self.current_state}"]
        if self.nickname:
            parts.append(f"用户称呼：{self.nickname}")
        if self.agreements:
            parts.append("约定：\n" + "\n".join(f"- {a}" for a in self.agreements))
        if self.memory_slots.get("user_facts"):
            parts.append(f"已知用户事实（工作槽）：{self.memory_slots['user_facts']}")
        if self.memory_slots.get("pending_commitments"):
            parts.append(f"未决约定：{self.memory_slots['pending_commitments']}")
        if self.offline:
            parts.append("运行模式：离线/零 Provider。回复须诚实说明。")
        else:
            parts.append(
                "运行模式：通过用户配置的模型网关生成回复；"
                "你的身份、记忆与约定都来自本机，不因换模型而改变。"
            )
        return "\n".join(parts)


def build_persona(
    *,
    nickname: str | None = None,
    offline: bool = True,
    extra_state: str | None = None,
) -> PersonaSlots:
    slots = PersonaSlots(nickname=nickname, offline=offline)
    if extra_state:
        slots.current_state = extra_state
    return slots


def persona_summary(slots: PersonaSlots) -> dict[str, Any]:
    return {
        "nickname": slots.nickname,
        "offline": slots.offline,
        "current_state": slots.current_state,
        "agreements": list(slots.agreements),
        "memory_slot_keys": list(slots.memory_slots.keys()),
    }
