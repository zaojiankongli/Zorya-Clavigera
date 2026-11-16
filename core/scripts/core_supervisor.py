"""按需拉起 Core：旅程中途的重启会让进程退出，这里把它再起一次。

运行方式由调用方决定（e2e_admin.py 与 e2e_settings_form.py 都 import 它），
所以本文件不单独执行。

为什么抽出来：管理端与设置表单两条旅程都要走「保存配置 → Core 重启 → 页面
自行重连」这一段，而自己起的 Core 退出后没有人把它拉起来，那几步永远红着，
看起来像旅程坏了。两份各自手写一份监督逻辑，迟早会漂成两种行为。
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path


def core_exe_from_env() -> Path | None:
    """SORA_E2E_CORE_EXE 指向的打包 Core；空串表示量源码树。

    指了却不存在时就地报错：静默退回源码树会让「打包旅程」悄悄量错对象，
    而报告仍然说自己在量产物。与 coreTarget.mjs 同一个开关、同一条纪律。
    """

    raw = os.environ.get("SORA_E2E_CORE_EXE", "").strip()
    if not raw:
        return None
    exe = Path(raw)
    if not exe.is_file():
        raise FileNotFoundError(
            f"SORA_E2E_CORE_EXE points at a missing file: {exe}"
        )
    return exe


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def admin_ready(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/admin", timeout=2) as response:
            return response.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def wait_for_admin(port: int, timeout_s: float) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if admin_ready(port):
            return True
        time.sleep(0.5)
    return False


class CoreSupervisor:
    """起一个 Core；它退出就再起一个，直到调用方说停。

    root 同时是 Core 的 SORA_DATA_ROOT：配置文件写到 root/config/，数据目录在
    root/data。两者分开是因为 SORA_DATA_ROOT 决定配置文件的位置，而 --data-dir
    决定数据库的位置——把根指到 data 会读不到刚保存的文件。
    """

    def __init__(
        self, *, port: int, root: Path, core_dir: Path, exe: Path | None = None
    ) -> None:
        self._port = port
        self._root = root
        self._core_dir = core_dir
        #: 打包产物路径。None 表示起源码树（sys.executable -m sora）；
        #: 非 None 时起那个可执行文件，CLI 参数同一套。
        self._exe = exe
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._log = None
        self._stopping = False
        self._thread: threading.Thread | None = None

    @property
    def config_file(self) -> Path:
        return self._root / "config" / "provider-env.json"

    def start(self) -> None:
        self._spawn()
        self._thread = threading.Thread(target=self._watch, daemon=True)
        self._thread.start()

    def _command(self) -> list[str]:
        """起 Core 的命令：打包产物与源码树共用同一套 CLI 参数。"""

        lead = (
            [str(self._exe)]
            if self._exe is not None
            else [sys.executable, "-m", "sora"]
        )
        return lead + [
            "--data-dir",
            str(self._root / "data"),
            "--cache-dir",
            str(self._root / "cache"),
            "--host",
            "127.0.0.1",
            "--port",
            str(self._port),
        ]

    def _spawn(self) -> None:
        log_path = self._root / "core.log"
        self._log = log_path.open("a", encoding="utf-8", errors="replace")
        env = dict(os.environ)
        env["SORA_DATA_ROOT"] = str(self._root)
        # 零 Provider：这条路径不许连任何真实服务，离线档位是它唯一允许的模型。
        env["SORA_MODEL_PROFILE"] = "offline-v1"
        env["SORA_VOICE_PROFILE"] = "disabled"
        self._proc = subprocess.Popen(
            self._command(),
            cwd=str(self._core_dir),
            env=env,
            stdout=self._log,
            stderr=subprocess.STDOUT,
        )

    def _watch(self) -> None:
        while not self._stopping:
            time.sleep(0.4)
            with self._lock:
                proc = self._proc
                if self._stopping or proc is None:
                    continue
                if proc.poll() is None:
                    continue
                self._spawn()

    def stop(self) -> None:
        from sora.subproc import kill_tree

        self._stopping = True
        with self._lock:
            proc = self._proc
        if proc is not None and proc.poll() is None:
            kill_tree(proc.pid)
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                pass
        if self._log is not None:
            self._log.close()
