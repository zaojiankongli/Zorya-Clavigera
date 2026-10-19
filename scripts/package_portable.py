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

import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SHELL_EXE = REPO / "shell" / "src-tauri" / "target" / "release" / "sora-shell.exe"
CORE_DIR = REPO / "core" / "dist" / "sora-core"
OUT = REPO / "dist" / "sora-portable"

LAUNCHER_REAL = """@echo off
rem Real data root: %LOCALAPPDATA%\\Sora -- the install a user sees.
start "" "%~dp0Sora.exe"
"""

LAUNCHER_CLEAN = """@echo off
rem Clean test: data root = test-data\\ inside this folder. Delete the folder to reset.
set SORA_DATA_ROOT=%~dp0test-data
start "" "%~dp0Sora.exe"
"""

README = """早空 Sora —— 免安装测试包（P-06 实测用）

怎么启动
  A. 双击「1-用干净测试数据启动.cmd」  ← 建议先用这个：数据落在本文件夹 test-data\\ 里，
     不影响你现在已有的数据；想重来就删掉 test-data 文件夹。
  B. 双击「2-用真实数据启动.cmd」      ← 用 %LOCALAPPDATA%\\Sora 里现有的数据。

测试时请留意（这些就是要验证的东西）
  1. 窗口有没有出现？主窗 1100x760，标题「早空 Sora」。
     完全没有窗口 = P-01 那个问题复现了，请告诉我「双击后完全没反应」还是「有窗口但白屏」。
  2. 有没有弹窗？不该有。WebView2 档案目录不可写时，壳会退回到 <数据根>\\webview，
     并在界面顶部显示一条可关闭的说明（这是 P-07 的修复，看到它是正常的）。
  3. 窗口出现后：连接状态是否变成 connected；发一条消息是否收到回复。
     默认用离线模型，不联网、不需要任何密钥。
  4. 设置 → 隐私与保险库：能否看到数据库是否加密、有没有转换入口；锁定/解锁是否正常。
  5. 能不能切到悬浮窗；头像是否常驻、不反复重载。
  6. 退出后重开一次，是否仍然正常（第二次启动是最容易出问题的地方）。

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


def main() -> int:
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

    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "core" / "dist").mkdir(parents=True)

    shutil.copy2(SHELL_EXE, OUT / "Sora.exe")
    shutil.copytree(CORE_DIR, OUT / "core" / "dist" / "sora-core")

    (OUT / "1-用干净测试数据启动.cmd").write_text(
        LAUNCHER_CLEAN, encoding="ascii", errors="strict"
    )
    (OUT / "2-用真实数据启动.cmd").write_text(
        LAUNCHER_REAL, encoding="ascii", errors="strict"
    )
    (OUT / "README-先读我.txt").write_text(README, encoding="utf-8")

    total = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
    print(f"package ready: {OUT}")
    for entry in sorted(OUT.iterdir()):
        kind = "dir " if entry.is_dir() else "file"
        print(f"  {kind} {entry.name}")
    frozen_exe = OUT / "core" / "dist" / "sora-core" / "sora-core.exe"
    print(f"  frozen core: {frozen_exe.stat().st_size} bytes")
    print(f"  total bytes: {total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
