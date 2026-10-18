"""Run the privacy-vault browser journey (real Core + real vault + real render).

Run: uv run python scripts/e2e_vault_privacy.py

WHY THIS EXISTS
---------------
Two claims about the privacy branch were reasoned about for several rounds and never
rendered: that a staged conversion shows the deferred notice, and that the conversion
entrance is withheld because a sealed vault can never convert at startup. Both depend
on a v-if/v-else-if chain, and reading a chain is not the same as rendering it
(measured 2026-10-18: rendering it confirmed both, and also that the plain "staged for
next start" line is NOT shown, so the panel does not promise something it cannot do).

The journey also documents a mistake worth keeping: its first version clicked
数据与工具 and found no vault panel at all -- the panel lives under 隐私与保险库.

NOT in perf_all.py: that registry lives in src/sora/performance.py, which another
writer owns, and this journey boots Core plus vite. It is an on-demand verification,
like verify_vault_boot_matrix.py -- so if nobody runs it, the privacy UI goes
unverified again.
"""

from __future__ import annotations

from pathlib import Path

from sora.subproc import run_bounded

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "shell"
E2E = SHELL / "e2e" / "vault-privacy.e2e.mjs"
TIMEOUT_S = 600


def main() -> int:
    if not E2E.exists():
        print(f"{E2E} not found; nothing to run")
        print("VAULT_PRIVACY_E2E_SKIPPED")
        return 0
    if not (SHELL / "node_modules").exists():
        print("shell/node_modules is absent; run `pnpm install` in shell/ first")
        print("VAULT_PRIVACY_E2E_SKIPPED")
        return 0

    result = run_bounded(["node", "e2e/vault-privacy.e2e.mjs"], cwd=SHELL, timeout_s=TIMEOUT_S)
    if result.timed_out:
        print(f"privacy journey hit its {TIMEOUT_S}s deadline; the tree was stopped")
        print("VAULT_PRIVACY_E2E_FAILED")
        return 1

    output = (result.stdout + result.stderr).strip()
    for line in output.splitlines():
        print("   " + line.encode("ascii", "backslashreplace").decode("ascii")[:200])

    if result.returncode == 0 and "VAULT_PRIVACY_E2E_OK" in output:
        steps = [line for line in output.splitlines() if line.startswith("PASS  ")]
        if not steps:
            # The marker alone is not evidence: a journey that prints its OK line
            # without reporting a single step checked nothing.
            print("the OK line appeared with no PASS lines -- refusing to count that")
            print("VAULT_PRIVACY_E2E_FAILED")
            return 1
        print(f"privacy vault e2e passed {len(steps)} step(s)")
        print("VAULT_PRIVACY_E2E_OK")
        return 0

    print(f"privacy journey failed with exit {result.returncode}")
    print("   screenshots land in dist/vault-privacy-e2e/")
    print("VAULT_PRIVACY_E2E_FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
