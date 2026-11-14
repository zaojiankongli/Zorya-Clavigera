"""Build a runnable portable package: shell exe + frozen Core + launchers (P-06).

Run:  uv run --project core python scripts/package_portable.py

Why this exists: "you package it, I test it" cannot be satisfied by a dev tree. The
release exe alone looks for core/dist/sora-core next to itself (see core_dir() in
shell/src-tauri/src/lib.rs); without it, it falls back to
`uv run --project <repo>/core python -m sora`, which works only on a machine that has
this dev environment. This script lays the files out the way the installed app expects,
so double-clicking the exe is a real test of the packaged product.

Written in Python rather than PowerShell on purpose: Windows PowerShell 5.1 reads a
.ps1 without a BOM as ANSI, so a script containing Chinese text (the README and the
launcher names) decodes into garbage and its here-string terminators disappear -- which
is exactly how the first attempt at this failed. Python writes UTF-8 explicitly.

Output: dist/sora-portable/ (git-ignored). Nothing here is installed or registered.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SHELL_EXE = REPO / "shell" / "src-tauri" / "target" / "release" / "sora-shell.exe"
CORE_DIR = REPO / "core" / "dist" / "sora-core"
#: 管理端是 Core 托管的网页，产物必须跟着 Core 走：冻结后 __file__ 在 _internal 里，
#: Core 找不到仓库内的 shell/dist，会把 /admin 报成 admin_not_built。
SHELL_DIST = REPO / "shell" / "dist"
DEFAULT_OUT = REPO / "dist" / "sora-portable"
#: The native self-check (P-54). It launches the PACKAGED app and reads its real
#: window styles, so a broken native layer cannot ship as "ready".
#:
#: It is a Python probe, not a PowerShell script: the first version compiled its
#: Win32 helpers with Add-Type, and CodeDom's temp directory (created with an
#: explicit ACL) is denied under this machine's venv python -- the one interpreter
#: that calls this script. ctypes needs no compiler, so the probe runs from here.
SELFCHECK_SCRIPT = REPO / "scripts" / "native_selfcheck.py"
SELFCHECK_LOG = REPO / "dist" / "native-selfcheck-packaging.txt"

#: 1) clean data root + the machine's real provider config, so the model works.
#: The config lives at %LOCALAPPDATA%\\Sora\\config\\provider-env.json -- the app's own
#: settings file, NOT an environment variable. A brand-new data root has no such file,
#: which is why the clean profile used to say "no model configured".
LAUNCHER_CLEAN_WITH_MODEL = """@echo off
rem Clean data root + this machine's provider config (model works, real data untouched).
set SORA_DATA_ROOT=%~dp0test-data
if not exist "%~dp0test-data\\config" mkdir "%~dp0test-data\\config"
set SRC=%LOCALAPPDATA%\\Sora\\config\\provider-env.json
set DST=%~dp0test-data\\config\\provider-env.json
if exist "%SRC%" copy /Y "%SRC%" "%DST%" >nul
start "" "%~dp0Sora.exe"
"""

#: 2) completely clean: no provider config at all (offline model only).
LAUNCHER_CLEAN = """@echo off
rem Completely clean: remove any imported provider config, keep the local data.
set SORA_DATA_ROOT=%~dp0test-data
set DST=%~dp0test-data\\config\\provider-env.json
if exist "%DST%" del /Q "%DST%"
start "" "%~dp0Sora.exe"
"""

#: 3) the real data root, exactly what a shipped install uses.
LAUNCHER_REAL = """@echo off
rem Real data root: %LOCALAPPDATA%\\Sora -- this is the install a user sees.
start "" "%~dp0Sora.exe"
"""

README = """早空 Sora —— 免安装测试包（P-06 实测用）

三个启动器，按需要选一个双击
  1-推荐-干净数据+真实模型.cmd
      数据写在本文件夹 test-data\\（不碰你现有数据），并把本机现有的模型配置
      （%LOCALAPPDATA%\\Sora\\config\\provider-env.json）复制进来，所以模型可用。
  2-干净数据-不连模型.cmd
      完全干净：没有任何模型配置，界面会显示「未配置模型」，只能用离线模型。
  3-真实数据.cmd
      直接用 %LOCALAPPDATA%\\Sora 里现有的数据（等于平时用的那个安装）。

