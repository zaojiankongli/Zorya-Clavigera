"""行级动作必须点在**那一行**上（P-174）。

这类缺陷本会话已经咬到两次：

- P-168：`chat-time` 的 `.last()` 把断言绑到「最后一条消息」，而心跳随时会插一条新的；
- P-173：`getByRole("button", { name: "查看依据" })` 点名「那个按钮」，而一次查询**合法地**返回两行
  （旧称呼与新称呼），Playwright strict mode 直接拒绝点击。

两次都不是产品坏，是**断言指错了对象**。所以这一片把它变成一条门：

- 行级动作（查看依据 / 遗忘 / 换成 / 删掉 / 收起来）必须出现在**带限定**的表达式里
  （`.filter(` / `.first(` / `.nth(` / 行容器 `.locator(` / `row.`）；
- 行级文案的**计数断言**必须限定在**列表容器**里，否则它会把别处的同一句话也数进来
  （P-172 就是这样把一条事实数成两条）。

`确认遗忘` 这类**对话框级**动作不在此列：它天然只有一处，点名它不是缺陷——门的自检钉住这一点。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
E2E = ROOT / "shell" / "e2e"
NEWLINE = chr(10)

ROW_ACTIONS = ("查看依据", "遗忘", "换成", "删掉", "收起来", "撤回一次")
DIALOG_ACTIONS = ("确认遗忘", "确定", "取消", "关闭")
LIST_CONTAINERS = (".memory-list", ".agreement-list", ".trail", ".diary-list", ".life-interests")
SCOPING = (".filter(", ".first(", ".nth(", ".locator(", "row.")
_WINDOW = 3


def _window(text: str, offset: int) -> tuple[int, str]:
    lines = text[:offset].count(NEWLINE)
    first = max(0, lines - _WINDOW)
    begin = 0
    for _ in range(first):
        begin = text.index(NEWLINE, begin) + 1
    last = text.find(NEWLINE, text.find(NEWLINE, offset) + 1)
    if last < 0:
        last = len(text)
    return lines + 1, text[begin:last]


def _unscoped_row_actions(text: str) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    pattern = re.compile(r'getByRole\(\s*"button"\s*,\s*\{\s*name:\s*"([^"]+)"')
    for match in pattern.finditer(text):
        label = match.group(1)
        if label not in ROW_ACTIONS:
            continue
        line, window = _window(text, match.start())
        if any(token in window for token in SCOPING):
            continue
        out.append((line, label))
    return out


def _unscoped_counts(text: str, labels: tuple[str, ...]) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for label in labels:
        needle = 'getByText("' + label + '"'
        start = 0
        while True:
            idx = text.find(needle, start)
            if idx < 0:
                break
            start = idx + 1
            if ".count()" not in text[idx : idx + 400]:
                continue
            line, window = _window(text, idx)
            if any(container in window for container in LIST_CONTAINERS):
                continue
            out.append((line, label))
    return out


def _journeys() -> list[Path]:
    return sorted(E2E.glob("*.e2e.mjs"))


def test_row_actions_are_scoped_to_a_row() -> None:
    offenders: list[str] = []
    for path in _journeys():
        for line, label in _unscoped_row_actions(path.read_text(encoding="utf-8")):
            offenders.append(path.name + ":" + str(line) + " " + label)
    assert not offenders, (
        "these clicks name the button, not the row -- a list with two legitimate rows"
        " makes them ambiguous: " + str(offenders)
    )


def test_row_copy_counts_are_scoped_to_their_list() -> None:
    offenders: list[str] = []
    for path in _journeys():
        text = path.read_text(encoding="utf-8")
        for line, label in _unscoped_counts(text, ("喜欢：咖啡", "称呼：阿策")):
            offenders.append(path.name + ":" + str(line) + " " + label)
    assert not offenders, (
        "counting a row label across the whole panel also counts the same sentence in"
        " another section: " + str(offenders)
    )


def test_dialog_actions_are_not_treated_as_row_actions() -> None:
    assert not set(DIALOG_ACTIONS) & set(ROW_ACTIONS)
    sample = 'await page.getByRole("button", { name: "确认遗忘" }).click();'
    assert _unscoped_row_actions(sample) == []


def test_the_gate_can_red_on_a_synthetic_violation() -> None:
    sample = 'await memory.getByRole("button", { name: "查看依据" }).click();'
    assert _unscoped_row_actions(sample), "the scanner must flag the shape it exists to stop"
    scoped = (
        'await memory.locator(".memory-list li").filter({ hasText: "x" })'
        '.getByRole("button", { name: "查看依据" }).click();'
    )
    assert _unscoped_row_actions(scoped) == [], "a row-scoped chain must pass"