"""Run the generated settings-form browser journey against a real Core.

Run: uv run --project core --directory core python scripts/e2e_settings_form.py

B1 replaced a hand-written Provider settings form with a generated one
(core/src/sora/provider_env.py -> providerEnvSchema.generated.ts). Build and
lint prove the types line up; neither proves a field round-trips. The failure
mode is silent by construction: the old form had a ref, a line in fill() and a
line in save() per field, and a key missing from any of the three was not an
error -- the field simply was not there, or did not persist.

This journey drives the real form in a real browser against a real Core and
asserts the round trip: type into a text field, pick a select option, toggle a
switch on and back off, and confirm each lands in the provider_config_set
payload with the value the merge layer expects ("1" for on, "" for delete).
The Tauri bridge is a recording mock (a dev-server page has no Rust host), so
the property under test is "what the form sends", not "does DPAPI work" --
cargo tests cover the latter.

It skips with a clear message when shell/node_modules is absent rather than
reporting a false failure on a machine that has not run pnpm install.
"""

from __future__ import annotations

from pathlib import Path

from sora.subproc import run_bounded
from sora.toolchain import find_node

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "shell"
E2E = SHELL / "e2e" / "settings-form.e2e.mjs"
TIMEOUT_S = 600


def main() -> int:
    if not E2E.exists():
        # 旅程文件是仓库内跟踪的源码：它不存在意味着被改名/删除，或本
        # 包装脚本的路径写错了——这是要修的缺陷，静默 skip 会把它盖住。
        print(f"{E2E} is missing; the journey file was renamed or removed")
        print("SHELL_SETTINGS_FORM_E2E_FAILED")
        return 1
    if not (SHELL / "node_modules").exists():
        print("shell/node_modules is absent; run pnpm install in shell/ first")
        print("SHELL_SETTINGS_FORM_E2E_SKIPPED")
        return 0

    # `find_node` 返回的是一份确实存在的可执行文件（PATH、SORA_NODE，或本机
    # nvm/Program Files 里的 node.exe），所以这里不再需要捕获 Popen 的
    # FileNotFoundError：找不到就是「没量到」，如实报出来而不是算失败。
    node = find_node()
    if node is None:
        print("node is not available; the settings-form journey needs it")
        print("SHELL_SETTINGS_FORM_E2E_NOT_MEASURED")
        return 2

    result = run_bounded([node, "e2e/settings-form.e2e.mjs"], cwd=SHELL, timeout_s=TIMEOUT_S)
    if result.timed_out:
        # 超时是最需要看到「卡在哪一步」的场景：先吐子进程输出再返回。
        output = (result.stdout + result.stderr).strip()
        for line in output.splitlines():
            print("   " + line.encode("ascii", "backslashreplace").decode("ascii")[:200])
        print(f"settings-form e2e hit its {TIMEOUT_S}s deadline; the whole tree was stopped")
        print("SHELL_SETTINGS_FORM_E2E_FAILED")
        return 1

    output = (result.stdout + result.stderr).strip()
    for line in output.splitlines():
        print("   " + line.encode("ascii", "backslashreplace").decode("ascii")[:200])

    # SHELL_E2E_OK 是整行协议：子串匹配会让 "missing SHELL_E2E_OK marker"
    # 这类诊断行在退出码 0 时被当成真实通过。
    lines = [line.strip() for line in output.splitlines()]
    if result.returncode == 0 and "SHELL_E2E_OK" in lines:
        steps = [line for line in output.splitlines() if line.startswith("PASS  ")]
        if not steps:
            print("SHELL_E2E_OK appeared with no PASS lines -- refusing to count that")
            print("SHELL_SETTINGS_FORM_E2E_FAILED")
            return 1
        # A journey that silently stopped asserting would still print OK; the
        # step count is the cheap guard against that (27 steps as of
        # 2026-11-06; the threshold sits well below it but far above half).
        if len(steps) < 20:
            print(f"only {len(steps)} PASS steps; the journey got shorter than it should be")
            print("SHELL_SETTINGS_FORM_E2E_FAILED")
            return 1
        print(f"settings-form e2e passed {len(steps)} step(s)")
        print("SHELL_SETTINGS_FORM_E2E_OK")
        return 0

    if result.returncode == 0:
        # 协议失败（退出码 0 但没有 OK 标记/PASS 行/步数不足）：把排查方向
        # 指向输出协议，而不是误导性的 "failed with exit 0"。
        print("e2e exited 0 but never reported success; see the output above")
    else:
        print(f"e2e failed with exit {result.returncode}")
    print("SHELL_SETTINGS_FORM_E2E_FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
