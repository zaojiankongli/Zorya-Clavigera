# G1：游戏代理端口与棋类代理。
#
# 端口那一半是纯判定，直接驱动。棋类代理那一半要真的跟一个 UCI 引擎说话，所以
# 测试自带一个假引擎：它是一个真的可执行脚本，按 UCI 协议回应。这样「读 uciok、
# 发 position、读 bestmove、收尾」整条交互都被走了一遍，不是替身。

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from sora.capability.chess_agent import ChessEngineAgent, _bestmove, chess_engine_path
from sora.ports.desktop import ACTION_KINDS
from sora.ports.game import (
    GameAction,
    GameObservation,
    check_action,
)

FAKE_ENGINE = '''
import sys

for line in sys.stdin:
    command = line.strip()
    if command == "uci":
        print("id name fake-engine", flush=True)
        print("uciok", flush=True)
    elif command == "isready":
        print("readyok", flush=True)
    elif command.startswith("position fen"):
        print("info depth 1", flush=True)
    elif command.startswith("go"):
        print("bestmove e2e4", flush=True)
    elif command == "quit":
        break
'''

QUIET_ENGINE = '''
import sys

for line in sys.stdin:
    command = line.strip()
    if command == "uci":
        print("uciok", flush=True)
    elif command == "isready":
        print("readyok", flush=True)
    elif command.startswith("go"):
        print("bestmove (none)", flush=True)
    elif command == "quit":
        break
'''


def _write_engine(tmp_path: Path, body: str) -> str:
    script = tmp_path / "fake_engine.py"
    script.write_text(body, encoding="utf-8")
    launcher = tmp_path / ("fake_engine" + (".bat" if sys.platform == "win32" else ".sh"))
    if sys.platform == "win32":
        launcher.write_text(
            f'@echo off\r\n"{sys.executable}" "{script}"\r\n', encoding="utf-8"
        )
    else:
        launcher.write_text(f'#!/bin/sh\n"{sys.executable}" "{script}"\n', encoding="utf-8")
        launcher.chmod(0o755)
    return str(launcher)


def _observation(fen: str = "8/8/8/8/8/8/8/K6k w - - 0 1") -> GameObservation:
    return GameObservation(game_id="chess", turn=1, payload={"fen": fen})


# --- 端口判定 ---


def test_a_game_action_must_use_a_declared_desktop_kind() -> None:
    with pytest.raises(ValueError, match="must be one of"):
        GameAction(game_id="chess", kind="manipulate_memory", payload={})


def test_every_desktop_kind_is_acceptable_as_a_game_action() -> None:
    for kind in ACTION_KINDS:
        action = GameAction(game_id="chess", kind=kind, payload={})
        assert action.kind == kind


def test_an_observation_needs_a_game_and_a_non_negative_turn() -> None:
    with pytest.raises(ValueError, match="needs a game_id"):
        GameObservation(game_id="  ", turn=0)
    with pytest.raises(ValueError, match="turn must be non-negative"):
        GameObservation(game_id="chess", turn=-1)


def test_check_action_reports_what_is_wrong() -> None:
    observation = _observation()
    good = GameAction(game_id="chess", kind="type_text", payload={"text": "e2e4"})
    assert check_action(good, observation) is None
    other = GameAction(game_id="go", kind="type_text", payload={"text": "e2e4"})
    assert check_action(other, observation) == "action_belongs_to_another_game"
    empty = GameAction(game_id="chess", kind="type_text", payload={})
    # 参数上限的规则只有一份：判定来自 ports/desktop.py，这里不复制。
    assert check_action(empty, observation) == "缺少要输入的文字"


def test_the_disabled_agent_refuses_instead_of_guessing() -> None:
    import asyncio

    from sora.ports.game import DisabledGameAgent

    agent = DisabledGameAgent()
    assert agent.available is False
    with pytest.raises(RuntimeError, match="game_agent_disabled"):
        asyncio.run(agent.decide(_observation()))


def test_no_configured_engine_yields_the_disabled_agent() -> None:
    from sora.capability.chess_agent import build_game_agent
    from sora.ports.game import DisabledGameAgent

    assert isinstance(build_game_agent({}), DisabledGameAgent)
    assert isinstance(build_game_agent({"SORA_CHESS_ENGINE": ""}), DisabledGameAgent)
    # 配了一条不存在的路径也退回禁用：不假装有一个引擎。
    assert isinstance(
        build_game_agent({"SORA_CHESS_ENGINE": "definitely-not-an-engine"}), DisabledGameAgent
    )
    assert chess_engine_path({}) == ""


# --- bestmove 解析 ---


def test_bestmove_is_taken_from_the_last_line() -> None:
    assert _bestmove("info depth 1\nbestmove e2e4 ponder e7e5") == "e2e4"


def test_a_resigned_or_missing_bestmove_is_no_move() -> None:
    assert _bestmove("bestmove (none)") == ""
    assert _bestmove("bestmove 0000") == ""
    assert _bestmove("info depth 2") == ""
    assert _bestmove("bestmove") == ""


# --- 与真实引擎的完整一次对话 ---


async def test_the_agent_asks_a_real_engine_for_a_move(tmp_path: Path) -> None:
    agent = ChessEngineAgent(_write_engine(tmp_path, FAKE_ENGINE), max_think_s=5.0)
    action = await agent.decide(_observation())
    assert action is not None
    assert action.game_id == "chess"
    assert action.kind == "type_text"
    # 引擎给的是着法，落成一次「把这句话打进去」的桌面动作。
    assert action.payload == {"text": "e2e4"}
    assert "e2e4" in action.reason


async def test_an_engine_with_no_move_yields_none(tmp_path: Path) -> None:
    agent = ChessEngineAgent(_write_engine(tmp_path, QUIET_ENGINE), max_think_s=5.0)
    assert await agent.decide(_observation()) is None


async def test_an_observation_without_a_position_yields_none(tmp_path: Path) -> None:
    agent = ChessEngineAgent(_write_engine(tmp_path, FAKE_ENGINE), max_think_s=5.0)
    empty = GameObservation(game_id="chess", turn=1, payload={})
    assert await agent.decide(empty) is None


def test_a_chess_agent_refuses_an_empty_engine_path() -> None:
    with pytest.raises(ValueError, match="needs an engine path"):
        ChessEngineAgent("  ")
