"""每个「改目标」的命令都必须告诉别的窗口（P-177）。

P-176 想在浏览器里证明「第 N/M 步」，但它始终不出现。诊断（把卡片收到的 DOM 打出来）给出答案：

    DIAG dom: {"listCount":1,"foundInList":false}

——**用协议创建的目标根本没进卡片的列表**。原因不在卡片：goal_create 是**唯一**不广播的写目标命令，
而 advance / status / propose / accept 都调 _broadcast_goal。于是「另一个窗口（或她自己的客户端）
创建的目标」要等到刷新才出现——这既是 P-176 的假缺口，也是真实的多窗口不一致。

本文件钉住这个类别：**每一个写目标的 handler 都必须广播**，而且广播要在返回应答之前发生。
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HANDLERS = ROOT / "core" / "src" / "sora" / "ipc" / "handlers" / "autonomy.py"
NEWLINE = chr(10)

GOAL_WRITERS = (
    "goal_create",
    "goal_propose",
    "goal_accept",
    "goal_advance",
    "goal_status",
)


def _functions() -> dict[str, ast.AsyncFunctionDef]:
    tree = ast.parse(HANDLERS.read_text(encoding="utf-8"))
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef)
    }


def _calls(func: ast.AsyncFunctionDef) -> list[str]:
    names: list[str] = []
    for node in ast.walk(func):
        if isinstance(node, ast.Call):
            target = node.func
            if isinstance(target, ast.Name):
                names.append(target.id)
            elif isinstance(target, ast.Attribute):
                names.append(target.attr)
    return names


def test_every_goal_writer_broadcasts() -> None:
    funcs = _functions()
    missing = [name for name in GOAL_WRITERS if "_broadcast_goal" not in _calls(funcs[name])]
    assert not missing, (
        "these goal writers never tell the other windows -- a goal they change will"
        " not appear until a reload: " + str(missing)
    )


def test_the_broadcast_happens_before_the_reply_is_returned() -> None:
    src = HANDLERS.read_text(encoding="utf-8")
    for name in GOAL_WRITERS:
        start = src.index("async def " + name + "(")
        rest = src[start + 1 :]
        marker = rest.find("async def ")
        end = start + 1 + marker if marker >= 0 else len(src)
        body = src[start:end]
        assert body.index("_broadcast_goal") < body.index("return make_conversation_event("), (
            name + " returns its reply before broadcasting; a slow push would then"
            " reach the shell after the answer that was supposed to be authoritative",
        )


def test_the_gate_can_red_on_a_writer_without_a_broadcast() -> None:
    """Self-check: the scanner must be able to say no, not just yes."""

    fake = ast.parse(
        "async def goal_create(ctx, envelope):" + NEWLINE + "    return 1" + NEWLINE
    ).body[0]
    assert isinstance(fake, ast.AsyncFunctionDef)
    assert "_broadcast_goal" not in _calls(fake)