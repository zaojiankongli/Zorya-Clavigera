"""流式片段不带时间：一条消息的时间只有一个来源（P-276）。

`conversation.delta` 是**片段**：`{run_id, conversation_id, message_id, seq, text, done}`，
没有 `created_at`。时间由收尾的 `conversation.message` 给出（`completed.message_created_at`）。

这条性质值得钉住：如果哪天有人给片段加一个 `now()`，气泡上就会出现**两个时间**，
而刷新后它们会不一致——这正是 P-234 修过的那类缺陷。
"""

from __future__ import annotations

import ast
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "core" / "src" / "sora"


def _delta_payloads() -> list[tuple[str, str, set[str]]]:
    """(file, function, payload keys) for every conversation.delta emit."""

    found = []
    for path in sorted(SOURCE.rglob('*.py')):
        text = path.read_text(encoding='utf-8')
        if 'conversation.delta' not in text:
            continue
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or len(node.args) < 2:
                continue
            first = node.args[0]
            if not (isinstance(first, ast.Constant) and first.value == 'conversation.delta'):
                continue
            payload = node.args[1]
            if not isinstance(payload, ast.Dict):
                found.append((path.name, str(node.lineno), set()))
                continue
            keys = {k.value for k in payload.keys if isinstance(k, ast.Constant)}
            found.append((path.name, str(node.lineno), keys))
    return found


def test_a_streamed_fragment_carries_no_timestamp() -> None:
    """Two sources of one fact is the bug this prevents."""

    stamped = [
        name
        for name, line, keys in _delta_payloads()
        if 'created_at' in keys
    ]
    assert not stamped, f'a fragment must not invent a time: {stamped}'


def test_the_scan_sees_the_emits_it_claims() -> None:
    assert _delta_payloads(), "the scan found no conversation.delta emits to check"
