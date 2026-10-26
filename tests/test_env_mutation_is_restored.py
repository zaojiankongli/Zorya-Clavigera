"""进程级环境不许被测试留下残渣（P-232）。

P-231 是一次真实的教训：`test_scratch_outside.py` 调用
`force_scratch_outside()`，把 `TMP`/`TEMP`/`TMPDIR` 与 `tempfile.tempdir` 指到仓库外
**且没有恢复**。于是按文件名字母序排在它后面的 `test_temp_root.py` 在**全量**里红、
**单跑**却绿——「单跑绿、全量红」正是这类缺陷的签名。

这一片把它变成门：**同一个测试文件里，凡是直接改进程环境的，必须有恢复机制**。

- `monkeypatch.setenv(...)` 不算违规：pytest 会在用例结束后自动还原；
- 裸写 `os.environ[...] = ...`、裸写 `tempfile.tempdir = ...`、或调用 `force_scratch_outside(...)`，
  必须在同文件里出现恢复证据（快照/`finally`/带 `yield` 的 autouse fixture）；
- `conftest.py` 是唯一例外：它的围栏在**导入时**跑一次，进程随后就是测试专用的。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"

#: Mutations that survive the test that made them.
MUTATIONS = {
    "os.environ[...] =": re.compile(r"os\.environ\[[^\]]+\]\s*=(?!=)"),
    "tempfile.tempdir =": re.compile(r"\btempfile\.tempdir\s*=(?!=)"),
    "force_scratch_outside(": re.compile(r"force_scratch_outside\("),
}

#: Evidence that the file puts the process back the way it found it.
RESTORATION = (
    "monkeypatch.",
    "finally:",
"_ENV_SNAPSHOT",
"_restore_scratch_env",
    "@pytest.fixture(autouse=True)",
    "yield",
)

#: Files allowed to mutate without their own restore, each with a reason.
ALLOWED = {
    "conftest.py": "the scratch fence runs once at import, for a process that is only tests",
    "test_env_mutation_is_restored.py": "this gate quotes the patterns",
}


def _files() -> list[Path]:
    return sorted(TESTS.glob("*.py"))


def test_every_file_that_changes_the_process_can_put_it_back() -> None:
    offenders: list[str] = []
    for path in _files():
        if path.name in ALLOWED:
            continue
        text = path.read_text(encoding="utf-8")
        hits = [name for name, pattern in MUTATIONS.items() if pattern.search(text)]
        if not hits:
            continue
        if any(marker in text for marker in RESTORATION):
            continue
        offenders.append(f"{path.name}: {hits}")
    assert not offenders, (
        "these tests change the process environment with no way back:"
        f" {offenders}"
    )


def test_the_scan_sees_a_bare_assignment() -> None:
    assert MUTATIONS["os.environ[...] ="].search('os.environ["TEMP"] = "/tmp"')
    assert not MUTATIONS["os.environ[...] ="].search('assert os.environ["TEMP"] == "/tmp"')
    assert MUTATIONS["tempfile.tempdir ="].search("tempfile.tempdir = str(root)")
    assert MUTATIONS["force_scratch_outside("].search("force_scratch_outside(ROOT)")


def test_the_known_offender_from_last_time_is_restored_now() -> None:
    """The file P-231 fixed must keep its fixture: this is the regression guard."""

    text = (TESTS / "test_scratch_outside.py").read_text(encoding="utf-8")
    assert "force_scratch_outside(" in text, "the file moved; update this gate"
    assert "_restore_scratch_env" in text
    assert "tempfile.tempdir = saved_tempdir" in text