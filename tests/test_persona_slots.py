"""运行时槽位只留"真的会被渲染"的那些（审计 G-12）。

G-12 的证据：`PersonaSlots.memory_slots` 声明了三个槽，`to_prompt()` 只渲染
`user_facts` 和 `pending_commitments`——`working` **永不出现** ✗；同一文件里
`extra_state` 也**没有生产调用者** ✗。仓库的规矩（AGENTS.md）是「**声明了没人读的
属性要删**」，所以这一片删了它们，并钉住：

- **每个声明的槽都会渲染**（表驱动：`memory_slots` 的每个 key 都必须出现在输出里）；
- **那个"预留口子"不再存在**（`build_persona(extra_state=…)` 会 TypeError）。
"""

from __future__ import annotations

import pytest

from sora.persona.assembly import PersonaSlots, build_persona, persona_summary


def test_every_declared_memory_slot_is_rendered() -> None:
    """**表驱动**：声明了几个槽，就必须渲染几个；空槽安静。"""

    slots = PersonaSlots(nickname="阿策", offline=False)
    assert set(slots.memory_slots) == {"user_facts", "pending_commitments"}
    empty = slots.to_prompt()
    assert "你告诉过我的事" not in empty
    assert "我们之间还没定下的" not in empty

    filled = PersonaSlots(
        nickname="阿策",
        offline=False,
        memory_slots={
            "user_facts": "喜欢茶",
            "pending_commitments": "周五一起看片",
        },
    ).to_prompt()
    for key in slots.memory_slots:
        assert slots.memory_slots[key] == ""  # no stale default text
    assert "喜欢茶" in filled
    assert "周五一起看片" in filled
    # The summary lists the same slots the prompt renders (one source of truth).
    summary = persona_summary(PersonaSlots(nickname="阿策", offline=False))
    assert summary["memory_slot_keys"] == ["user_facts", "pending_commitments"]
    assert "working" not in summary["memory_slot_keys"]


def test_the_dead_override_is_gone() -> None:
    """**没被使用的口子不再存在**：`extra_state` 会直接被拒。"""

    with pytest.raises(TypeError):
        build_persona(nickname="阿策", offline=False, extra_state="一段状态")  # type: ignore[call-arg]
    assert not hasattr(PersonaSlots(), "current_state")
    assert "working" not in PersonaSlots().memory_slots
