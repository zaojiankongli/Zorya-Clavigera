# 这一回合属于哪个会话、写了哪两条消息：提示词贡献者在装配期绑定，拿不到
# 每回合的会话号，而「距上次说话多久」必须按会话算。
#
# 用 contextvar 而不是控制器上的实例字段：不同会话的回合会并发，实例字段会被
# 后开始的回合覆盖，于是 A 会话的贡献者读到 B 会话的历史。
from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TurnScope:
    """一个回合的身份：会话号，以及这个回合自己写进去的消息。"""

    conversation_id: str
    message_ids: frozenset[str] = frozenset()


_TURN_SCOPE: ContextVar[TurnScope | None] = ContextVar("sora_turn_scope", default=None)


def set_turn_scope(scope: TurnScope) -> Token[TurnScope | None]:
    """进入一个回合：记下它属于哪个会话，返回用于还原的 token。"""

    return _TURN_SCOPE.set(scope)


def reset_turn_scope(token: Token[TurnScope | None]) -> None:
    _TURN_SCOPE.reset(token)


def current_turn_scope() -> TurnScope | None:
    """当前回合的身份；不在回合里（实时快照、离线脚本）时为 None。"""

    return _TURN_SCOPE.get()


__all__ = [
    "TurnScope",
    "current_turn_scope",
    "reset_turn_scope",
    "set_turn_scope",
]
