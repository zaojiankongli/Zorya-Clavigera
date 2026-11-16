# 管理端浏览器旅程的启动器：起真实 Core、退出就拉起来、跑完收尾。
#
# 运行: uv run python scripts/e2e_admin.py
#
# 为什么需要它：admin.e2e.mjs 的后半段是「保存配置 → Core 重启 → 页面自行重连 →
# 新 Core 读到保存的配置」。手动起一个 Core 时，重启会让那个进程直接退出，没有
# 人把它拉起来，于是这几步永远是红的，看起来像旅程坏了。这个入口按需重启同一份
# 数据根上的 Core，让那几步真的被量到。

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "core" / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from core_supervisor import CoreSupervisor, free_port, wait_for_admin  # noqa: E402

from sora.scratch import scratch_root_is_worktree  # noqa: E402
from sora.subproc import run_bounded  # noqa: E402
from sora.toolchain import find_node  # noqa: E402

RUN_ROOT = REPO / "core" / "dist" / "admin-e2e"
SHELL = REPO / "shell"
JOURNEY = SHELL / "e2e" / "admin.e2e.mjs"
CORE_DIR = REPO / "core"
STARTUP_S = 120
JOURNEY_S = 420


def main() -> int:
    # 派生 Core 与 node 之前先把临时根固定到仓库外。
    from sora.scratch import pin_scratch_root_or_force

    pin_scratch_root_or_force()
    if scratch_root_is_worktree(REPO):
        print(
            "WARNING scratch root is still inside the worktree; this run writes"
            " temporary data into the repository (the pin could not redirect)",
            file=sys.stderr,
        )
    node = find_node()
    if node is None:
        print("node is not available; the admin journey needs it")
        print("ADMIN_E2E_GATE_NOT_MEASURED")
        return 2

    RUN_ROOT.mkdir(parents=True, exist_ok=True)
    port = free_port()
    supervisor = CoreSupervisor(port=port, root=RUN_ROOT, core_dir=CORE_DIR)
    supervisor.start()
    try:
        if not wait_for_admin(port, STARTUP_S):
            print(f"管理端在 {STARTUP_S}s 内没有起来：http://127.0.0.1:{port}/admin")
            print("ADMIN_E2E_GATE_NOT_MEASURED")
            return 2
        result = run_bounded(
            [node, str(JOURNEY)],
            cwd=SHELL,
            timeout_s=JOURNEY_S,
            env={
                "ADMIN_URL": f"http://127.0.0.1:{port}",
                "ADMIN_DATA_ROOT": str(RUN_ROOT),
            },
        )
    finally:
        supervisor.stop()

    print(result.stdout[-6000:])
    if result.timed_out:
        # 超时是「跑了并且卡住了」，不是「没量到」：把它记成未量到会让一次挂起
        # 在门列表里读成跳过。真实原因是那句挂起，报出来。
        print(f"旅程在 {JOURNEY_S}s 内没有结束；整棵进程树已停掉")
        print("ADMIN_E2E_GATE_FAILED")
        return 1
    if result.stderr.strip():
        print(result.stderr[-2000:], file=sys.stderr)
    if result.returncode != 0:
        print("ADMIN_E2E_GATE_FAILED")
        return 1
    if "ADMIN_E2E_RESULT" not in result.stdout:
        print("旅程没有打印结果块")
        print("ADMIN_E2E_GATE_NOT_MEASURED")
        return 2
    print("ADMIN_E2E_GATE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
