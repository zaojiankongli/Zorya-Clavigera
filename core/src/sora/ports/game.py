# 游戏代理端口（G1）：看见画面、决定动作。
#
# 桌面动作端口回答「怎么动手」，这个端口回答「动什么手」。两者分开是三件事的边界：
#
# * 观察的形状由游戏决定。回合制棋类只需要一个合法的局面表示，实时游戏需要每一帧。
#   把这两种形状塞进同一个函数签名，等于让调用方去猜自己要喂什么。
# * 决策可以很贵（本地推理、模型调用、搜索引擎子进程），也可以很便宜（随机开局）。
#   端口不知道它有多贵，只规定它必须是异步的。
# * 动作必须落在桌面动作端口已有的四种之内，由那一层的批准与幂等管着。代理不能
#   自己发明一种「直接操纵进程内存」的动作——那绕过了整条安全边界。
#
# 零 Provider 纪律：没有可用的代理时端口本身拒绝，不假装想出了一步棋。DEFAULT
# 实现连「随机走一步」都不做：那会让「她真的在玩」与「她在乱动」无从分辨。

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from sora.ports.desktop import ACTION_KINDS

logger = logging.getLogger(__name__)

#: 一个回合最多重试几次「代理给的这一步不合法」。代理会算错，重试是它的责任；
#: 但无限重试会让一次卡住的局面对话永远不结束。
MAX_ILLEGAL_STEPS = 3


@dataclass(frozen=True, slots=True)
class GameObservation:
    """一次看见的画面，作为代理的输入。

    ``payload`` 的内容由具体游戏约定：棋类给 FEN，实时游戏给画面摘要或关键状态。
    端口不解释它，只保证它原样送到代理。``frame_base64`` 只在实时游戏里有值。
    """

    game_id: str
    turn: int
    payload: dict[str, Any] = field(default_factory=dict)
    frame_base64: str = ""

    def __post_init__(self) -> None:
        if not self.game_id.strip():
            raise ValueError("an observation needs a game_id")
        if self.turn < 0:
            raise ValueError("turn must be non-negative")


@dataclass(frozen=True, slots=True)
class GameAction:
    """代理想出的一步。

    ``kind`` 与 ``payload`` 直接交给桌面动作端口：种类必须是那里声明过的四种之一，
    参数上限也由那里校验。代理只负责说「做什么」，不负责绕过边界。
    """

    game_id: str
    kind: str
    payload: dict[str, Any] = field(default_factory=dict)
    reason: str = ""

    def __post_init__(self) -> None:
        if not self.game_id.strip():
            raise ValueError("an action needs a game_id")
        if self.kind not in ACTION_KINDS:
            raise ValueError(f"a game action must be one of {ACTION_KINDS}: {self.kind}")


@runtime_checkable
class GameAgent(Protocol):
    """一个游戏的代理：看局面，给下一步。"""

    @property
    def game_id(self) -> str: ...

    @property
    def available(self) -> bool: ...

    async def decide(self, observation: GameObservation) -> GameAction | None:
        """下一步动作；None 表示这一步想不出来（认输、等待、没有合法着法）。

        返回 None 与抛异常是两件事：None 是「这个局面我确实没有建议」，
        异常是「我坏了」。调用方对前者的处理是停下来等人，对后者的处理是记一次
        失败并可能换代理。
        """
        ...


class DisabledGameAgent:
    """没有代理时的实现：一律拒绝，并说明原因。"""

    game_id = "disabled"

    @property
    def available(self) -> bool:
        return False

    async def decide(self, observation: GameObservation) -> GameAction | None:
        raise RuntimeError("game_agent_disabled: no game agent configured")


def check_action(action: GameAction, observation: GameObservation) -> str | None:
    """这一步能不能交给桌面动作端口，或返回问题说明。

    三道检查，都在真的动手之前：

    1. 动作属于同一个游戏（代理串了局就停在这里）；
    2. 种类在桌面动作端口的封闭集合里（GameAction 构造时已拒绝，这里防的是
       有人绕过构造器直接造对象）；
    3. 参数上限由 desktop 那一层的 payload_problem 判定——这里不复制那份规则。
    """

    from sora.ports.desktop import DesktopAction

    if action.game_id != observation.game_id:
        return "action_belongs_to_another_game"
    if action.kind not in ACTION_KINDS:
        return f"unknown_kind: {action.kind}"
    probe = DesktopAction(action_id="game-probe", kind=action.kind, payload=action.payload)
    return probe.payload_problem
