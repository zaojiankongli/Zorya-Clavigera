# 起子进程的地方必须问 sora.toolchain 要 node 的路径。
#
# 这台机器上 node 不在 PATH（NVM 的 node.exe 在别处）。裸名 spawn 的后果不只是
# 失败本身：门以 traceback 退出，三种结束标记一个都不打，按标记解析的调用方会把
# 它读成别的结果。同一类写法在 shell 侧是 spawn("pnpm", ..., { shell: true })——
# 本机的 pnpm 只以 corepack 形式存在，那样起 Vite 也永远等不到。
from __future__ import annotations

import importlib.util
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


PERF_ALL = SCRIPTS / "perf_all.py"
PACKAGED = SCRIPTS / "e2e_ui_packaged.py"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_member_that_could_not_measure_is_not_a_pass() -> None:
    """成员自己会报「没量到」；读它的 perf_all 必须记成 SKIP，不能算通过。"""

    module = _load(PERF_ALL, "perf_all_under_test")
    from sora.subproc import BoundedRun

    def run(returncode: int, stdout: str) -> BoundedRun:
        return BoundedRun(returncode=returncode, stdout=stdout, stderr="", timed_out=False)

    assert module.classify(run(2, "SHELL_UI_E2E_NOT_MEASURED\n")) == (
        "SKIP",
        "SHELL_UI_E2E_NOT_MEASURED",
    )
    assert module.classify(run(0, "SHELL_E2E_SKIPPED\n"))[0] == "SKIP"
    assert module.classify(run(0, "SHELL_UI_E2E_OK\n")) == ("PASS", None)
    # 报着「没量到」却退出 1 的，不能借这句话蒙过去。
    assert module.classify(run(1, "SHELL_UI_E2E_NOT_MEASURED\n"))[0] == "FAIL"


def test_the_packaged_member_separates_unmeasured_from_failed() -> None:
    text = PACKAGED.read_text(encoding="utf-8")
    assert "PACKAGED_JOURNEY_SKIPPED" in text, "没量到的旅程要单列，不算失败"
    assert "PACKAGED_JOURNEY_NOTHING_MEASURED" in text, (
        "全部没量到时不能以 0 退出：那会让「产物被检查过」变成一句空话"
    )
    assert "_NOT_MEASURED" in text, "退出码 2 加 _NOT_MEASURED 要认出来"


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
