# 联动说话者（live-presence G10）：另一个人格或一个人类进入同一场对话。
#
# Neuro 有 Evil Neuro 这个双胞胎，也有与人类 VTuber 的联动直播。本项目要保持
# 「单一活跃角色」这条架构边界，所以联动不是「再装一个人格进来」，而是：
#
# * **说话者是外部渠道。** 另一个实例或人类的声音经网关作为一条入站消息进来，
#   本角色经同一个 runs.send 回应。没有第二个人格拥有本实例的状态。
# * **双方的记忆各在自己的库里。** 「Evil」是独立 Core 实例（独立数据根），
#   两个实例经这条桥接对话。合并成一份记忆会让「她记得什么」变成两个作者。
# * **有界轮流。** 一段联动是一问一答，不是无限自问自答：上限在通道里写明，
#   超过就停，等下一次明确开始。
#
# 默认关：没有 SORA_LINK_PEER 就不存在这条通道。

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

#: 一段联动最多几个回合。一问一答算两个；一条无人看守的无限回环会烧掉整晚的额度。
MAX_TURNS = 24
#: 一条联动消息的正文上限。
MAX_LINK_CHARS = 2000
#: 联动用的网关通道名。走既有的 custom 通道，不新增一种协议。
LINK_CHANNEL = "custom"

_TRUTHY = frozenset({"1", "true", "yes", "on"})


@dataclass(frozen=True)
class LinkConfig:
    """联动对方的设置。默认关；填了对方标识才存在。"""

    peer: str = ""
    error: str | None = None

    @property
    def configured(self) -> bool:
        return bool(self.peer or self.error)

    @property
    def usable(self) -> bool:
        return bool(self.peer) and self.error is None

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> LinkConfig:
        from sora.config import provider_env_file_settings

        env = os.environ if environ is None else environ
        file_settings = provider_env_file_settings()

        def pick(name: str) -> str:
            return (env.get(name, "") or file_settings.get(name, "")).strip()

        peer = pick("SORA_LINK_PEER")
        if not peer:
            return cls()
        if len(peer) > 128 or any(ord(char) < 33 for char in peer):
            return cls(error="invalid_peer")
        return cls(peer=peer)


@dataclass(slots=True)
class LinkState:
    """一段联动走到哪里。内存状态：联动是一件事，不是一条记录。"""

    turns: int = 0
    last_speaker: str = ""

    def reset(self) -> None:
        self.turns = 0
        self.last_speaker = ""


class LinkBridge:
    """把联动对方的话送进本实例的回合，并守住回合上限。

    它不创建回合本身：真正的回合走 `runs.send`，与用户发一条消息是同一条链路。
    这一层只回答「这句话该不该进去」。
    """

    def __init__(
        self,
        config: LinkConfig,
        *,
        max_turns: int = MAX_TURNS,
    ) -> None:
        if max_turns <= 0:
            raise ValueError("max_turns must be positive")
        self.config = config
        self._max_turns = max_turns
        self.state = LinkState()
        self.counters = {"accepted": 0, "rejected": 0, "exhausted": 0}

    @property
    def enabled(self) -> bool:
        return self.config.usable

    def admit(self, *, sender: str, text: str) -> str:
        """这句话能不能进回合。返回一个封闭的判定。"""

        if not self.enabled:
            return "disabled"
        if sender != self.config.peer:
            # 联动通道只认那一个人：别的说话者走正常的群聊/私聊路径。
            self.counters["rejected"] += 1
            return "not_the_peer"
        body = text.strip()
        if not body:
            self.counters["rejected"] += 1
            return "empty"
        if len(body) > MAX_LINK_CHARS:
            self.counters["rejected"] += 1
            return "too_long"
        if self.state.turns >= self._max_turns:
            # 上限到了就停：一条无人看守的无限回环会烧掉整晚的额度。
            self.counters["exhausted"] += 1
            return "turn_limit"
        self.state.turns += 1
        self.state.last_speaker = sender
        self.counters["accepted"] += 1
        return "accepted"

    def reset(self) -> None:
        """下一次联动的明确开始。计数清零，已接受的记在 counters 里不抹掉。"""

        self.state.reset()

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "peer": self.config.peer or None,
            "turns": self.state.turns,
            "max_turns": self._max_turns,
            "counters": dict(self.counters),
        }
