# 回合制棋类代理（G1）：一个 UCI 引擎子进程。
#
# 差距文档把首个游戏选成回合制棋类：局面可以完整表达成字符串，合法着法由引擎
# 自己算，不需要训练模型，也不需要毫秒级响应。它证明的是「看见局面 → 想一步 →
# 经批准链动手」这条闭环真的能走完。
#
# 三条纪律：
#
# * 引擎是可选的：没有配 SORA_CHESS_ENGINE 就没有代理，端口整体拒绝——与零
#   Provider 同一条纪律，不假装想出了一步。
# * 引擎输出不可全信：从 bestmove 里取出第一步之后仍然要用户侧的合法性判定（由
#   引擎自己下的局面不为空来体现）；拿不到 bestmove 就是没建议，不是随便走一步。
# * 子进程有寿命上限：一步棋想太久要能被收掉，否则一次卡住的对局会让整个回合
#   停在那里。

from __future__ import annotations

import asyncio
import logging
import os
import shutil
from typing import Any

from sora.ports.game import GameAction, GameObservation

logger = logging.getLogger(__name__)

#: 引擎想一步的上限（秒）。人类对局的节奏远慢于此，超过它说明引擎出了问题。
MAX_THINK_S = 10.0


def chess_engine_path(environ: dict[str, str] | None = None) -> str:
    """引擎可执行文件；未配置或不存在时返回空串。"""

    env = os.environ if environ is None else environ
    raw = env.get("SORA_CHESS_ENGINE", "").strip()
    if not raw:
        return ""
    return raw if shutil.which(raw) or os.path.isfile(raw) else ""


async def _read_until(reader: asyncio.StreamReader, marker: str, timeout_s: float) -> str:
    """读到包含 marker 的那一行为止；超时抛 TimeoutError。"""

    lines: list[str] = []
    while True:
        raw = await asyncio.wait_for(reader.readline(), timeout=timeout_s)
        if not raw:
            break
        line = raw.decode("utf-8", "ignore").strip()
        lines.append(line)
        if line.startswith(marker):
            return "\n".join(lines)
    return "\n".join(lines)


async def _send(writer: asyncio.StreamWriter, command: str) -> None:
    writer.write((command + "\n").encode("utf-8"))
    await writer.drain()


class ChessEngineAgent:
    """把一次局面交给 UCI 引擎，取回它的第一步。"""

    game_id = "chess"

    def __init__(self, engine_path: str, *, max_think_s: float = MAX_THINK_S) -> None:
        if not engine_path.strip():
            raise ValueError("a chess agent needs an engine path")
        self._engine_path = engine_path
        self._max_think_s = max_think_s

    @property
    def available(self) -> bool:
        return True

    async def decide(self, observation: GameObservation) -> GameAction | None:
        """让引擎在给定局面上想一步。想不出来就返回 None。"""

        fen = str(observation.payload.get("fen") or "").strip()
        if not fen:
            logger.warning("chess observation has no fen; nothing to decide")
            return None
        process = await asyncio.create_subprocess_exec(
            self._engine_path,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            assert process.stdin is not None and process.stdout is not None
            await _send(process.stdin, "uci")
            await _read_until(process.stdout, "uciok", self._max_think_s)
            await _send(process.stdin, "isready")
            await _read_until(process.stdout, "readyok", self._max_think_s)
            await _send(process.stdin, f"position fen {fen}")
            await _send(process.stdin, f"go movetime {int(self._max_think_s * 1000)}")
            output = await _read_until(process.stdout, "bestmove", self._max_think_s)
        except TimeoutError:
            logger.warning("chess engine did not answer in time")
            return None
        finally:
            try:
                if process.stdin is not None:
                    await _send(process.stdin, "quit")
            except (BrokenPipeError, ConnectionResetError):
                pass
            try:
                await asyncio.wait_for(process.wait(), timeout=2.0)
            except TimeoutError:
                process.kill()
                await process.wait()
        move = _bestmove(output)
        if not move:
            return None
        return GameAction(
            game_id=observation.game_id,
            kind="type_text",
            payload={"text": move},
            reason=f"引擎在 {int(self._max_think_s)} 秒内给出 {move}",
        )


def _bestmove(output: str) -> str:
    """从 UCI 输出里取 bestmove 的着法；没有（或为 (none)）返回空串。"""

    for line in reversed(output.splitlines()):
        if not line.startswith("bestmove"):
            continue
        parts = line.split()
        if len(parts) < 2:
            return ""
        move = parts[1].strip()
        return "" if move in {"(none)", "0000"} else move
    return ""


def build_game_agent(environ: dict[str, str] | None = None) -> Any:
    """装配入口：配了引擎就给代理，否则给禁用实现。"""

    from sora.ports.game import DisabledGameAgent

    path = chess_engine_path(environ)
    if not path:
        return DisabledGameAgent()
    return ChessEngineAgent(path)
