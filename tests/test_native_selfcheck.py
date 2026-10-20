"""The native self-check has to be a gate that can actually run (P-54).

WHY THIS FILE EXISTS
--------------------
The native self-check (scripts/native_selfcheck.py) measures the packaged app's
native window layer: topmost, no taskbar button, click-through, drag. It was
a PowerShell script for a while, and the packaging flow could not use it: the
script compiled its Win32 helpers with Add-Type, and CodeDom creates the
compiler's temp directory *with an explicit ACL*, which this machine denies
when the interpreter above it is the project's venv python -- the interpreter
that calls it. Measured, not assumed:

    venv python -> powershell -> Add-Type      FAILS (Win32Exception, E_ACCESSDENIED)
    system python -> powershell -> Add-Type    works
    venv python -> powershell -> csc.exe       works (the compiler itself is fine)

So the probe became a ctypes program: no compiler, no temp directory, and it
runs from the packaging flow. These tests fence the parts that can rot again:

1. The probe needs no compiler and no shell (no Add-Type, no powershell).
2. Its exit codes stay distinct -- "the gate did not run" (2) and "the gate ran
   and failed" (1) must never collapse into one.
3. Its data root lives OUTSIDE the package: a packaged folder is a shipped
   artefact, and the probe must not leave test-data/ and debug.log inside it.
4. The packaging flow really calls the probe, and it does not treat "could not
   run" as a pass.
5. The check names are a closed set: a check that silently disappears is a
   check that is no longer measured.

The measurements themselves need a desktop and a packaged app, so they live in
the probe, not here. What can be checked without a desktop is checked here.
"""

from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent
REPO = TESTS_DIR.parent
PROBE = REPO / "scripts" / "native_selfcheck.py"
PACKAGER = REPO / "scripts" / "package_portable.py"

#: Every check the probe reports. A closed set on purpose: a renamed or
#: dropped check is a measurement that stopped happening.
EXPECTED_CHECKS = {
    "probe.package",
    "probe.dpi_aware",
    "probe.float_found",
    "probe.main_found",
    "float.size",
    "float.topmost",
    "float.no_taskbar",
    "body.switch",
    "float.topmost_shown",
    "float.no_taskbar_shown",
    "float.hit_test",
    "drag.input_reaches",
    "drag.platform_ok",
    "clickthrough.bit",
    "float.no_taskbar_clickthrough",
    "clickthrough.effect",
}