为什么 2 号会显示「未配置模型」
  模型配置不是环境变量，是应用自己保存在数据根下的 config\\provider-env.json。
  干净档案里没有这个文件，所以显示未配置 —— 这不是读取失败，是新档案的正常状态。
  用 1 号启动器会把它复制进来；里面的密钥是 DPAPI 本机当前用户加密的，只在这台机器有效。

测试时请留意（这些就是要验证的东西）
  1. 窗口有没有出现？主窗 1100x760，标题「早空 Sora」。
      完全没有窗口 = P-01 那个问题复现了，请告诉我「双击后完全没反应」还是「有窗口但白屏」。
  2. 有没有弹窗？不该有。WebView2 档案目录不可写时，壳会回退到 <数据根>\\webview，
      并在界面顶部显示一条可关闭的说明（这是 P-07 的修复，看到它是正常的）。
  3. 连接状态是否变成 connected；发一条消息是否收到回复。
      （1 号用真实模型配置；2 号只有离线模型，也应当能回话。）
  4. 设置 → 隐私与保险库：能否看到数据库是否加密、有没有转换入口；锁定/解锁是否正常。
  5. 能不能切到悬浮窗；头像是否常驻、不反复重载。
  6. 退出后重开一次，是否仍然正常（第二次启动是最容易出问题的地方）。
7. 原生层可以机器自检：打包时已经自动跑过一遍（结果在仓库的
   dist\native-selfcheck-packaging.txt），也可以在仓库根目录再跑一次：
   uv run --project core python scripts\native_selfcheck.py --package <这个文件夹>
   它会启动这个包，量浮窗的无边框/常驻置顶/不占任务栏/穿透，并逐项给 PASS/FAIL。

出问题时要什么
  日志位置：
    干净测试 → 本文件夹 test-data\\logs
    真实数据 → %LOCALAPPDATA%\\Sora\\logs
  把 logs 文件夹（或里面最新的日志）发我，比截图更有用。

这个包里有什么
  Sora.exe                  壳（Rust + Vue，release 构建）
  core\\dist\\sora-core\\     冻结的 Core（PyInstaller onedir）
  不含：安装器、代码签名、开机自启 —— 这是免安装测试包，双击即跑。
