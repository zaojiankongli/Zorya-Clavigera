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
TESTS = ROOT / "tests"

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
VERIFY_TREE = SCRIPTS / "verify_tree.py"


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
    # 报了「没量到」却退出别的码是自相矛盾：退出 1 是失败，退出 0 也不能算通过。
    assert module.classify(run(1, "SHELL_UI_E2E_NOT_MEASURED\n"))[0] == "FAIL"
    assert module.classify(run(0, "SHELL_UI_E2E_NOT_MEASURED\n"))[0] == "FAIL"


MARKER_SHAPE = re.compile(r"^[A-Z][A-Z0-9_]*_NOT_MEASURED$")
PRINTED_MARKER = re.compile(r'print\("([A-Z0-9_]+_NOT_MEASURED)"\)')


def test_every_not_measured_marker_is_one_the_consumers_can_read() -> None:
    """生产者与读法要对得上：整行一个全大写记号，并且紧跟退出码 2。"""

    producers: list[tuple[str, str, str]] = []
    for path in sorted(SCRIPTS.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for match in PRINTED_MARKER.finditer(text):
            producers.append((path.name, match.group(1), text[match.end() : match.end() + 160]))
    assert producers, "没有任何脚本报「没量到」，这条门就是空的"
    for name, marker, window in producers:
        assert MARKER_SHAPE.match(marker), (
            f"{name} 报的记号读不出来（perf_all / verify_tree 只认整行的全大写记号）: {marker}"
        )
        assert "return 2" in window, f"{name}: 报了「没量到」却没有退出 2"


def test_verify_tree_reads_a_not_measured_gate_as_partial() -> None:
    """门如实说「没量到」时，树验收不能把它记成产品失败，也不能记成通过。"""

    module = _load(VERIFY_TREE, "verify_tree_under_test")

    assert module.classify("g", 2, "SHELL_UI_E2E_NOT_MEASURED\n") == (
        "partial",
        "g:not-measured",
    )
    # 这句话只在配套的退出码下才算数：退出 1 或 0 都记成矛盾，不记成失败以外的名目。
    assert module.classify("g", 1, "SHELL_UI_E2E_NOT_MEASURED\n") == (
        "fail",
        "g:not-measured-without-code",
    )
    assert module.classify("g", 0, "SHELL_UI_E2E_NOT_MEASURED\n") == (
        "fail",
        "g:not-measured-without-code",
    )
    assert module.classify("g", 0, "SHELL_E2E_SKIPPED\n")[0] == "partial"
    assert module.classify("g", 0, "SHELL_UI_E2E_OK\n") == ("pass", "g")
    assert module.classify("g", 0, "", timed_out=True) == ("fail", "g:timeout")


def test_the_packaged_member_separates_unmeasured_from_failed() -> None:
    text = PACKAGED.read_text(encoding="utf-8")
    assert "PACKAGED_JOURNEY_SKIPPED" in text, "没量到的旅程要单列，不算失败"
    assert "PACKAGED_JOURNEY_NOTHING_MEASURED" in text, (
        "全部没量到时不能以 0 退出：那会让「产物被检查过」变成一句空话"
    )
    assert "_NOT_MEASURED" in text, "退出码 2 加 _NOT_MEASURED 要认出来"


def test_node_checks_go_through_the_shared_runner() -> None:
    """跑 node 的测试都经 `run_node`：直接 `subprocess.run(text=True)` 用 gbk 解码。

    这台机器的进程代码页是 gbk，子进程输出里有中文时读取线程抛 UnicodeDecodeError，
    `stdout` 变成 None，测试自己构造断言消息时再抛 TypeError——真正的原因被盖住。
    `tests/node_runtime.run_node` 统一按 UTF-8 解码。
    """

    offenders = []
    for path in sorted(TESTS.glob("test_*.py")):
        source = path.read_text(encoding="utf-8")
        if "subprocess.run(" not in source:
            continue
        if not re.search(r"\[\s*node\s*,", source):
            continue
        if "run_node(" not in source:
            offenders.append(path.name)
    assert not offenders, (
        "these tests run node without the shared runner (gbk decoding hides the real"
        f" failure): {offenders}"
    )


def _call_blocks(source: str, opener: str) -> list[str]:
    """从 `opener` 起按括号配对切出每一次调用。"""

    blocks: list[str] = []
    start = 0
    while True:
        at = source.find(opener, start)
        if at < 0:
            return blocks
        depth = 0
        for index in range(at + len(opener) - 1, len(source)):
            character = source[index]
            if character == "(":
                depth += 1
            elif character == ")":
                depth -= 1
                if depth == 0:
                    blocks.append(source[at : index + 1])
                    start = index + 1
                    break
        else:
            return blocks


PYTHON_CHILD = re.compile(r"sys\.executable|_python\(\)|str\(py\)|str\(PY\)|str\(python\)")


def test_python_children_decode_as_utf8() -> None:
    """起 Python 子进程且要读输出（text=True）时，必须显式按 UTF-8 解码。

    本机代码页是 gbk：子进程的断言消息里有中文时，读取线程抛 UnicodeDecodeError，
    `stdout` 变成 None，测试自己构造消息时再抛 TypeError，真实原因被盖住。
    """

    offenders = []
    for path in sorted(TESTS.glob("test_*.py")):
        source = path.read_text(encoding="utf-8")
        flagged = False
        for opener in ("subprocess.run(", "subprocess.Popen("):
            if flagged:
                break
            for call in _call_blocks(source, opener):
                if "text=True" not in call or PYTHON_CHILD.search(call) is None:
                    continue
                if 'encoding="utf-8"' not in call:
                    offenders.append(path.name)
                    flagged = True
                    break
    assert not offenders, (
        f"these tests read a Python child's output without UTF-8 decoding: {offenders}"
    )


def test_pytest_children_decode_as_utf8() -> None:
    """起 pytest 子进程的测试必须显式按 UTF-8 解码。

    子进程的断言消息里有中文时，本机代码页（gbk）会在读取线程抛
    UnicodeDecodeError，`stdout` 变成 None，测试自己构造消息时再抛 TypeError——
    真正的原因被盖住。子进程也要说 UTF-8（PYTHONUTF8），否则父进程读到的是乱码。
    """

    offenders = []
    for path in sorted(TESTS.glob("test_*.py")):
        source = path.read_text(encoding="utf-8")
        for call in _call_blocks(source, "subprocess.run("):
            if '"-m", "pytest"' not in call:
                continue
            if 'encoding="utf-8"' not in call or "PYTHONUTF8" not in call:
                offenders.append(path.name)
                break
    assert not offenders, (
        f"these tests spawn pytest children without UTF-8 decoding: {offenders}"
    )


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
