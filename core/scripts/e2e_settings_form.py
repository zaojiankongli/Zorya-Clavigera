"""跑设置表单旅程：真实 Core、真实浏览器、真人的点击路径。

Run: uv run --project core --directory core python scripts/e2e_settings_form.py

B1 把设置页的手写表单换成了生成式表单（core/src/sora/provider_env.py ->
providerEnvSchema.generated.ts）。构建与 lint 只证明类型对得上，不证明任何一个字段
能来回一趟。

表单住在管理端那一页（Core 自己托管的 /admin，ADR-06a）：页面与 Core 同源，读与写走
/admin/provider-config，不经过壳的桥。因此这条旅程的断言读回 Core 真正写下的
config/provider-env.json（密钥是 DPAPI 包装的，只断言键与形状）。

保存配置会让 Core 重启，所以这里用 core_supervisor 提供受监督的 Core：自己起的进程
退出后没有人把它拉起来，那几步就永远是红的。

shell/node_modules 不在时如实打印跳过记号，不在一台没跑过 pnpm install 的机器上报假失败。
"""

from __future__ import annotations

import hashlib
import json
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
E2E = SHELL / "e2e" / "settings-form.e2e.mjs"
RUN_ROOT = ROOT / "core" / "dist" / "settings-form-e2e"
CORE_DIR = ROOT / "core"
STARTUP_S = 120
JOURNEY_S = 600


def _plant_content_packs() -> None:
    """在 Core 启动之前种两个包：一个合规但不能转换，一个哈希不符。

    诊断那一片要回答的问题正是「坏包被拒时，理由说得清吗」。种包必须在启动之前：
    目录扫描发生在装配期，启动之后再放进去，这一趟里看不见。
    """

    packs_root = RUN_ROOT / "data" / "packs"
    good = packs_root / "e2e-good"
    bad = packs_root / "e2e-bad"
    good.mkdir(parents=True, exist_ok=True)
    bad.mkdir(parents=True, exist_ok=True)
    body = b"you are calm\n"
    (good / "prompt.md").write_bytes(body)
    (good / "manifest.json").write_text(
        json.dumps(
            {
                "id": "e2e-good",
                "kind": "persona",
                "api_version": "1",
                "name": "E2E Good Pack",
                "author": "e2e",
                "platform": "windows",
                "entry": "prompt.md",
                "capabilities": ["chat"],
                "permissions": [],
                "resources": [
                    {
                        "path": "prompt.md",
                        "sha256": hashlib.sha256(body).hexdigest(),
                        "bytes": len(body),
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (bad / "prompt.md").write_text("tampered\n", encoding="utf-8")
    (bad / "manifest.json").write_text(
        json.dumps(
            {
                "id": "e2e-bad",
                "kind": "persona",
                "api_version": "1",
                "name": "E2E Bad Pack",
                "author": "e2e",
                "platform": "windows",
                "entry": "prompt.md",
                "capabilities": [],
                "permissions": [],
                "resources": [
                    {"path": "prompt.md", "sha256": "0" * 64, "bytes": 9}
                ],
            }
        ),
        encoding="utf-8",
    )


def main() -> int:
    if not E2E.exists():
        # 旅程文件是仓库内跟踪的源码：它不存在意味着被改名/删除，或本包装脚本的路径
        # 写错了——这是要修的缺陷，静默 skip 会把它盖住。
        print(f"{E2E} is missing; the journey file was renamed or removed")
        print("SHELL_SETTINGS_FORM_E2E_FAILED")
        return 1
    if not (SHELL / "node_modules").exists():
        print("shell/node_modules is absent; run pnpm install in shell/ first")
        print("SHELL_SETTINGS_FORM_E2E_SKIPPED")
        return 0

    pin_scratch_root_or_force()
    if scratch_root_is_worktree(REPO):
        print(
            "WARNING scratch root is still inside the worktree; this run writes"
            " temporary data into the repository (the pin could not redirect)",
            file=sys.stderr,
        )

    # find_node 返回的是一份确实存在的可执行文件（PATH、SORA_NODE，或本机 nvm 里的
    # node.exe），所以这里不再需要捕获 Popen 的 FileNotFoundError：找不到就是
    # 「没量到」，如实报出来，不算失败。
    node = find_node()
    if node is None:
        print("node is not available; the settings-form journey needs it")
        print("SHELL_SETTINGS_FORM_E2E_NOT_MEASURED")
        return 2

    # SORA_E2E_CORE_EXE 指向打包产物时量产物（与 coreTarget.mjs 同一个开关）；
    # 指了却不存在时 core_exe_from_env 就地报错，不静默退回源码树。
    exe = core_exe_from_env()
    if exe is not None:
        print(f"E2E_TARGET packaged={exe}")

    # 每次从空根开始：配置与数据留着上一趟的，断言会被上一趟的值满足——负对照
    # 因此看不出「这个字段根本没被保存」，那正是这条旅程要防的失效形状。
    shutil.rmtree(RUN_ROOT, ignore_errors=True)
    RUN_ROOT.mkdir(parents=True, exist_ok=True)
    _plant_content_packs()
    port = free_port()
    supervisor = CoreSupervisor(port=port, root=RUN_ROOT, core_dir=CORE_DIR, exe=exe)
    supervisor.start()
    try:
        if not wait_for_admin(port, STARTUP_S):
            print(f"管理端在 {STARTUP_S}s 内没有起来：http://127.0.0.1:{port}/admin")
            print("SHELL_SETTINGS_FORM_E2E_NOT_MEASURED")
            return 2
        result = run_bounded(
            [node, str(E2E)],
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
    for line in output.splitlines():
        print("   " + line.encode("ascii", "backslashreplace").decode("ascii")[:200])

    if result.timed_out:
        # 超时是「跑了并且卡住了」，不是「没量到」：把它记成跳过会让一次挂起在门
        # 列表里读成未测。真实原因是那句挂起，报出来。
        print(f"settings-form e2e hit its {JOURNEY_S}s deadline; the whole tree was stopped")
        print("SHELL_SETTINGS_FORM_E2E_FAILED")
        return 1

    # SHELL_E2E_OK 是整行协议：子串匹配会让 "missing SHELL_E2E_OK marker" 这类诊断行
    # 在退出码 0 时被当成真实通过。
    lines = [line.strip() for line in output.splitlines()]
    if result.returncode == 0 and "SHELL_E2E_OK" in lines:
        steps = [line for line in output.splitlines() if line.startswith("PASS  ")]
        if not steps:
            print("SHELL_E2E_OK appeared with no PASS lines -- refusing to count that")
            print("SHELL_SETTINGS_FORM_E2E_FAILED")
            return 1
        # 一条悄悄停止断言的旅程照样会打印 OK：步数是防这件事的便宜手段。
        # 重写后 21 步，阈值放在它下面、又远高于一半的位置。
        if len(steps) < 15:
            print(f"only {len(steps)} PASS steps; the journey got shorter than it should be")
            print("SHELL_SETTINGS_FORM_E2E_FAILED")
            return 1
        print(f"settings-form e2e passed {len(steps)} step(s)")
        print("SHELL_SETTINGS_FORM_E2E_OK")
        return 0

    if result.returncode == 0:
        print("e2e exited 0 but never reported success; see the output above")
    else:
        print(f"e2e failed with exit {result.returncode}")
    print("SHELL_SETTINGS_FORM_E2E_FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
