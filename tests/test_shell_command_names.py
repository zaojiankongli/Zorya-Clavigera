"""壳里写的每条命令名都必须是 Core 真的会分派的（P-142）。

生活卡上的七个例外按钮（今天休假 / 病假 / 事假 / 在忙 / 照常上班 / 加班 / 清除）**全是死的** ✗：
壳发的是 `life.override_set` ✗（下划线 ✗），Core 的命令名是 `life.override.set` ✓（点号 ✓）。
Core 回 `unknown_command` ✓，卡片把异常稳稳吞掉 ✓（「a refused exception needs no alarm」✓），
于是**点击没有任何反应、也没有任何报错** ✗——而且**没有一条旅程点过这些按钮** ✗，
所以它静静坏了很久 ✗。

这条门把同一类问题挡在门口 ✓：把 `shell/src` 里所有**字面量**的 `send("…")` / `request("…")`
与 Core 真实分派表对照 ✓（`sora.ipc.server._REGISTERED_HANDLERS` ✓）。

附带修掉一处**声明缺失** ✓：`gateway.status` 一直是分派表里的裸字符串 ✓，从没进过 `CommandType` ✓，
于是生成的 schema/TS 不承认它存在 ✗（渠道面板一直在用 ✓）。现在声明 ✓、协议重新生成 ✓。

本文件钉住：

- 每个字面量命令名都在分派表里 ✓（拼错、下划线、改名前後的旧名 → 红 ✓）；
- 分派表的每个键都在 `CommandType` 里 ✓（裸字符串 key → 红 ✓）；
- 生活卡发的是点号命令 ✓。
"""

from __future__ import annotations

import re
from pathlib import Path

from sora.ipc.server import _REGISTERED_HANDLERS
from sora.protocol.messages import CommandType

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell" / "src"

# A literal first argument to send(...) / request(...): the shell speaks the
# protocol directly in a few places, and those are the strings that must exist.
_CALL = re.compile(r"\b(?:send|request)\(\s*[\"\']([a-zA-Z][a-zA-Z0-9_.]*)[\"\']")


def _shell_literals() -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for path in sorted(SHELL.rglob("*")):
        if path.suffix not in {".ts", ".vue"}:
            continue
        text = path.read_text(encoding="utf-8")
        for match in _CALL.finditer(text):
            found.setdefault(match.group(1), []).append(str(path.relative_to(ROOT)))
    return found


def test_every_shell_command_literal_is_dispatched_by_core() -> None:
    handlers = set(_REGISTERED_HANDLERS)
    literals = _shell_literals()
    assert literals, "found no literal send() calls -- the scanner is broken, not the shell"

    unknown = {name: files for name, files in literals.items() if name not in handlers}
    assert not unknown, (
        "the shell sends commands Core never dispatches (the life card did exactly"
        " this with life.override_set for months): " + repr(unknown)
    )


def test_every_dispatched_command_is_declared() -> None:
    declared = {item.value for item in CommandType}
    bare = sorted(name for name in _REGISTERED_HANDLERS if name not in declared)
    assert not bare, (
        "these commands are dispatched but missing from CommandType, so the"
        " generated schema/TS cannot know them: " + repr(bare)
    )


def test_the_life_card_speaks_the_dotted_names() -> None:
    card = (SHELL / "components" / "CompanionLifeCard.vue").read_text(encoding="utf-8")
    assert '"life.override.set"' in card
    assert '"life.override.clear"' in card
    assert '"life.override_set"' not in card