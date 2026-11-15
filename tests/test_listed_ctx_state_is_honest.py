"""CoreContext 的两张可变状态名单：每条理由写得出，每个事实只有一个写入方。"""

from __future__ import annotations

from test_core_context_contract import (
    LATE_BOUND,
    SESSION_STATE,
    _accesses,
)


def test_every_entry_says_why_it_is_mutable() -> None:
    """两张名单里每条都要写理由，理由不能是一两个字。"""

    for name, reason in {**LATE_BOUND, **SESSION_STATE}.items():
        assert reason.strip(), f"{name} 没有写理由"
        assert len(reason) >= 20, f"{name} 的理由太短：{reason!r}"


def test_a_session_state_fact_has_one_writer() -> None:
    """会话状态的每个事实只有一个写入方，写不进第二个处理器。"""

    _, writes = _accesses()
    split = {
        name: sorted(writes.get(name, ()))
        for name in SESSION_STATE
        if len(writes.get(name, ())) > 1
    }
    assert not split, f"这些会话状态被多个模块写：{split}"


def test_the_two_lists_do_not_overlap() -> None:
    """构建后赋值与会话状态是两回事：同一个名字不许同时出现在两张名单里。"""

    both = sorted(set(LATE_BOUND) & set(SESSION_STATE))
    assert not both, f"这些名字同时出现在两张名单里：{both}"


def test_the_lists_do_not_name_something_declared_read_only() -> None:
    """名单里的名字必须在 CoreContext 上真的存在。"""

    from test_core_context_contract import _declared

    declared = _declared()
    unknown = sorted((set(LATE_BOUND) | set(SESSION_STATE)) - declared)
    assert not unknown, f"名单里有 CoreContext 上不存在的名字：{unknown}"
