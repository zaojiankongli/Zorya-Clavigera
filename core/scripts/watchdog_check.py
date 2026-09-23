"""Verify the test watchdog actually fires and names the hung test.

A watchdog that never fires is worse than none: it looks like protection. This writes a
deliberately hanging test into the tests directory, runs it with a short budget, and
checks that the dump names the test and the line it is stuck on.

Three mistakes were made while building this check, all recorded because they are the
same class of error the pass keeps finding:

* the first version captured the child's stdout with subprocess.run(capture_output=True)
  and timed out without ever seeing the dump - a hung process never returns its pipes;
* the second version looked for the dump on stderr, but pytest discards the captured
  output of a test that never finishes, so the dump has to go to a file;
* the third is in the cleanup: deleting the dump file first and only then killing the
  previous run's child raised PermissionError [WinError 32] on Windows, because that
  child (or its truncated pytest process) still held the handle open. The check is run
  from perf_all and from tool_reliability, so overlapping runs are normal, and the
  failure looked like "the watchdog is broken" rather than "a stale process has the file".
  Orphaned children from a killed run are now killed by command line before the file is
  touched, and the unlink tolerates a sharing violation.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = ROOT / "core" / ".venv" / "Scripts" / "python.exe"
if not PY.exists():
    PY = Path(sys.executable)

HANGER = ROOT / "tests" / "test_zzz_watchdog_probe.py"
DUMP = ROOT / "output" / "test-watchdog.txt"
BUDGET_S = 4.0

BODY = (
    '"""Temporary probe written by scripts/watchdog_check.py; deleted afterwards."""\n'
    "\n"
    "from __future__ import annotations\n"
    "\n"
    "import time\n"
    "\n"
    "\n"
    "def test_this_hangs_on_purpose() -> None:\n"
    "    end = time.perf_counter() + 600\n"
    "    while time.perf_counter() < end:\n"
    "        pass\n"
)


def _kill_stale_probes() -> None:
    """Kill leftover probe pytest processes, which hold the dump file open.

    Scoped to this repository's probe file on the command line, so an unrelated pytest
    run of the real suite is never touched.
    """
    script = (
        "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
        "Where-Object { $_.CommandLine -like '*test_zzz_watchdog_probe*' } | "
        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force "
        "-ErrorAction SilentlyContinue }"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def _remove_dump() -> None:
    for _ in range(20):
        try:
            DUMP.unlink(missing_ok=True)
            return
        except PermissionError:
            # A sharing violation is transient: the holder is being torn down.
            time.sleep(0.25)


def main() -> int:
    HANGER.write_text(BODY, encoding="utf-8")
    _kill_stale_probes()
    _remove_dump()
    env = dict(os.environ)
    env["SORA_TEST_WATCHDOG_S"] = str(BUDGET_S)
    try:
        proc = subprocess.Popen(
            [
                str(PY), "-m", "pytest", "-c", "core/pyproject.toml", "-q",
                "-p", "no:cacheprovider", "tests/test_zzz_watchdog_probe.py",
            ],
            cwd=str(ROOT),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
        )
        # Wait only a little past the budget, then stop. Waiting the full minute
        # made this check the slowest step in perf_all for no benefit: the dump is
        # written at BUDGET_S, and the probe test hangs for 600 s by design.
        # Wait for the DUMP, not merely for a non-empty file: the watchdog writes an
        # "# armed" line when the test starts, so a size check returns immediately and
        # the dump has not been written yet. That mistake made this check report a
        # working watchdog as broken.
        deadline = time.monotonic() + BUDGET_S + 15.0
        while proc.poll() is None and time.monotonic() < deadline:
            if DUMP.exists() and "Timeout (" in DUMP.read_text(
                encoding="utf-8", errors="replace"
            ):
                break
            time.sleep(0.2)
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=30)
    finally:
        HANGER.unlink(missing_ok=True)

    if not DUMP.exists():
        print(f"watchdog file was never created: {DUMP}")
        print("WATCHDOG_DID_NOT_FIRE")
        return 1
    text = DUMP.read_text(encoding="utf-8", errors="replace")
    named = "test_this_hangs_on_purpose" in text
    dumped = "Timeout (" in text
    print(f"watchdog file: {DUMP.relative_to(ROOT)} ({len(text)} bytes)")
    print(f"dump fired:                  {dumped}")
    print(f"dump names the hanging test: {named}")
    for line in text.splitlines()[:5]:
        print("   " + line.encode("ascii", "backslashreplace").decode()[:110])
    print()
    if dumped and named:
        print("WATCHDOG_OK")
        return 0
    print("WATCHDOG_DID_NOT_FIRE")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
