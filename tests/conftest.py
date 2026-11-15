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
    try:
        root.mkdir(parents=True, exist_ok=True)
        # 探针名按进程唯一：探针路径跨进程共享，并发 pytest 会话共用同一
        # TEMP 时，A 先 unlink、B 的 unlink 撞 FileNotFoundError（OSError
        # 子类）会把 B 的「守卫失效」伪装成「目标不可写」——静默放弃重定向
        # 后 tmp_path 与 SQLite spill 全部落回仓库，表现为 CANTOPEN 且没有
        # 任何信息指向这里。
        probe = root / f"probe-{os.getpid()}"
        probe.write_bytes(b"")
        probe.unlink()
    except OSError as exc:
        # 无法证明重定向目标可写：保持 temp 处理原样。探测失败不能让
        # conftest 的导入期崩溃——那会让整个测试会话一个用例都收不起来。
        # 但失效必须是**可读的**：后续 tmp_path / SQLite 失败时无从判断
        # 守卫为何没有生效。导入期的 print 在默认捕获下会被丢弃（只在收集
        # 阶段出错时才回显），所以原因先记下来，到 unconfigure 再一起说。
        global _SCRATCH_SKIP_REASON
        _SCRATCH_SKIP_REASON = f"{root}: {type(exc).__name__}: {exc}"
        return None
    os.environ["TEMP"] = os.environ["TMP"] = str(root)
    tempfile.tempdir = str(root)
    return root


# 会话结束时的还原基线：必须在 `_pin_scratch_root()` 改写之前取，否则
# 记下的是重定向后的值，unconfigure 里的还原只是把同一个值再写一遍。
_ORIGINAL_TEMP_ENV = {name: os.environ.get(name) for name in ("TEMP", "TMP")}
_ORIGINAL_TEMPDIR = tempfile.tempdir
# 重定向没生效时的原因，留给 unconfigure 报告（导入期的 print 会被捕获丢弃）。
_SCRATCH_SKIP_REASON: str | None = None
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
    if _SCRATCH_SKIP_REASON is not None:
        print(f"SCRATCH_REDIRECT_SKIPPED: {_SCRATCH_SKIP_REASON}")
    _check_for_surviving_temp_probes()
    # 探针重定向随会话结束还原；tempfile.tempdir 恢复到导入前的值。
    for name, original in _ORIGINAL_TEMP_ENV.items():
        if original is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = original
    tempfile.tempdir = _ORIGINAL_TEMPDIR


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
                encoding="utf-8",
                errors="replace",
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
            # 先停掉 repeat dump，再写任何东西。repeat 的内部线程与本定时器在
            # 同一时刻（2 x seconds）被调度：一个不带 GIL 直接写 fd，一个带着
            # GIL 走 TextIOWrapper 写同一份文件，两条线程并发写同一个文件
            # 在 Windows 上实测以 0xC0000005 访问冲突收场（全量套件负载下
            # 两次、单跑十二次零失败）。cancel 会等内部线程退完，写者只剩
            # 本定时器一个；4 秒那次 dump 不受影响，照常留下证据。
            #
            # 这一步与下面三段同一条纪律：它通往 os._exit，抛出去或卡住都会让
            # 本门以「永不返回」的方式失败，而这是本模块明确排除的失败方式。
            try:
                faulthandler.cancel_dump_traceback_later()
            except Exception:  # noqa: BLE001 - 下面三段照走
                pass
            # Runs on the timer thread, after pytest has redirected both
            # `sys.stderr` and fd 2 to its capture files -- measured: writing to
            # either produces nothing the caller can see, because `os._exit`
            # skips the flush. So the FILE is the report, and it is the one
            # channel that survives a killed run (the reason this module writes
            # dumps to a file in the first place).
            #
            # 三段各自兜底：marker 写不进也要 dump，dump 崩了也要在 fd 2 上
            # 留一句——不能因为第一段失败就把后面「为什么没有 dump」的说明
            # 全部跳掉。
            try:
                handle.write(
                    f"\n# HARD DEADLINE after {seconds * 2:g}s in {item.nodeid}\n"
                    f"# the stack above is where it was stuck\n"
                    f"# exit code: {EXIT_WATCHDOG}\n"
                )
                handle.flush()
            except Exception:  # noqa: BLE001 - 下一段照走
                pass
            try:
                faulthandler.dump_traceback(file=handle)
                handle.flush()
            except Exception:  # noqa: BLE001 - 下一段照走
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
            # os._exit 跳过 pytest_unconfigure：硬退出的这次运行不做残留探针
            # 报告，也不关 handle。这是有意为之——超时进程的当务之急是终止，
            # 证据（dump 文件）已经在上面写完。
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
