"""进度索引必须与账本同步（P-202）。

账本 `progress-consolidation-20261019.md` 有 200+ 行，是叙述；索引是**查表**。索引由
`scripts/build_progress_index.py` 从账本生成，不做任何手写摘要。

这一片的门双向核对：

- 账本里的每一个 `P-n` 都必须在索引里出现（漏一条 = 红）；
- 索引里不许出现账本没有的 `P-n`（多一条 = 红）；
- 索引必须**由脚本生成**（`--check` 能过），并写明它自己是生成的。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "docs" / "compose" / "spec" / "progress-consolidation-20261019.md"
INDEX = ROOT / "docs" / "compose" / "spec" / "progress-index-20261026.md"
SCRIPT = ROOT / "core" / "scripts" / "build_progress_index.py"


def ledger_ids() -> set[str]:
    text = LEDGER.read_text(encoding="utf-8")
    return set(re.findall(r"^\| (P-\d+)", text, re.M))


def index_ids() -> set[str]:
    text = INDEX.read_text(encoding="utf-8")
    return set(re.findall(r"^\| (P-\d+) \|", text, re.M))


def test_every_slice_in_the_ledger_is_in_the_index() -> None:
    missing = sorted(ledger_ids() - index_ids())
    assert not missing, f"slices in the ledger but not in the index: {missing}"


def test_the_index_invents_nothing() -> None:
    extra = sorted(index_ids() - ledger_ids())
    assert not extra, f"the index names slices the ledger does not have: {extra}"


def test_the_index_says_it_is_generated() -> None:
    text = INDEX.read_text(encoding="utf-8")
    assert "不是手写的" in text
    assert "build_progress_index.py" in text


def test_the_index_is_current_for_the_ledger() -> None:
    """The generator itself decides: this fails the moment the ledger moves."""

    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--check"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        cwd=str(ROOT / "core"),
    )
    assert result.returncode == 0, (
        "the index is stale against the ledger:"
        f" {result.stdout.strip()} {result.stderr.strip()}"
    )