"""The Rust gate's own counting logic.

``cargo test`` exits 0 when a target holds no tests, so "green" and "nothing was checked"
are the same exit code. This gate reads the per-target summaries instead, and these tests
feed it the shapes that matter -- including the one that was printed on the very first run
of the script: two ``0 passed; 0 failed; ... ok`` targets before the lib target's 18.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

CORE_ROOT = Path(__file__).resolve().parents[1] / "core"


def _load_gate_module():
    module_name = "_sora_shell_cargo_gate_test"
    script_path = CORE_ROOT / "scripts" / "shell_cargo_test.py"
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def test_a_real_run_counts_every_target_and_reports_no_empty_ones_as_zero() -> None:
    module = _load_gate_module()
    output = (
        "running 18 tests\n"
        "test result: ok. 18 passed; 0 failed; 0 ignored\n"
        "running 0 tests\n"
        "test result: ok. 0 passed; 0 failed; 0 ignored\n"
        "running 0 tests\n"
        "test result: ok. 0 passed; 0 failed; 0 ignored\n"
    )
    assert module.parse_cargo_summary(output) == (18, 0, 2)


def test_a_failing_target_is_counted_as_a_failure() -> None:
    module = _load_gate_module()
    output = "test result: FAILED. 17 passed; 1 failed; 0 ignored\n"
    assert module.parse_cargo_summary(output) == (17, 1, 0)


def test_output_with_no_summary_at_all_counts_nothing() -> None:
    """A compile error never prints a summary; that must not read as 0 == fine."""

    module = _load_gate_module()
    assert module.parse_cargo_summary("error[E0308]: mismatched types") == (0, 0, 0)
