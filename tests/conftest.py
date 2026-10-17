"""Shared test configuration.

The suite has hung twice (rounds 3 and 32): the process stayed alive with CPU frozen
and no output, and the run had to be killed after an hour. In both cases the hanging
test was unknown.

pytest-timeout is not installed, so this uses faulthandler from the standard library:
if a test is still running after N seconds, dump every thread's stack. The dump names
the test and the line it is stuck on.

Two details matter, both learned by testing the watchdog rather than assuming it:

* the dump goes to a FILE, not to stderr. pytest captures output per test and discards
  the capture of a test that never finishes, so a stderr dump is lost on kill. Writing
  to a file means the dump survives no matter how the run ends;
* the file is truncated once per session, so it holds the current run's dumps only.

Set SORA_TEST_WATCHDOG_S=0 to disable it, or another number of seconds to change the
budget. The dump path is reported at the start of a run so it can be found quickly.
"""

from __future__ import annotations

import faulthandler
import os
import tempfile
from pathlib import Path

import pytest

pytest_plugins = ("pytest_asyncio",)

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRATCH_DIR_NAME = "sora-test-scratch"


def _scratch_root_is_worktree() -> bool:
    current = Path(tempfile.gettempdir()).resolve()
    return current == REPO_ROOT or REPO_ROOT in current.parents


def _pin_scratch_root() -> Path | None:
    """Move the scratch root out of the worktree when the platform temp dir is unusable.

    CPython chooses a temp dir by creating a file in each candidate. When every
    candidate refuses that - on this machine a sandboxed child may create
    directories inside %TEMP% but not files there - it falls back to os.curdir, so
    tmp_path and every TemporaryDirectory land inside the repository (817 MB of
    pytest-of-<user>/ once accumulated there), and SQLite's bulk-write spill file
    fails with SQLITE_CANTOPEN. A directory created by this process under the
    original temp root does accept file creation, so both go there.

    SORA_TEST_SCRATCH_GUARD=off skips the redirect, which is how the negative
    control shows the guard is not decoration.
    """
    if os.environ.get("SORA_TEST_SCRATCH_GUARD", "").strip().lower() == "off":
        return None
    if not _scratch_root_is_worktree():
        return None
    base = Path(
        os.environ.get("SORA_TEST_TMP")
        or os.environ.get("TEMP")
        or os.environ.get("TMP")
        or str(Path.home())
    )
    root = base / SCRATCH_DIR_NAME
    root.mkdir(parents=True, exist_ok=True)
    probe = root / "probe"
    probe.write_bytes(b"")
    probe.unlink()
    os.environ["TEMP"] = os.environ["TMP"] = str(root)
    tempfile.tempdir = str(root)
    return root


PINNED_SCRATCH_ROOT = _pin_scratch_root()


# Per-test budget. The whole suite runs in about 200 s and the slowest individual test
# is well under 30 s, so 120 s is far above any legitimate test and far below "an hour
# of nothing".
DEFAULT_WATCHDOG_S = 120.0

DEFAULT_WATCHDOG_FILE = Path(__file__).resolve().parents[1] / "output" / "test-watchdog.txt"
WATCHDOG_FILE = Path(os.environ.get("SORA_TEST_WATCHDOG_PATH", DEFAULT_WATCHDOG_FILE)).resolve()


def _watchdog_seconds() -> float:
    raw = os.environ.get("SORA_TEST_WATCHDOG_S", "")
    if not raw:
        return DEFAULT_WATCHDOG_S
    try:
        return max(0.0, float(raw))
    except ValueError:
        return DEFAULT_WATCHDOG_S


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def pytest_configure(config: pytest.Config) -> None:
    seconds = _watchdog_seconds()
    if seconds <= 0:
        return
    WATCHDOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    # Truncate once per session; the handle stays open for the whole run.
    config._sora_watchdog_handle = WATCHDOG_FILE.open("w", encoding="utf-8")  # noqa: SLF001
    config._sora_watchdog_s = seconds  # noqa: SLF001


def pytest_unconfigure(config: pytest.Config) -> None:
    handle = getattr(config, "_sora_watchdog_handle", None)
    if handle is not None:
        faulthandler.cancel_dump_traceback_later()
        handle.close()
    _check_for_surviving_temp_probes()


