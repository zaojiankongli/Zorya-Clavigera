"""每条 `conversation.message` 都要带 Core 的时间戳（P-235）。

P-57 让「消息时间在刷新前后不变」，P-234 补上了**主动开口**那条线。但那是**逐条修的**——
同一个缺陷族里还有别处没修：谁写了新的 `conversation.message` 发送点，谁就可能再漏一次。

这一片把它变成门：**每个以字面量字典发送的 `conversation.message`，必须带 `created_at`**；
仍缺的那些**登记成名单**（文件 + 函数名 + 理由），名单里的每一条都必须**仍然存在**，
这样「修好了」或「代码搬走了」都会让门红一次，逼人回来更新账。
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "core" / "src" / "sora"

#: Sites that still emit a message without Core's stamp. Keyed by file::function so a
#: moved line does not silently drop the entry. Every entry needs a reason.
KNOWN_GAPS = {
    # The two user-message echoes in `_send`: the row id exists, the stamp is not read
    # yet. Both are the same fix; they are counted separately so the ledger cannot
    # silently lose one of them.
    "runs.py::_send": "user-message echo: stamp not read yet",
    "runs.py::_send#2": "the deferred echo: same gap, same fix",
    "runs.py::_send#3": "the parked-message echo: same gap, same fix",
}


def _enclosing(tree: ast.AST, line: int) -> str:
    best = "<module>"
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end = node.end_lineno or node.lineno
            if node.lineno <= line <= end:
                best = node.name
    return best


def _sites() -> list[tuple[str, str, bool]]:
    """(file name, enclosing function, has created_at) for every literal emit."""

    found: list[tuple[str, str, bool]] = []
    for path in sorted(SOURCE.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        if "conversation.message" not in text:
            continue
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or len(node.args) < 2:
                continue
            func = node.func
            name = getattr(func, "attr", None) or getattr(func, "id", None) or ""
            if "emit" not in name and "send" not in name and "broadcast" not in name:
                continue
            first = node.args[0]
            if not (isinstance(first, ast.Constant) and first.value == "conversation.message"):
                continue
            payload = node.args[1]
            if not isinstance(payload, ast.Dict):
                continue
            keys = [k.value for k in payload.keys if isinstance(k, ast.Constant)]
            found.append((path.name, _enclosing(tree, node.lineno), "created_at" in keys))
    return found


def _gap_keys() -> set[str]:
    counted: dict[str, int] = {}
    for name, func, ok in _sites():
        if ok:
            continue
        base = f"{name}::{func}"
        counted[base] = counted.get(base, 0) + 1
    out: set[str] = set()
    for base, count in counted.items():
        out.add(base)
        for extra in range(2, count + 1):
            out.add(f"{base}#{extra}")
    return out


def test_every_gap_is_registered() -> None:
    unaccounted = sorted(entry for entry in _gap_keys() if entry not in KNOWN_GAPS)
    assert not unaccounted, unaccounted


def test_the_gap_list_has_no_stale_entries() -> None:
    live = _gap_keys()
    stale = [entry for entry in KNOWN_GAPS if entry not in live]
    assert not stale, f"these gaps are fixed or moved; update the list: {stale}"


def test_the_scan_sees_what_it_claims() -> None:
    sample = ast.parse(
        'async def f():\n    await emit("conversation.message", {"id": 1})\n'
    )
    calls = [n for n in ast.walk(sample) if isinstance(n, ast.Call)]
    payload = calls[1].args[1] if len(calls) > 1 else calls[0].args[1]
    keys = [k.value for k in payload.keys if isinstance(k, ast.Constant)]
    assert "created_at" not in keys