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
from pathlib import Path

import pytest

pytest_plugins = ("pytest_asyncio",)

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
