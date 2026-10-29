"""Run the shell's Rust tests (provider allowlist, DPAPI secrets, Core supervision).

Run: uv run --project core --directory core python scripts/shell_cargo_test.py

Nothing in this repository gated the Rust side: the provider-config slice records
"cargo test: 18 passed" from a manual run in September, and since then the crate that
holds the env allowlist the shell injects, the DPAPI secret encoding, and the Core process
supervision has had no gate at all -- the same class as the browser journeys fixed in
§6.101/§6.102, one layer over.

Counting is not decoration. ``cargo test`` exits 0 when a target contains zero tests, so
a green run can mean "nothing was checked": the first run of this script printed
``0 passed; 0 failed; ... ok`` twice before the lib target's 18 showed up. The gate
therefore parses the per-target summaries and requires at least one test to have run.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from sora.subproc import run_bounded

ROOT = Path(__file__).resolve().parents[2]
CRATE = ROOT / "shell" / "src-tauri"
TIMEOUT_S = 1800
_RESULT = re.compile(r"test result: \w+\. (\d+) passed; (\d+) failed")

# Pin the scratch root before spawning anything, like every other gate script.
#
# Measured (2026-10-18): on this machine `tempfile.gettempdir()` falls back to
# `core/` because `%TEMP%` refuses file creation. `run_bounded` then writes its
# output capture there, and the compiler/linker it spawns inherits that TEMP --
# `link.exe` fails with `LNK1104: 无法打开文件 ...\lnk{...}.tmp`, and the gate
# reports CARGO_TEST_FAILED with exit 101 while `cargo test` run from a normal
# shell succeeds. The failure looks like a Rust build error and is not one.
#
# `tests/test_temp_root.py`'s predicate gate did not catch this script because it
# only looks for a script that creates a temporary root *itself*; this one
# delegates that to `run_bounded`, which the predicate does not follow.
from sora.scratch import pin_scratch_root_or_force  # noqa: E402

pin_scratch_root_or_force()



def parse_cargo_summary(output: str) -> tuple[int, int, int]:
    """Return (passed, failed, targets_with_no_tests) from ``cargo test`` output."""

    matches = _RESULT.findall(output)
    passed = sum(int(ok) for ok, _ in matches)
    failed = sum(int(bad) for _, bad in matches)
    empty_targets = sum(1 for ok, bad in matches if int(ok) + int(bad) == 0)
    return passed, failed, empty_targets


def main() -> int:
    if not (CRATE / "Cargo.toml").exists():
        print(f"{CRATE} not found; nothing to run")
        print("CARGO_TEST_SKIPPED")
        return 0
    cargo = shutil.which("cargo")
    if cargo is None:
        print("cargo not found on PATH; install the Rust toolchain to gate the shell")
        print("CARGO_TEST_SKIPPED")
        return 0

    result = run_bounded([cargo, "test"], cwd=CRATE, timeout_s=TIMEOUT_S)
    output = (result.stdout + result.stderr).strip()
    if result.timed_out:
        print(f"cargo test hit its {TIMEOUT_S}s deadline; the tree was stopped")
        print("CARGO_TEST_FAILED")
        return 1

    passed, failed, empty_targets = parse_cargo_summary(output)
    for line in output.splitlines():
        print("   " + line.encode("ascii", "backslashreplace").decode("ascii")[:180])

    if failed:
        print(f"cargo test reported {failed} failing test(s)")
        print("CARGO_TEST_FAILED")
        return 1
    if result.returncode != 0:
        print(f"cargo test failed with exit {result.returncode}")
        print("CARGO_TEST_FAILED")
        return 1
    if passed == 0:
        # Exit code 0 with nothing ran is the failure mode this gate exists to catch.
        print("cargo test ran but no test was counted -- refusing to call that a pass")
        print("CARGO_TEST_FAILED")
        return 1

    print(f"cargo test: {passed} passed, {empty_targets} empty target(s)")
    print("CARGO_TEST_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
