"""壳里的错误码对照表：句子得是中文、认得出人话、且比码本身更长。"""

from __future__ import annotations

import re
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "shell" / "src" / "lib"
MAPS = {
    "coreErrorText.ts": ("CORE_ERROR_TEXT", "RUN_ERROR_TEXT"),
    "gatewayErrorText.ts": ("GATEWAY_ERROR_TEXT",),
}
_ENTRY = re.compile(r"^\s{2}([a-z_][a-z0-9_]*):\s*\"([^\"]*)\",", re.M)


def _entries() -> list[tuple[str, str, str]]:
    """(文件, 码, 句子)。"""

    found: list[tuple[str, str, str]] = []
    for name in MAPS:
        text = (LIB / name).read_text(encoding="utf-8")
        for code, sentence in _ENTRY.findall(text):
            found.append((name, code, sentence))
    return found


def test_the_tables_are_not_empty() -> None:
    """先确认扫到了东西，否则下面的断言毫无意义。"""

    entries = _entries()
    assert len(entries) >= 40, f"只扫到 {len(entries)} 条对照"


def test_every_sentence_is_chinese() -> None:
    """每句话里至少有一个汉字：英文原文不是给用户读的句子。"""

    bad = [
        f"{name}: {code} -> {sentence!r}"
        for name, code, sentence in _entries()
        if not re.search(r"[\u4e00-\u9fff]", sentence)
    ]
    assert not bad, f"这些句子不是中文：{bad}"


def test_no_sentence_is_just_the_code_restated() -> None:
    """句子不能只是把码抄一遍，也不能是占位符。"""

    bad: list[str] = []
    for name, code, sentence in _entries():
        plain = sentence.strip()
        if code.replace("_", " ") == plain.lower() or code == plain:
            bad.append(f"{name}: {code} -> {sentence!r}")
        if plain.lower() in {"todo", "fixme", "error", "failed"}:
            bad.append(f"{name}: {code} -> {sentence!r}")
    assert not bad, f"这些句子只是把码抄了一遍：{bad}"


def test_a_sentence_stays_short_enough_to_read_at_a_glance() -> None:
    """一句话别写成长段落：面板上是一行字，不是说明文。"""

    bad = [
        f"{name}: {code} -> {len(sentence)} 字"
        for name, code, sentence in _entries()
        if len(sentence) > 40
    ]
    assert not bad, f"这些句子太长：{bad}"
