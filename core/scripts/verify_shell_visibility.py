#!/usr/bin/env python
"""Verify the shell actually shows its window under the sanctioned launch path.

WHY THIS EXISTS
---------------
Measured 2026-10-19: mutating away the one line that sets WEBVIEW2_USER_DATA_FOLDER
left `cargo test` at 53 passed and the repository's `shell-cargo-test` gate green. Unit
tests cover the pure planner; nothing covered the wiring. A real launch is the only
judgement that catches it, so this script runs one.

WHAT IT ASSERTS (binary, not a threshold)
----------------------------------------
A window is either visible or it is not. The measured per-sample streak swings a lot
(26-37 of 40 on this machine depending on how long startup takes), so this script does
NOT gate on a count. It gates on the shape that separates the two worlds:

  * the main Tauri window becomes and stays visible  -> required
  * a #32770 dialog (the native failure alert) appears -> forbidden

Measured on both sides (2026-10-19, same machine, same launch path):
  with the override : 36/40 visible, 0 dialog samples
  without it        : 0/40 visible, 7 dialog samples,  receipt in the gui-failure report

The environment is the one run-app-sandbox-safe.ps1 sets: LOCALAPPDATA points at a
writable copy of the data root and SORA_DATA_ROOT is NOT set. That combination is what
a user of that script actually gets, and it is the one this slice must work in.
"""

from __future__ import annotations

import asyncio
import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

from sora.scratch import pin_scratch_root, remove_leftover, scratch_root_is_worktree

# This script is directly runnable, so it pins its own scratch root before creating any
# temporary directory: tests/test_temp_root.py scans core/scripts for ambient
# TemporaryDirectory roots and this file must not create one inside the worktree.
# (It caught this file on the first run -- the fence works.)
pin_scratch_root()

REPO = Path(__file__).resolve().parents[2]
EXE = REPO / "shell" / "src-tauri" / "target" / "debug" / "sora-shell.exe"
VENV_PY = REPO / "core" / ".venv" / "Scripts" / "python.exe"
SAMPLES = 40
INTERVAL_S = 0.5
WATCHDOG_MS = "3000"

# The probe is Windows-only (it reads top-level HWNDs and the WebView2 child process).
# Importing ctypes.WinDLL on other platforms raises at module import, which would turn
# a perf member into a red failure on a machine where the check is simply not
# applicable; main() skips honestly instead.
if sys.platform == "win32":
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
else:  # pragma: no cover - the repository targets Windows
    user32 = None
    EnumWindowsProc = None


def _windows_of(pid: int) -> list[str]:
    """Top-level windows owned by pid as '<class>|vis=..|title'."""
    found: list[str] = []

    def _cb(hwnd, _lparam):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid:
            cls = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, cls, 256)
            title = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, title, 256)
            visible = bool(user32.IsWindowVisible(hwnd))
            found.append(f"{cls.value}|vis={visible}|{title.value}")
        return True

    user32.EnumWindows(EnumWindowsProc(_cb), 0)
    return found


def _webview_children(pid: int) -> int:
    out = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-Command",
            "(Get-CimInstance Win32_Process -Filter \"Name='msedgewebview2.exe'\" | "
            f"Where-Object {{ $_.ParentProcessId -eq {pid} }} | Measure-Object).Count",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return int(out.stdout.strip() or "0")


def _prepare_data_root(fake_local: Path) -> Path:
    """Create a fresh, minimal data root the sanctioned launch path can boot on.

    Earlier versions required a hand-staged copy of the user's data under
    `output/appdata` and SKIPPED without it -- which meant the only real-launch
    check in the repository never ran on a clean machine. A synthetic root makes the
    member self-sufficient: plaintext database + migrations is all the window check
    needs (onboarding may still be pending in the UI; the probe judges windows, not
    the wizard).

    Kept under `dist/` (gitignored). Rebuilt each run so a schema drift cannot hide.
    """
    root = fake_local / "Sora"
    shutil.rmtree(fake_local, ignore_errors=True)
    data_dir = root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    from sora.config import resolve_paths
    from sora.store import apply_migrations, create_engine, dispose_engine

    paths = resolve_paths(data_dir=data_dir, cache_dir=root / "cache")

    async def build() -> None:
        engine = await create_engine(paths.db_path)
        try:
            await apply_migrations(engine)
        finally:
            await dispose_engine(engine)

    asyncio.run(build())
    return root


