"""壳不许自己发明页大小（P-220）。

面板曾经对 `memory.search` 请求 `limit: 12`，而 **Core 自己的默认是 8**——
**没有任何地方说得出 12 的来由**。
同一类「裸数字」在别处也有（`limit: 10` / `limit: 8` / `limit: 50` / `limit: 20`）。

这一片：

- `memory.search` **不再发 limit**：Core 的默认说了算，
  而 P-217 的 `more` 标志负责告诉面板「这是切片」；
- 其余每一处都提成**具名常量 + 理由**（`SHELL_LIMITS` / `PROJECT_LIMITS`）；
- **门**：壳里 `send(...)` / `request(...)` 的 payload 不许出现 `limit: <裸数字>`。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell" / "src"
BARE_LIMIT = re.compile(r"limit:\s*\d+")


def test_no_payload_sends_a_bare_limit() -> None:
    offenders: list[str] = []
    for path in list(SHELL.rglob("*.vue")) + list(SHELL.rglob("*.ts")):
        for index, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if BARE_LIMIT.search(line):
                offenders.append(f"{path.name}:{index} {line.strip()[:60]}")
    assert not offenders, (
        "a bare number in a payload is a decision nobody wrote down:"
        f" {offenders}"
    )


def test_the_memory_search_uses_the_core_default() -> None:
    panel = (SHELL / "components" / "SettingsPanel.vue").read_text(encoding="utf-8")
    assert 'send(' in panel
    assert '"memory.search",' in panel
    assert "limit: 12" not in panel, "the invented page size is gone (P-220)"


def test_the_named_limits_say_why() -> None:
    store = (SHELL / "composables" / "useCompanion.ts").read_text(encoding="utf-8")
    block_start = store.index("export const SHELL_LIMITS")
    block_end = store.index("} as const;", block_start)
    block = store[block_start:block_end]
    for name in ("curiosity", "threads", "diary"):
        assert name in block, name
    assert block.count("//") >= 3, "every named limit needs its reason above it"


def test_the_scan_sees_a_bare_limit() -> None:
    assert BARE_LIMIT.search('send("x", { limit: 12 }, [])')
    assert not BARE_LIMIT.search('send("x", { limit: SHELL_LIMITS.diary }, [])')