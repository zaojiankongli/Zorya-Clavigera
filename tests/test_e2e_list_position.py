"""列表位置假设要能自证（P-175）。

P-168 与 P-174 讲的是同一件事的两半：**断言必须点名它真正在说的那个对象**。P-168 是「列表位置」
（`.last()` 指向「最后一条消息」，而心跳随时会插一条新的），P-174 是「按钮属于哪一行」。

这一片补 P-168 那半，把它也变成门：

- 旅程里出现 `.last()` 时，**必须**在同一个表达式附近带上**锚**——文本锚（`hasText`）、
  结构锚（`:has(`），或者
- 落在**白名单**里，并且白名单每条都写**为什么这里安全**。

白名单当前只有两处：

- `memory.e2e.mjs`：`.chat-row.user .chat-body` 的 `.last()`——**用户行只会被这个 helper 追加**，
  上一行刚断言过「用户行数 +1」，所以 `.last()` 就是刚发的那一条；
- `ui.e2e.mjs`：身份版本列表的 `.last()`——那是 Core 给的**静态有序列表**（最旧的一条），
  没有任何东西在它后面追加。

同时修掉一处**真险**的：`model-failure.e2e.mjs` 原本用
`.chat-row.assistant.last()` 断言「失败那轮没有气泡」。她的开场白也是 assistant 行；只要有一条消息在
失败之后落地，`.last()` 就变成那条——改成锚在**带运行错误标记的那一行**
**带运行错误标记的那一行**（`.chat-row.assistant:has([data-testid="chat-run-error"])`）。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
E2E = ROOT / "shell" / "e2e"
NEWLINE = chr(10)
_WINDOW = 4

#: file -> why the position assumption is safe here. Every entry is a claim a reader
#: can check; none of them is "it happens to pass today".
ALLOWED = {
    "memory.e2e.mjs": (
        "user rows are only appended by this helper, and the count was asserted"
        " immediately above",
    ),
    "ui.e2e.mjs": (
        "the identity version list is a static ordered list from Core; nothing"
        " appends after it",
    ),
}

#: Anchors that make a `.last()` self-describing.
ANCHORS = ("hasText", ":has(", "filter(", "getByTestId")


def _window(text: str, offset: int) -> tuple[int, str]:
    lines = text[:offset].count(NEWLINE)
    begin = 0
    for _ in range(max(0, lines - _WINDOW)):
        begin = text.index(NEWLINE, begin) + 1
    last = text.find(NEWLINE, text.find(NEWLINE, offset) + 1)
    if last < 0:
        last = len(text)
    return lines + 1, text[begin:last]


def _bare_last_positions(text: str) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for match in re.finditer(r"\.last\(\)", text):
        line, window = _window(text, match.start())
        if window.lstrip().startswith("//"):
            continue
        if any(anchor in window for anchor in ANCHORS):
            continue
        out.append((line, window.strip().replace(NEWLINE, " ")))
    return out


def test_every_last_position_is_anchored_or_explained() -> None:
    offenders: list[str] = []
    for path in sorted(E2E.glob("*.e2e.mjs")):
        if path.name in ALLOWED:
            continue
        for line, snippet in _bare_last_positions(path.read_text(encoding="utf-8")):
            offenders.append(path.name + ":" + str(line) + " " + snippet[:90])
    assert not offenders, (
        "a position assumption must name what it is about (hasText / :has(...)), or be"
        f" allowlisted with a reason: {offenders}"
    )


def test_the_allowlist_explains_itself() -> None:
    for name, parts in ALLOWED.items():
        assert (E2E / name).exists(), name
        reason = " ".join(parts).strip()
        # An allowlist entry is a claim about the list: it must say why.
        assert len(reason.split()) >= 6, name


def test_the_failed_row_is_anchored_structurally() -> None:
    src = (E2E / "model-failure.e2e.mjs").read_text(encoding="utf-8")
    assert '.chat-row.assistant:has([data-testid="chat-run-error"])' in src
    assert '.chat-row.assistant").last()' not in src


def test_the_gate_can_red_on_a_bare_position() -> None:
    sample = 'await page.locator(".chat-row").last().innerText();'
    assert _bare_last_positions(sample), "the scanner must flag a bare .last()"
    anchored = 'await page.locator("article", { hasText: "x" }).last().innerText();'
    assert _bare_last_positions(anchored) == []