# 真实桌面窗口的门禁：管理端、外观分区、推流层三扇窗都由壳自己创建。
#
# 这条门要求一个已经打包好的便携产物。它接管真实 WebView2（远程调试端口），
# 所以在没有产物、没有 node、或者应用起不来时必须说「没量到」，不能报通过。

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "core" / "src"))

from sora.scratch import (  # noqa: E402
    force_scratch_outside,
    pin_scratch_root,
    scratch_root_is_worktree,
)
from sora.subproc import run_bounded  # noqa: E402
from sora.toolchain import find_node as toolchain_find_node  # noqa: E402

SHELL = REPO / "shell"
PORTABLE = REPO / "dist" / "sora-portable" / "Sora.exe"
JOURNEY = SHELL / "e2e" / "desktopWindows.e2e.mjs"
DATA_ROOT = REPO / "core" / "dist" / "desktop-windows-gate"
STARTUP_S = 120
JOURNEY_S = 300


def find_node() -> str | None:
    return toolchain_find_node()


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _dev_server_running() -> bool:
    try:
        with urllib.request.urlopen("http://127.0.0.1:1420/", timeout=2):
            return True
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def debug_ready(port: int) -> bool:
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/json/version", timeout=2
        ) as response:
            body = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, ValueError, TimeoutError):
        return False
    # 只认 WebView2：9222 这类端口可能被用户自己的 Chrome 占着，探到的会是别人的标签页。
    return "Edg/" in str(body.get("User-Agent", ""))


def main() -> int:
    # 派生应用与 node 之前先把临时根钉到仓库外，否则建库脚本会把临时目录写进工作树。
    pin_scratch_root(REPO)
    force_scratch_outside(REPO)
    if scratch_root_is_worktree(REPO):
        # 钉不住时说出来，不安静地把临时目录留在仓库里。
        print(
            "WARNING scratch root is still inside the worktree; this run writes"
            " temporary data into the repository (the pin could not redirect)",
            file=sys.stderr,
        )
    if not PORTABLE.is_file():
        print(f"missing portable build: {PORTABLE}")
        print("run: uv run python scripts/package_portable.py --selfcheck off")
        return 2
    node = find_node()
    if node is None:
        print("node is not available; the desktop window journey needs it")
        return 2
    port = free_port()
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
    environment = dict(os.environ)
    environment["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = f"--remote-debugging-port={port}"
    environment["SORA_DATA_ROOT"] = str(DATA_ROOT)
    environment["CDP_PORT"] = str(port)
    app = subprocess.Popen([str(PORTABLE)], env=environment)
    try:
        deadline = time.monotonic() + STARTUP_S
        while time.monotonic() < deadline:
            if debug_ready(port):
                break
            if app.poll() is not None:
                print(f"the packaged app exited before its window opened: {app.returncode}")
                return 1
            time.sleep(1)
        else:
            print(f"no WebView2 debugging endpoint on {port} within {STARTUP_S}s")
            return 2
        # node 会再起 vite 与 chromium：只回收 node 会在超时后留下占着端口的
        # 开发服务器，所以整棵进程树交给 run_bounded（它的输出写临时文件，
        # 不在管道上等后代）。
        result = run_bounded(
            [node, str(JOURNEY)],
            cwd=SHELL,
            timeout_s=JOURNEY_S,
            env=environment,
        )
    finally:
        app.terminate()
        try:
            app.wait(timeout=30)
        except subprocess.TimeoutExpired:
            app.kill()
    print(result.stdout[-4000:])
    if result.timed_out:
        print(f"the journey did not finish within {JOURNEY_S}s; its tree was stopped")
        print("DESKTOP_WINDOWS_GATE_NOT_MEASURED")
        return 2
    if "localhost:1420" in result.stdout and not _dev_server_running():
        # 这个 exe 是「只编译不打包」的产物：前端没有被嵌进去，窗口指向开发服务器。
        # 这时候什么都没量到，不许报通过。
        print(
            "the packaged exe loads http://localhost:1420 and no dev server is running; "
            "build the shell with pnpm tauri build before measuring the packaged windows"
        )
        print("DESKTOP_WINDOWS_GATE_NOT_MEASURED")
        return 2
    if result.returncode != 0:
        print(result.stderr[-4000:], file=sys.stderr)
        print("DESKTOP_WINDOWS_GATE_FAILED")
        return 1
    if "DESKTOP_WINDOWS_RESULT" not in result.stdout:
        print("the journey printed no result block")
        return 2
    print("DESKTOP_WINDOWS_GATE_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())