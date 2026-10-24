"""浏览器旅程只有一处决定「跑哪个 Core」（P-166）。

P-165 只让 `memory` 一条旅程能指向打包产物，其余八条各自硬编码 `core/.venv/Scripts/python.exe`。
那条路的问题是：**一条只能跑源码树的旅程，无法回答「装到机器上的那个产物还能不能用」**。

这一片把决定收进 `shell/e2e/coreTarget.mjs`：

- `coreExe(repoRoot)`：`SORA_E2E_CORE_EXE` 设了就用它，否则回源码树的解释器；
- `coreArgs(rest)`：打包时**不**插 `-m sora`，源码树时插；
- 第一次用到时打印 `E2E_TARGET packaged=...`（日志里能核对）。

本文件钉住：

- 九个旅程**每个都 import 这个模块**（漏一个 → 红）；
- 除了**一个明确例外**，没有旅程再硬编码 venv 解释器（例外是 `vault-privacy` 用
  `python -c` 造加密库场景——那是 Python 助手，不是 Core）；
- 辅助模块本身只在一处读 `SORA_E2E_CORE_EXE`（第二个读法 → 红）。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
E2E = ROOT / "shell" / "e2e"
HELPER = E2E / "coreTarget.mjs"
VENV_PY = '".venv", "Scripts", "python.exe"'

#: The one place that may still name the interpreter: a `python -c` helper that
#: prepares an encrypted database. It is not a Core process.
ALLOWED_VENV_PY = {"vault-privacy.e2e.mjs"}


def _journeys() -> list[Path]:
    return sorted(p for p in E2E.glob("*.e2e.mjs"))


def test_the_helper_is_the_only_place_that_reads_the_override() -> None:
    helper = HELPER.read_text(encoding="utf-8")
    assert "SORA_E2E_CORE_EXE" in helper
    assert "export function coreExe" in helper
    assert "export function coreArgs" in helper
    assert "E2E_TARGET packaged=" in helper
    readers = [
        p.name
        for p in sorted(E2E.glob("*.mjs"))
        if p != HELPER and "process.env.SORA_E2E_CORE_EXE" in p.read_text(encoding="utf-8")
    ]
    assert not readers, f"the override is read outside the helper: {readers}"


def test_every_journey_that_starts_a_core_uses_the_helper() -> None:
    # A journey that only stubs the bridge (_skills-panel.e2e.mjs) starts no Core and
    # needs no target; one that passes --data-dir does start one and must ask the
    # helper which binary that is.
    starts_core = [
        p for p in _journeys() if "--data-dir" in p.read_text(encoding="utf-8")
    ]
    assert len(starts_core) >= 8, "the survey stopped finding the journeys"
    # The IMPORT statement, not the file name: a comment that mentions the module
    # passed the weaker check while `coreExe` stayed undefined (a real break, only
    # caught when the journey ran).
    import_line = 'from "./coreTarget.mjs";'
    missing = [
        p.name
        for p in starts_core
        if import_line not in p.read_text(encoding="utf-8")
    ]
    assert not missing, f"these journeys still launch Core on their own: {missing}"


def test_no_journey_hardcodes_the_interpreter_except_the_one_helper() -> None:
    offenders = []
    for path in _journeys():
        text = path.read_text(encoding="utf-8")
        if VENV_PY in text and path.name not in ALLOWED_VENV_PY:
            offenders.append(path.name)
    assert not offenders, f"hardcoded interpreter: {offenders}"
    vault = (E2E / "vault-privacy.e2e.mjs").read_text(encoding="utf-8")
    assert VENV_PY in vault
    assert '"-c", script' in vault, (
        "the exception must stay a python -c helper, not a Core launch"
    )


def test_the_source_tree_command_is_unchanged_for_the_helper() -> None:
    helper = HELPER.read_text(encoding="utf-8")
    assert 'return packaged ? rest : ["-m", "sora", ...rest];' in helper
    assert 'path.join(repoRoot, "core", ".venv", "Scripts", "python.exe")' in helper