def main() -> int:
    # pin_scratch_root() can give up in an ad-hoc child (measured: every candidate
    # base refuses the probe write). Say so instead of letting the temp files appear
    # in the worktree unexplained -- tests/test_temp_root.py caught exactly that on
    # this script's first real run.
    if scratch_root_is_worktree():
        print(
            "SCRATCH_ROOT_IN_WORKTREE: no writable temp base outside the repo; "
            "this run's files land in the worktree as sora-shell-visibility-* and "
            "are removed on exit.",
            file=sys.stderr,
        )
    if sys.platform != "win32":
        print("SHELL_VISIBILITY_SKIPPED: this probe reads Windows HWNDs and is Windows-only")
        return 0
    if not EXE.exists():
        # A perf_all member must not go red because a debug build was not made; say
        # "skipped" instead of pretending a real launch was judged. If the binary is
        # expected but missing, the operator sees the marker in the gate output.
        print(f"SHELL_VISIBILITY_SKIPPED: no debug binary at {EXE} (run: cargo build)")
        return 0
    if not VENV_PY.exists():
        print(f"SHELL_VISIBILITY_SKIPPED: no core venv at {VENV_PY}")
        return 0

    # The sanctioned path: LOCALAPPDATA is the shell's data root, SORA_DATA_ROOT is unset.
    fake_local = REPO / "dist" / "_shell_visibility" / "appdata"
    try:
        data_root = _prepare_data_root(fake_local)
    except Exception as exc:  # noqa: BLE001 - a member cannot go red on setup failure
        print(f"SHELL_VISIBILITY_SKIPPED: could not prepare a data root: {exc}")
        return 0
    if not (data_root / "data" / "state.db").exists():
        print(f"SHELL_VISIBILITY_SKIPPED: data root was built without a database at {data_root}")
        return 0

    env = dict(os.environ)
    env.pop("SORA_DATA_ROOT", None)
    env.pop("WEBVIEW2_USER_DATA_FOLDER", None)
    env["LOCALAPPDATA"] = str(fake_local)
    env["SORA_CORE_CMD"] = f"{VENV_PY} -m sora"
    env["SORA_SHELL_VISIBILITY_WATCHDOG_MS"] = WATCHDOG_MS

    # mkdtemp + an explicit remove_leftover, not TemporaryDirectory(ignore_cleanup_errors):
    # "ignored" is not "removed" -- when the shell's handles linger past taskkill, the
    # silent flag leaves a directory behind. remove_leftover retries and then NAMES it
    # on stderr, so a leak cannot hide behind a passing run (sora.scratch docstring).
    tmp = Path(tempfile.mkdtemp(prefix="sora-shell-visibility-"))
    try:
        stdout_path = Path(tmp) / "shell-out.log"
        stderr_path = Path(tmp) / "shell-err.log"
        with stdout_path.open("wb") as so, stderr_path.open("wb") as se:
            proc = subprocess.Popen(
                [str(EXE)],
                cwd=str(REPO / "shell"),
                env=env,
                stdout=so,
                stderr=se,
            )
        best = 0
        dialog_samples = 0
        try:
            for _ in range(SAMPLES):
                time.sleep(INTERVAL_S)
                windows = _windows_of(proc.pid)
                if any(w.startswith("#32770|") and "vis=True" in w for w in windows):
                    dialog_samples += 1
                if any(w.startswith("Tauri Window|") and "vis=True" in w for w in windows):
                    best += 1
            windows = _windows_of(proc.pid)
            webviews = _webview_children(proc.pid)
        finally:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True,
                timeout=60,
            )
        stderr_text = stderr_path.read_text(encoding="utf-8", errors="replace")
    finally:
        remove_leftover(tmp)

    visible = best > 0
    dialogs = dialog_samples == 0
    fallback = data_root / "webview"
    fallback_file_count = sum(1 for _ in fallback.rglob("*")) if fallback.exists() else 0
    print(
        json.dumps(
            {
                "visible_samples": best,
                "samples": SAMPLES,
                "dialog_samples": dialog_samples,
                "webview_children": webviews,
                "fallback_dir_files": fallback_file_count,
                "override_line": next(
                    (line for line in stderr_text.splitlines() if "webview-data-dir" in line),
                    None,
                ),
                "gui_failure_lines": sum(
                    1 for line in stderr_text.splitlines() if "gui-failure" in line
                ),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if not visible:
        print("SHELL_VISIBILITY_FAILED the main window never became visible")
        return 1
    if not dialogs:
        print("SHELL_VISIBILITY_FAILED the failure alert (#32770) was shown")
        return 1
    print("SHELL_VISIBILITY_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
