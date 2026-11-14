"""Build the shell (Vue + Tauri frontend) and report whether it still compiles.

Run: uv run --project core --directory core python scripts/shell_build.py

The shell build was deferred for 36 rounds of work on the Core, and when it was
finally run it failed with four TypeScript errors: a Cubism API misuse, a Vue template
expression that vue-tsc narrows to never, and a WebSocket readyState comparison. None
of them would have been caught by any Core test, and none would have surfaced until
someone tried to ship.

This runs the same command the project documents ("pnpm build") and reports the
compiler output on failure. It skips with a clear message when node_modules is absent,
rather than reporting a false failure on a machine that has not installed them.
"""

from __future__ import annotations

from pathlib import Path

from sora.subproc import run_bounded
from sora.toolchain import find_pnpm, pnpm_environment

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "shell"
TIMEOUT_S = 900


def main() -> int:
    if not (SHELL / "package.json").exists():
        print("shell/package.json not found; nothing to build")
        print("SHELL_BUILD_SKIPPED")
        return 0
    if not (SHELL / "node_modules").exists():
        print("shell/node_modules is absent; run `pnpm install` in shell/ first")
        print("SHELL_BUILD_SKIPPED")
        return 0

    # `pnpm` on Windows is a .cmd, which cannot be exec'd directly -- that is what the
    # old shell=True was for. Resolve it instead of wrapping it: with a shell the direct
    # child is cmd.exe, so a deadline killed the wrapper and left pnpm's node running.
    # PATH alone is not enough: a corepack install lives outside it, and missing that
    # made this whole gate skip silently.
    pnpm = find_pnpm()
    if pnpm is None:
        print("pnpm not found in PATH, SORA_PNPM or the corepack install; run pnpm install")
        print("SHELL_BUILD_SKIPPED")
        return 0
    result = run_bounded(
        [*pnpm, "build"], cwd=SHELL, timeout_s=TIMEOUT_S, env=pnpm_environment(ROOT)
    )
    if result.timed_out:
        print(f"pnpm build hit its {TIMEOUT_S}s deadline; the tree was stopped")
        print("SHELL_BUILD_FAILED")
        return 1
    output = (result.stdout + result.stderr).strip()
    if result.returncode == 0:
        # Report what was produced, so a build that silently emits nothing is visible.
        dist = SHELL / "dist"
        bundles = sorted(p.name for p in dist.glob("assets/*.js")) if dist.exists() else []
        print(f"shell built; {len(bundles)} js bundles in shell/dist/assets")
        if not bundles:
            # A build that exits 0 and emits nothing is the "green but nothing was
            # checked" shape: the comment above claimed to make it visible, but the
            # count was only printed. Now it fails.
            print("pnpm build succeeded but produced no js bundle to load")
            print("SHELL_BUILD_FAILED")
            return 1
        print("SHELL_BUILD_OK")
        return 0

    print(f"pnpm build failed with exit {result.returncode}")
    # Compiler output can contain characters this console cannot encode.
    tail = output.strip().splitlines()[-25:]
    for line in tail:
        print("   " + line.encode("ascii", "backslashreplace").decode("ascii")[:160])
    print("SHELL_BUILD_FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())