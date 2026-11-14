"""Lint the shell (Vue 3 + TypeScript) with the project ESLint config.

Run: uv run --project core --directory core python scripts/shell_lint.py

The shell had no linter at all. `pnpm build` runs `vue-tsc --noEmit` and `vite
build`, which catch type errors and nothing else: a component could use
Options API in a `<script setup>` project, assert non-null through a nullable
field, or add an unscoped `<style>` that leaks into every other panel, and the
build stayed green. The Vue best practices the team writes by (reactivity,
SFC structure, props-down/events-up, composables) were conventions with no
gate behind them.

This member is that gate. It runs the same command a developer runs
(`eslint .` in shell/) and reports the compiler output on failure. Like
shell_build.py it skips -- loudly -- when node_modules is absent rather than
reporting a false failure on a machine that has not installed them.
"""

from __future__ import annotations

from pathlib import Path

from sora.subproc import run_bounded
from sora.toolchain import find_pnpm, pnpm_environment

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "shell"
TIMEOUT_S = 600


def main() -> int:
    if not (SHELL / "package.json").exists():
        print("shell/package.json not found; nothing to lint")
        print("SHELL_LINT_SKIPPED")
        return 0
    if not (SHELL / "node_modules").exists():
        print("shell/node_modules is absent; run `pnpm install` in shell/ first")
        print("SHELL_LINT_SKIPPED")
        return 0
    if not (SHELL / "eslint.config.mjs").exists():
        print("shell/eslint.config.mjs not found; the lint contract is missing")
        print("SHELL_LINT_FAILED")
        return 1

    # pnpm on Windows is a .cmd and cannot be exec'd directly; resolve it instead
    # of wrapping it in a shell (with a shell the direct child is cmd.exe, so a
    # deadline kills the wrapper and leaves pnpm's node running). PATH alone is not
    # enough: a corepack install lives outside it, and missing that made this whole
    # gate skip silently.
    pnpm = find_pnpm()
    if pnpm is None:
        print("pnpm not found in PATH, SORA_PNPM or the corepack install; run pnpm install")
        print("SHELL_LINT_SKIPPED")
        return 0
    # `--max-warnings 0`: without it a run that prints warnings still exits 0, and
    # "0 errors, 12 warnings" reads as clean in a gate log. The contract is
    # "no findings", so warnings count.
    result = run_bounded(
        [*pnpm, "exec", "eslint", ".", "--max-warnings", "0"],
        cwd=SHELL,
        timeout_s=TIMEOUT_S,
        env=pnpm_environment(ROOT),
    )
    if result.timed_out:
        print(f"eslint hit its {TIMEOUT_S}s deadline; the tree was stopped")
        print("SHELL_LINT_FAILED")
        return 1
    output = (result.stdout + result.stderr).strip()
    if result.returncode == 0:
        print("shell sources pass the ESLint contract")
        print("SHELL_LINT_OK")
        return 0

    print(f"eslint failed with exit {result.returncode}")
    # Compiler output can contain characters this console cannot encode.
    tail = output.strip().splitlines()[-40:]
    for line in tail:
        print("   " + line.encode("ascii", "backslashreplace").decode("ascii")[:200])
    print("SHELL_LINT_FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
