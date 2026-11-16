"""跑 QQ 配对采纳的浏览器旅程：真实 Core、真实页面、真人会点的那个按钮。

Run: uv run --project core --directory core python scripts/e2e_qq_pairing.py

采纳写 SORA_QQ_ALLOWED_SENDERS / SORA_QQ_PAIRING，而 QQ 适配器只在 Core 启动时读一次
配置：写完对正在运行的适配器没有影响，它带着空名单继续拒绝刚刚采纳了自己的那个人。
当年线上界面写着「重启 Core 后生效」，把重启留给了用户；Python 侧那条测试自己重建了
适配器，所以一直是绿的。没有被测到的一环在壳里。

面板现在住在管理端那一页（Core 自己托管的 /admin，ADR-06a）。这条旅程打开那一页，断言
采纳写下的配置真的落进了数据根下的 config/provider-env.json，并观察一次真实的
POST /admin/restart。

采纳之后 Core 会被重启，所以 Core 由 core_supervisor 提供（与 e2e_admin /
e2e_settings_form 共用一份）。shell/node_modules 不在时如实打印跳过记号。
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "core" / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from core_supervisor import (  # noqa: E402
    CoreSupervisor,
    core_exe_from_env,
    free_port,
    wait_for_admin,
)

from sora.scratch import pin_scratch_root_or_force, scratch_root_is_worktree  # noqa: E402
from sora.subproc import run_bounded  # noqa: E402
from sora.toolchain import find_node  # noqa: E402

ROOT = REPO
SHELL = ROOT / "shell"
E2E = SHELL / "e2e" / "qq-pairing.e2e.mjs"
RUN_ROOT = ROOT / "core" / "dist" / "qq-pairing-e2e"
CORE_DIR = ROOT / "core"
STARTUP_S = 120
JOURNEY_S = 300


def main() -> int:
    if not E2E.exists():
        print(f"{E2E} not found; nothing to run")
        print("SHELL_E2E_SKIPPED")
        return 0
    if not (SHELL / "node_modules").exists():
        print("shell/node_modules is absent; run `pnpm install` in shell/ first")
        print("SHELL_E2E_SKIPPED")
        return 0

    pin_scratch_root_or_force()
    if scratch_root_is_worktree(REPO):
        print(
            "WARNING scratch root is still inside the worktree; this run writes"
            " temporary data into the repository (the pin could not redirect)",
            file=sys.stderr,
        )

    node = find_node()
    if node is None:
        print("node is not available; the browser journey needs it")
        print("SHELL_E2E_NOT_MEASURED")
        return 2

    # SORA_E2E_CORE_EXE 指向打包产物时量产物（与 coreTarget.mjs 同一个开关）；
    # 指了却不存在时 core_exe_from_env 就地报错，不静默退回源码树。
    exe = core_exe_from_env()
    if exe is not None:
        print(f"E2E_TARGET packaged={exe}")

    # 每次从空根开始：上一趟写下的名单会让「采纳写进了文件」这一步被旧值满足。
    shutil.rmtree(RUN_ROOT, ignore_errors=True)
    RUN_ROOT.mkdir(parents=True, exist_ok=True)
    port = free_port()
    supervisor = CoreSupervisor(port=port, root=RUN_ROOT, core_dir=CORE_DIR, exe=exe)
    supervisor.start()
    try:
        if not wait_for_admin(port, STARTUP_S):
            print(f"管理端在 {STARTUP_S}s 内没有起来：http://127.0.0.1:{port}/admin")
            print("SHELL_E2E_NOT_MEASURED")
            return 2
        result = run_bounded(
            [node, "e2e/qq-pairing.e2e.mjs"],
            cwd=SHELL,
            timeout_s=JOURNEY_S,
            env={
                "ADMIN_URL": f"http://127.0.0.1:{port}",
                "ADMIN_DATA_ROOT": str(RUN_ROOT),
            },
        )
    finally:
        supervisor.stop()

    output = (result.stdout + result.stderr).strip()
    # 控制台编码装不下这些日志里的全部字符。
    for line in output.splitlines():
        print("   " + line.encode("ascii", "backslashreplace").decode("ascii")[:200])

    if result.timed_out:
        print(f"qq pairing e2e hit its {JOURNEY_S}s deadline; the whole process tree was stopped")
        print("SHELL_E2E_FAILED")
        return 1

    if result.returncode == 0 and "QQ_PAIRING_E2E_OK" in output:
        steps = [line for line in output.splitlines() if line.startswith("PASS ")]
        if not steps:
            # 标记本身不是证据：一条只打印 OK、一个 PASS 都没有的旅程什么也没验。
            print("QQ_PAIRING_E2E_OK appeared with no PASS lines -- refusing to count that")
            print("SHELL_E2E_FAILED")
            return 1
        # 这条回归具体就是「采纳忘了重启」，所以没观察到重启的运行不算通过。
        if "restarts=1" not in output:
            print("the journey never observed exactly one restart -- the fix is not proven")
            print("SHELL_E2E_FAILED")
            return 1
        print(f"qq pairing e2e passed {len(steps)} step(s)")
        print("SHELL_E2E_OK")
        return 0

    print(f"e2e failed with exit {result.returncode}")
    print("SHELL_E2E_FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
