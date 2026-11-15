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

TWO MODES (2026-10-19)
----------------------
After S4 the journey runs the SEALED default: unlock screen, unlock, conversion lands in
the same start. That rewrite made the old `deferred === 1` render unreachable, so the
deferred notice lost its only behavioural assertion. The runner therefore executes BOTH
shapes in one command:

1. sealed (default env): 14 steps, `VAULT_PRIVACY_E2E_OK`;
2. legacy (`PRIVACY_DEFERRED_LEGACY=1` -> `SORA_SEALED_BOOT=0`): the boot proceeds on a
   plaintext database, the staged conversion has no key, Core records a deferred
   outcome, and the panel must render exactly one deferred notice and no failure
   notice -- `VAULT_PRIVACY_LEGACY_E2E_OK`.

The legacy mode is a TEST-ONLY product path (the switch is kept for the boot-matrix
refusal drills). It surfaces one honesty caveat: Core still reports
`conversion_needs_unlock` from the vault mode, so the staged line says the next start
will ask for the password. In the legacy path that sentence is about the DEFAULT path,
not the next start of this process; the deferred notice itself is what this mode exists
to cover.

NOT in perf_all.py: that registry lives in src/sora/performance.py, another writer owns
it, and this journey boots Core plus vite. It is an on-demand verification, like
verify_vault_boot_matrix.py -- so if nobody runs it, the privacy UI goes unverified
again.
"""

from __future__ import annotations

import os
from pathlib import Path

from sora.subproc import run_bounded
from sora.toolchain import find_node

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "shell"
E2E = SHELL / "e2e" / "vault-privacy.e2e.mjs"
TIMEOUT_S = 600
ENV_FLAG = "PRIVACY_DEFERRED_LEGACY"

# (label, env value, required machine marker)
MODES: tuple[tuple[str, str | None, str], ...] = (
    ("sealed", None, "VAULT_PRIVACY_E2E_OK"),
    ("legacy-deferred", "1", "VAULT_PRIVACY_LEGACY_E2E_OK"),
)


def _run_mode(node: str, label: str, flag: str | None, marker: str) -> bool:
    previous = os.environ.get(ENV_FLAG)
    try:
        if flag is None:
            os.environ.pop(ENV_FLAG, None)
        else:
            os.environ[ENV_FLAG] = flag
        result = run_bounded([node, "e2e/vault-privacy.e2e.mjs"], cwd=SHELL, timeout_s=TIMEOUT_S)
    finally:
        if previous is None:
            os.environ.pop(ENV_FLAG, None)
        else:
            os.environ[ENV_FLAG] = previous

    print(f"--- mode: {label} ---")
    if result.timed_out:
        print(f"{label} journey hit its {TIMEOUT_S}s deadline; the tree was stopped")
        return False

    output = (result.stdout + result.stderr).strip()
    for line in output.splitlines():
        print("   " + line.encode("ascii", "backslashreplace").decode("ascii")[:200])

    if result.returncode != 0 or marker not in output:
        print(f"{label} journey failed with exit {result.returncode} (missing {marker})")
        return False
    steps = [line for line in output.splitlines() if line.startswith("PASS  ")]
    if not steps:
        # The marker alone is not evidence: a journey that prints its OK line without
        # reporting a single step checked nothing.
        print(f"{label} printed its OK line with no PASS lines -- refusing to count that")
        return False
    print(f"{label} e2e passed {len(steps)} step(s)")
    return True


def main() -> int:
    if not E2E.exists():
        print(f"{E2E} not found; nothing to run")
        print("VAULT_PRIVACY_E2E_SKIPPED")
        return 0
    if not (SHELL / "node_modules").exists():
        print("shell/node_modules is absent; run `pnpm install` in shell/ first")
        print("VAULT_PRIVACY_E2E_SKIPPED")
        return 0

    node = find_node()
    if node is None:
        print("node is not available; the vault journey needs it")
        print("VAULT_PRIVACY_E2E_NOT_MEASURED")
        return 2

    all_ok = all(_run_mode(node, label, flag, marker) for label, flag, marker in MODES)
    if not all_ok:
        print("screenshots land in dist/vault-privacy-e2e/")
        print("VAULT_PRIVACY_E2E_FAILED")
        return 1
    print("VAULT_PRIVACY_E2E_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