def _load_probe():
    spec = importlib.util.spec_from_file_location("sora_native_selfcheck", PROBE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def probe():
    return _load_probe()


def _probe_source() -> str:
    return PROBE.read_text(encoding="utf-8")


def test_the_probe_exists_and_uses_no_compiler(probe) -> None:
    """The probe must not need a compiler, and must not shell out to one.

    Add-Type is the fragile step: CodeDom creates the compiler's temp directory
    with an explicit ACL, and that call is denied when the interpreter above it
    is the project's venv python -- the one that calls the probe. The history
    is told in the docstring; the fence is about the CODE, so the docstring
    (and every other docstring) is not read as code here.
    """
    assert PROBE.is_file(), f"the native self-check is missing: {PROBE}"
    source = _probe_source()
    assert "ctypes.WinDLL" in source, "the probe no longer reads the windows through ctypes"

    tree = ast.parse(source)
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            doc = ast.get_docstring(node, clean=False)
            if doc is not None and node.body:
                docstrings.add(id(node.body[0].value))
    code_strings = [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    ]
    for value in code_strings:
        assert "Add-Type" not in value, f"the probe compiles C# again: {value[:60]}"
        assert "powershell" not in value.lower(), f"the probe shells out: {value[:60]}"

    # And it never goes through a shell: every child is a list, never shell=True.
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in {"run", "Popen"} and isinstance(node.func.value, ast.Name):
                if node.func.value.id == "subprocess":
                    for keyword in node.keywords:
                        assert keyword.arg != "shell", "a child process runs through a shell"
                    assert node.args, "a child process is started without an argv"


def test_the_exit_codes_stay_distinct(probe) -> None:
    codes = {
        probe.EXIT_OK,
        probe.EXIT_FAILED,
        probe.EXIT_SKIPPED,
        probe.EXIT_PARTIAL,
    }
    assert codes == {0, 1, 2, 3}
    assert len(codes) == 4, "two meanings share one exit code"


def test_every_documented_check_is_reported(probe) -> None:
    source = _probe_source()
    missing = sorted(name for name in EXPECTED_CHECKS if f'"{name}"' not in source)
    assert not missing, f"checks that are no longer reported: {missing}"


def test_the_report_format_is_check_name_verdict_detail(tmp_path, probe) -> None:
    report = probe.Report(tmp_path / "log.txt")
    report.check("probe.package", True, "Sora.exe in C:\\pkg")
    report.check("float.topmost", False, "ex=0x0")
    report.skip("drag.input_reaches", "the float could not be brought to the foreground")
    report.close()
    lines = (tmp_path / "log.txt").read_text(encoding="utf-8").splitlines()
    assert lines == [
        "CHECK probe.package PASS Sora.exe in C:\\pkg",
        "CHECK float.topmost FAIL ex=0x0",
        "CHECK drag.input_reaches SKIP the float could not be brought to the foreground",
    ]
    assert report.failed == 1
    assert report.skipped == 1


def test_the_probe_refuses_a_data_root_inside_the_package(tmp_path, probe) -> None:
    """The package is a shipped artefact: the probe must not write into it."""
    package = tmp_path / "sora-portable-1"
    package.mkdir()
    (package / "Sora.exe").write_bytes(b"")
    inside = package / "test-data-native-probe"

    report = probe.Report(tmp_path / "log.txt")
    args = probe.argparse.Namespace(
        package=str(package),
        out=str(tmp_path / "log2.txt"),
        data_root=str(inside),
        cdp_port=9222,
        warmup_seconds=0,
        app_cwd="package",
    )
    code = probe._run(args, report)
    report.close()

    assert code == probe.EXIT_SKIPPED
    assert not inside.exists(), "the probe created its data root inside the package"
    text = (tmp_path / "log.txt").read_text(encoding="utf-8")
    assert "SELFCHECK_SKIPPED" in text


def test_a_missing_package_is_a_failure_not_a_skip(tmp_path, probe) -> None:
    report = probe.Report(tmp_path / "log.txt")
    args = probe.argparse.Namespace(
        package=str(tmp_path / "not-there"),
        out=str(tmp_path / "log2.txt"),
        data_root=str(tmp_path / "data"),
        cdp_port=9222,
        warmup_seconds=0,
        app_cwd="package",
    )
    code = probe._run(args, report)
    report.close()
    assert code == probe.EXIT_FAILED
    text = (tmp_path / "log.txt").read_text(encoding="utf-8")
    assert "CHECK probe.package FAIL" in text
    assert "SELFCHECK_FAILED" in text


def test_the_png_writer_produces_a_real_png(tmp_path, probe) -> None:
    """The screenshot is a diagnostic, but a broken one is a broken one."""
    rows = [bytes([255, 0, 0, 0, 255, 0]), bytes([0, 0, 255, 255, 255, 255])]
    target = tmp_path / "shot.png"
    probe.write_png(target, rows)
    data = target.read_bytes()
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    assert b"IHDR" in data and b"IDAT" in data and b"IEND" in data
    # width=2, height=2, 8-bit RGB
    import struct

    width, height = struct.unpack(">II", data[16:24])
    assert (width, height) == (2, 2)


def test_the_packaging_flow_calls_the_probe_and_keeps_the_verdicts_apart() -> None:
    source = PACKAGER.read_text(encoding="utf-8")
    assert "native_selfcheck.py" in source, "the packaging flow does not call the probe"
    assert "--selfcheck" in source, "the packaging flow cannot be told to skip the probe"
    # A failed check must block the package...
    assert "return 1" in source
    # ...and "could not run" must never be silently treated as a pass.
    assert "the native layer was NOT verified" in source
    assert "do not ship this package" in source


def test_the_packaging_flow_keeps_the_probe_out_of_the_package() -> None:
    source = PACKAGER.read_text(encoding="utf-8")
    # The probe writes its data root outside the package; the packaging flow
    # must not hand it a data root inside the package it just built.
    assert "--data-root" not in source