"""


def run_native_selfcheck(package_dir: Path, *, timeout_s: int) -> int:
    """Measure the packaged app's native window layer (P-54).

    The self-check launches the PACKAGED exe and reads its real window styles:
    topmost, no taskbar button, click-through, drag. Its exit codes mean
    different things and must not be collapsed into one:

      0  every check ran and passed
      1  a check failed      -> the native layer is broken
      2  the reading was never taken (the probe could not be set up, or the app
         could not be launched) -- nobody measured anything
      3  the probe ran, but some checks were skipped (a dependency was missing)

    Exit 2 is NOT a pass. In the default mode the packaging still succeeds and
    says out loud that the native layer was NOT verified; in strict mode it
    fails, because the caller asked for the reading.
    """
    if not SELFCHECK_SCRIPT.exists():
        print("native self-check script is missing: " + str(SELFCHECK_SCRIPT), file=sys.stderr)
        return 2
    argv = [
        sys.executable,
        str(SELFCHECK_SCRIPT),
        "--package",
        str(package_dir),
        "--out",
        str(SELFCHECK_LOG),
    ]
    try:
        from sora.subproc import run_bounded
    except ImportError:
        # Plain `python scripts/package_portable.py` (no uv) still works: the
        # helper itself only needs the standard library.
        sys.path.insert(0, str(REPO / "core" / "src"))
        try:
            from sora.subproc import run_bounded
        except ImportError as exc:
            print("cannot run the native self-check: " + str(exc), file=sys.stderr)
            return 2
    result = run_bounded(argv, cwd=REPO, timeout_s=timeout_s)
    if result.timed_out:
        print(
            "native self-check timed out after " + str(timeout_s) + "s", file=sys.stderr
        )
        return 2
    for line in (result.stdout or "").strip().splitlines():
        print("  " + line)
    code = result.returncode
    if code == 0:
        print("native self-check: OK (" + str(SELFCHECK_LOG) + ")")
    elif code == 1:
        print("native self-check: FAILED -- the native layer is broken", file=sys.stderr)
    elif code == 2:
        print(
            "native self-check: could not run here -- nothing was measured",
            file=sys.stderr,
        )
    else:
        print("native self-check: partial -- some checks were skipped", file=sys.stderr)
    return code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help="output directory (default: dist/sora-portable)",
    )
    parser.add_argument(
        "--selfcheck",
        choices=("auto", "on", "off"),
        default="auto",
        help=(
            "run the native self-check against the package that was just built: "
            "auto (default) runs it and reports, on requires it to pass, off skips it"
        ),
    )
    parser.add_argument(
        "--selfcheck-timeout",
        type=int,
        default=300,
        help="seconds the native self-check may take (default: 300)",
    )
    args = parser.parse_args(argv)
    out: Path = args.out.resolve()

    missing = [str(p) for p in (SHELL_EXE, CORE_DIR / "sora-core.exe") if not p.exists()]
    if missing:
        for path in missing:
            print(f"missing build output: {path}", file=sys.stderr)
        print(
            "build first:\n"
            "  cd shell; pnpm tauri build\n"
            "  cd core; powershell -NoProfile -ExecutionPolicy Bypass "
            "-File scripts/build_core_exe.ps1",
            file=sys.stderr,
        )
        return 1

    # Rebuild in place but NEVER delete test-data: that is the tester's data from a
    # previous run, and silently wiping it would look like a bug in the product.
    out.mkdir(parents=True, exist_ok=True)
    for stale in out.iterdir():
        if stale.name == "test-data":
            continue
        if stale.is_dir():
            shutil.rmtree(stale, ignore_errors=False)
        else:
            stale.unlink()
    (out / "core" / "dist").mkdir(parents=True, exist_ok=True)

    shutil.copy2(SHELL_EXE, out / "Sora.exe")
    shutil.copytree(CORE_DIR, out / "core" / "dist" / "sora-core")
    if not (SHELL_DIST / "admin.html").is_file():
        raise SystemExit(
            "shell/dist/admin.html is missing; run pnpm build in shell/ before packaging"
        )
    # dirs_exist_ok：重复打包时目标可能已经有上一轮的 admin-dist。
    shutil.copytree(
        SHELL_DIST,
        out / "core" / "dist" / "sora-core" / "admin-dist",
        dirs_exist_ok=True,
    )

    (out / "1-推荐-干净数据+真实模型.cmd").write_text(
        LAUNCHER_CLEAN_WITH_MODEL, encoding="ascii", errors="strict"
    )
    (out / "2-干净数据-不连模型.cmd").write_text(
        LAUNCHER_CLEAN, encoding="ascii", errors="strict"
    )
    (out / "3-真实数据.cmd").write_text(
        LAUNCHER_REAL, encoding="ascii", errors="strict"
    )
    (out / "README-先读我.txt").write_text(README, encoding="utf-8")

    total = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    print(f"package ready: {out}")
    for entry in sorted(out.iterdir()):
        kind = "dir " if entry.is_dir() else "file"
        print(f"  {kind} {entry.name}")
    frozen_exe = out / "core" / "dist" / "sora-core" / "sora-core.exe"
    print(f"  frozen core: {frozen_exe.stat().st_size} bytes")
    print(f"  total bytes: {total}")

    # The native layer is part of the product, so it is measured on the package
    # that was just built -- not on a dev build. "Could not run" and "ran and
    # failed" are kept apart: only the second one blocks the package.
    if args.selfcheck != "off":
        code = run_native_selfcheck(out, timeout_s=args.selfcheck_timeout)
        if code == 1:
            print(
                "the native layer failed its self-check -- do not ship this package",
                file=sys.stderr,
            )
            return 1
        if code == 2:
            print(
                "the native layer was NOT verified (the self-check could not run here)",
                file=sys.stderr,
            )
            if args.selfcheck == "on":
                return 2
        elif code == 3:
            print(
                "the native layer was only PARTIALLY verified (some checks skipped)",
                file=sys.stderr,
            )
            if args.selfcheck == "on":
                return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