def _check_for_surviving_temp_probes() -> None:
    """Report a `tmp*` probe that survived this session -- the only sound moment.

    `tests/test_temp_root.py` cannot decide whether a `tmp*` file in the worktree
    is litter: a live probe and a leftover are the same bytes on disk, and the
    difference is which process owns it. Five attempts to tell them apart from
    inside a running test all failed (recorded in that module). This hook runs
    after this session's processes have exited, so any `tmp*` file still here has
    no live owner and is, unambiguously, litter.

    **This cannot fail the run.** `pytest_unconfigure` runs after the exit status
    is already decided, so a raise here would not change it -- the value is the
    printed message, which names the files at the one point where naming them is
    trustworthy. Do not describe this as a gate that fails the suite; it is a
    report, and the difference matters to whoever reads the next failure.

    Skipped when another pytest is running: its probes are not ours to judge, and
    we cannot tell whose files these are.
    """

    if os.environ.get("SORA_TEST_SCRATCH_GUARD", "").strip().lower() == "off":
        return
    roots = (REPO_ROOT, REPO_ROOT / "core")
    survivors: list[str] = []
    for root in roots:
        if not root.is_dir():
            continue
        for path in root.glob("tmp*"):
            if path.is_file():
                survivors.append(str(path.relative_to(REPO_ROOT)))
    if not survivors:
        return
    # Another session's probe is not ours to report; only a *survivor* matters,
    # and we cannot see whether a concurrent run still owns its files.
    if _concurrent_pytest_running():
        return
    print(
        "\nSCRATCH_PROBE_SURVIVED: this session left temp-dir probes in the"
        f" worktree: {sorted(set(survivors))}\n"
        "  A `tmpXXXXXX` file under the repository means CPython's temp root fell"
        " back to os.curdir, which also puts pytest's tmp_path, every"
        " TemporaryDirectory, and SQLite's spill file inside the repo.\n"
        "  See tests/conftest.py::_pin_scratch_root and"
        " docs/compose/spec/scratch-probe-files-not-dirs-20261017.md"
    )


def _concurrent_pytest_running() -> bool:
    """True when another pytest process is alive and may own the probe files.

    Returns True on any failure to determine this, so the check errs toward not
    reporting -- a warning that fires during ordinary concurrent work would be
    ignored, and then it would stop being read at all.
    """

    try:
        import psutil  # noqa: PLC0415
    except ImportError:
        try:
            import subprocess  # noqa: PLC0415

            out = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "(Get-CimInstance Win32_Process -Filter \"Name='python.exe'\""
                    " | Where-Object { $_.CommandLine -match 'pytest' }).Count",
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            return int(out.stdout.strip() or "0") > 1
        except Exception:  # noqa: BLE001 - cannot tell, so do not report
            return True
    try:
        mine = os.getpid()
        return any(
            p.pid != mine and "pytest" in " ".join(p.cmdline())
            for p in psutil.process_iter(["pid", "cmdline"])
        )
    except Exception:  # noqa: BLE001 - cannot tell, so do not report
        return True


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item, nextitem):  # noqa: ANN001, ANN201
    """Arm a stack dump for the duration of each test.

    dump_traceback_later fires only if the process is still alive when it expires, so
    a normal test cancels it and nothing is written. A hung test lets it fire, and the
    dump lands in WATCHDOG_FILE where a killed run cannot lose it.
    """
    handle = getattr(item.config, "_sora_watchdog_handle", None)
    seconds = getattr(item.config, "_sora_watchdog_s", 0.0)
    armed = handle is not None and seconds > 0
    if armed:
        handle.write(f"# armed for {item.nodeid} ({seconds:g}s)\n")
        handle.flush()
        faulthandler.dump_traceback_later(seconds, repeat=True, file=handle)
    try:
        yield
    finally:
        if armed:
            faulthandler.cancel_dump_traceback_later()


@pytest.fixture(autouse=True)
def _isolate_provider_env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep every test away from the developer machine's provider config file.

    `provider_env_file_settings()` reads `<data root>/config/provider-env.json`,
    which on a configured machine holds REAL credentials — without this fixture
    "no provider configured" tests fail and provider evaluations could fire
    real network requests from the suite. SORA_DATA_ROOT is only consumed by
    that path resolution, so pointing it at a per-test directory is inert for
    everything else; tests that need a config file set it themselves and
    thereby override this fixture.
    """
    monkeypatch.setenv("SORA_DATA_ROOT", str(tmp_path / "sora-data-root"))
