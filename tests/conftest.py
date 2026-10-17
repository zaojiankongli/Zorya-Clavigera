"""Shared test configuration.

The suite has hung twice (rounds 3 and 32): the process stayed alive with CPU frozen
and no output, and the run had to be killed after an hour. In both cases the hanging
test was unknown.

pytest-timeout is not installed, so this uses the standard library in two stages:

1. at N seconds, `faulthandler` dumps every thread's stack -- that names the test and
   the line it is stuck on;
2. at 2N seconds, the process exits with :data:`EXIT_WATCHDOG`.

Stage 2 exists because stage 1 alone leaves "never returns" as a failure mode, which
AGENTS.md forbids for a gate. A dump only helps if someone notices and kills the run;
the two real hangs both cost about an hour before anyone did.

Three details matter, all learned by testing the watchdog rather than assuming it:

* the dump goes to a FILE, not to stderr. pytest captures output per test and discards
  the capture of a test that never finishes, so a stderr dump is lost on kill. Writing
  to a file means the dump survives no matter how the run ends;
* the file is truncated once per session, so it holds the current run's dumps only;
* the deadline is 2N, not N, so the dump is always written before the exit. The file
  says *what* was stuck; the exit code says *that* it was stuck.

Set SORA_TEST_WATCHDOG_S=0 to disable both, or another number of seconds to change the
budget. The dump path is reported at the start of a run so it can be found quickly.
"""

from __future__ import annotations

import faulthandler
import os
import tempfile
import threading
from pathlib import Path

import pytest

pytest_plugins = ("pytest_asyncio",)

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRATCH_DIR_NAME = "sora-test-scratch"

# Distinct from pytest's own codes (0 ok, 1 tests failed, 2 interrupted, 3 internal
# error, 4 usage, 5 no tests collected) so a wrapper can tell "the suite failed" from
# "the suite never finished". 99 is used by nothing else here.
EXIT_WATCHDOG = 99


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
    """Arm a stack dump, and a hard deadline, for the duration of each test.

    Two separate mechanisms, because they answer different questions:

    * `dump_traceback_later` fires at ``seconds`` and writes every thread's stack
      to WATCHDOG_FILE. That names the hung test and the line it is stuck on. It
      does **not** stop anything -- the process keeps running.
    * a `threading.Timer` fires at ``2 x seconds`` and exits the process with
      :data:`EXIT_WATCHDOG` after writing a marker. This is the part that makes
      "never returns" impossible.

    The second one exists because the first is not enough. AGENTS.md: 门自己不能有
    "永不返回"这个失败方式. A dump is only useful if someone reads the file after
    killing the run by hand, and the two real hangs (rounds 3 and 32) both cost
    about an hour before anyone did. ``os._exit`` is blunt -- it skips teardown --
    but the alternative failure mode is a CI job that never finishes, and the
    dump has already been written by then, so the evidence survives.

    The deadline is twice the dump budget, so the dump always lands first: the
    file explains *what* was stuck, the exit code says *that* it was stuck.
    """

    handle = getattr(item.config, "_sora_watchdog_handle", None)
    seconds = getattr(item.config, "_sora_watchdog_s", 0.0)
    armed = handle is not None and seconds > 0
    timer: threading.Timer | None = None
    if armed:
        handle.write(f"# armed for {item.nodeid} ({seconds:g}s)\n")
        handle.flush()
        faulthandler.dump_traceback_later(seconds, repeat=True, file=handle)

        def _deadline() -> None:
            # Runs on the timer thread, after pytest has redirected both
            # `sys.stderr` and fd 2 to its capture files -- measured: writing to
            # either produces nothing the caller can see, because `os._exit`
            # skips the flush. So the FILE is the report, and it is the one
            # channel that survives a killed run (the reason this module writes
            # dumps to a file in the first place).
            try:
                handle.write(
                    f"\n# HARD DEADLINE after {seconds * 2:g}s in {item.nodeid}\n"
                    f"# the stack above is where it was stuck\n"
                    f"# exit code: {EXIT_WATCHDOG}\n"
                )
                handle.flush()
                faulthandler.dump_traceback(file=handle)
                handle.flush()
            except Exception:  # noqa: BLE001 - the exit below is the point
                pass
            # Best effort: reach the real terminal if this process still owns one.
            # Harmless when it does not (captured runs), which is the common case.
            for fd in (2, 1):
                try:
                    os.write(
                        fd,
                        (
                            f"\nWATCHDOG_TIMEOUT: {item.nodeid} exceeded"
                            f" {seconds * 2:g}s; stack dumped to {WATCHDOG_FILE}\n"
                        ).encode("utf-8", "replace"),
                    )
                    break
                except OSError:
                    continue
            os._exit(EXIT_WATCHDOG)

        timer = threading.Timer(seconds * 2, _deadline)
        timer.daemon = True
        timer.start()
    try:
        yield
    finally:
        if armed:
            faulthandler.cancel_dump_traceback_later()
        if timer is not None:
            timer.cancel()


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
