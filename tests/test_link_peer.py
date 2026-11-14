# G10：联动说话者。单一活跃角色边界内的连麦。
#
# 一条边界：联动不是「再装一个人格进来」。对方的每一句话都是一条外部入站消息，
# 本角色经同一条 runs.send 回应；双方的记忆各在自己的库里。

from __future__ import annotations

import pytest

from sora.gateway.adapters.link_peer import (
    LINK_CHANNEL,
    MAX_LINK_CHARS,
    MAX_TURNS,
    LinkBridge,
    LinkConfig,
)


def _config(peer: str = "evil") -> LinkConfig:
    return LinkConfig(peer=peer)


def _bridge(peer: str = "evil", *, max_turns: int = MAX_TURNS) -> LinkBridge:
    return LinkBridge(_config(peer), max_turns=max_turns)


# --- 配置门 ---


def test_link_is_off_by_default() -> None:
    config = LinkConfig.from_env(environ={})
    assert config.configured is False
    assert config.usable is False


def test_a_peer_makes_it_usable() -> None:
    config = LinkConfig.from_env(environ={"SORA_LINK_PEER": "evil"})
    assert config.usable is True
    assert config.peer == "evil"


def test_an_invalid_peer_is_a_visible_error() -> None:
    config = LinkConfig.from_env(environ={"SORA_LINK_PEER": "a b"})
    assert config.error == "invalid_peer"
    assert config.usable is False


def test_the_link_uses_the_existing_custom_channel() -> None:
    """不新增一种协议：联动走网关已有的 custom 通道。"""

    assert LINK_CHANNEL == "custom"


# --- 准入判定 ---


def test_a_disabled_bridge_admits_nothing() -> None:
    bridge = LinkBridge(LinkConfig())
    assert bridge.enabled is False
    assert bridge.admit(sender="evil", text="你好") == "disabled"


def test_only_the_peer_is_admitted() -> None:
    bridge = _bridge()
    assert bridge.admit(sender="someone", text="你好") == "not_the_peer"
    assert bridge.counters["rejected"] == 1


def test_the_peer_is_admitted_and_counted() -> None:
    bridge = _bridge()
    assert bridge.admit(sender="evil", text="你好") == "accepted"
    assert bridge.state.turns == 1
    assert bridge.state.last_speaker == "evil"


def test_blank_and_oversized_messages_are_refused() -> None:
    bridge = _bridge()
    assert bridge.admit(sender="evil", text="   ") == "empty"
    assert bridge.admit(sender="evil", text="字" * (MAX_LINK_CHARS + 1)) == "too_long"
    assert bridge.state.turns == 0, "被拒的消息不占回合"


def test_the_turn_limit_stops_the_loop() -> None:
    """一条无人看守的无限回环会烧掉整晚的额度。"""

    bridge = _bridge(max_turns=3)
    for _ in range(3):
        assert bridge.admit(sender="evil", text="再说一句") == "accepted"
    assert bridge.admit(sender="evil", text="还要说") == "turn_limit"
    assert bridge.counters["exhausted"] == 1


def test_reset_starts_a_new_conversation() -> None:
    bridge = _bridge(max_turns=1)
    assert bridge.admit(sender="evil", text="第一句") == "accepted"
    assert bridge.admit(sender="evil", text="第二句") == "turn_limit"
    bridge.reset()
    assert bridge.state.turns == 0
    assert bridge.admit(sender="evil", text="重新开始") == "accepted"
    # 已接受的计数不因为 reset 而抹掉：它是这一段时间的读数。
    assert bridge.counters["accepted"] == 2


def test_a_non_positive_limit_is_refused_at_construction() -> None:
    with pytest.raises(ValueError, match="max_turns must be positive"):
        LinkBridge(_config(), max_turns=0)


def test_status_reports_the_peer_and_the_turn_budget() -> None:
    bridge = _bridge()
    bridge.admit(sender="evil", text="你好")
    status = bridge.status()
    assert status["enabled"] is True
    assert status["peer"] == "evil"
    assert status["turns"] == 1
    assert status["max_turns"] == MAX_TURNS
    assert status["counters"]["accepted"] == 1
