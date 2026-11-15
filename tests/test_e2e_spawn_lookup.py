# 起子进程的地方必须问 sora.toolchain 要 node 的路径。
#
# 这台机器上 node 不在 PATH（NVM 的 node.exe 在别处）。裸名 spawn 的后果不只是
# 失败本身：门以 traceback 退出，三种结束标记一个都不打，按标记解析的调用方会把
# 它读成别的结果。同一类写法在 shell 侧是 spawn("pnpm", ..., { shell: true })——
# 本机的 pnpm 只以 corepack 形式存在，那样起 Vite 也永远等不到。
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "core" / "scripts"
E2E = ROOT / "shell" / "e2e"

NODE_LITERAL = re.compile(r"\[\s*[\"']node[\"']\s*,")
SPAWN_TOOL_LITERAL = re.compile(r"spawn\(\s*[\"'](pnpm|node|npx)[\"']")
NODE_LITERAL_ANY = re.compile(r"[\"']node[\"']")


def test_python_wrappers_resolve_node_through_the_toolchain() -> None:
    offenders = []
    for path in sorted(SCRIPTS.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        literal_call = NODE_LITERAL.search(text) or SPAWN_TOOL_LITERAL.search(text)
        if literal_call and not text.count("find_node"):
            offenders.append(path.name)
        elif literal_call:
            offenders.append(path.name + " (spawns the literal anyway)")
    assert not offenders, (
        "these scripts name node/pnpm themselves instead of asking sora.toolchain: "
        f"{offenders}"
    )


def test_journeys_do_not_spawn_bare_tool_names() -> None:
    offenders = [
        path.name
        for path in sorted(E2E.glob("*.mjs"))
        if SPAWN_TOOL_LITERAL.search(path.read_text(encoding="utf-8"))
    ]
    assert not offenders, (
        "these journeys spawn a bare tool name instead of process.execPath or the "
        f"resolved path: {offenders}"
    )
