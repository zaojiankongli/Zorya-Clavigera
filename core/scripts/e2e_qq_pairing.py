"""Run the QQ pairing-adoption browser end-to-end test against a real Core.

Run: uv run --project core --directory core python scripts/e2e_qq_pairing.py

Same class as ``e2e_memory.py`` / ``e2e_ui.py``: a real uvicorn Core, the real ADR-06
WebSocket, the real Vue shell in a real browser. What it adds is the one journey no
Python test could cover.

The gap it closes
-----------------
``adopt()`` writes ``SORA_QQ_ALLOWED_SENDERS`` and then the user is done -- except that
``QqBotConfig`` is read exactly once, at Core boot, so the *running* adapter kept the
empty allowlist it started with and went on rejecting the person who had just adopted
themselves. The shipped UI papered over it with "重启 Core 后生效" and left the restart to
the user.

``tests/test_qq_adapter.py::test_the_adopted_openid_then_reaches_core`` was green the
whole time: it closes the pairing adapter and builds a fresh one by hand
(``_attach_config``), i.e. it performs the restart itself. The untested link was the
shell, and only a browser driving the real button can see it.

The harness stubs ``window.__TAURI_INTERNALS__.invoke`` and the ``gateway.state`` frame,
because the defect lived in the shell wiring rather than in the QQ transport -- no live
QQ account is needed to falsify it. Every other frame (hello.ack, onboarding,
core.snapshot) passes through to the real Core, so the shell reaches its real
authenticated state and renders its real markup.

Verified to have teeth: reverting ``ChannelsPanel.adopt`` to its pre-fix form (no
``props.restart()``) makes this journey fail at step 3, while all 122 Python gateway/QQ
tests stay green.

It skips with a clear message when shell/node_modules is absent rather than reporting a
false failure on a machine that has not run ``pnpm install``.
"""

from __future__ import annotations

from pathlib import Path

from sora.subproc import run_bounded
from sora.toolchain import find_node

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "shell"
E2E = SHELL / "e2e" / "qq-pairing.e2e.mjs"
TIMEOUT_S = 600


def main() -> int:
    if not E2E.exists():
        print(f"{E2E} not found; nothing to run")
        print("SHELL_E2E_SKIPPED")
        return 0
    if not (SHELL / "node_modules").exists():
        print("shell/node_modules is absent; run `pnpm install` in shell/ first")
        print("SHELL_E2E_SKIPPED")
        return 0

    node = find_node()
    if node is None:
        print("node is not available; the browser journey needs it")
        print("SHELL_E2E_NOT_MEASURED")
        return 2

    result = run_bounded([node, "e2e/qq-pairing.e2e.mjs"], cwd=SHELL, timeout_s=TIMEOUT_S)
    if result.timed_out:
        print(f"qq pairing e2e hit its {TIMEOUT_S}s deadline; the whole process tree was stopped")
        print("SHELL_E2E_FAILED")
        return 1

    output = (result.stdout + result.stderr).strip()
    # The console cannot encode every character these logs contain.
    for line in output.splitlines():
        print("   " + line.encode("ascii", "backslashreplace").decode("ascii")[:200])

    if result.returncode == 0 and "QQ_PAIRING_E2E_OK" in output:
        steps = [line for line in output.splitlines() if line.startswith("PASS ")]
        if not steps:
            # The marker alone is not evidence: a journey that prints its OK line
            # without reporting a single step checked nothing.
            print("QQ_PAIRING_E2E_OK appeared with no PASS lines -- refusing to count that")
            print("SHELL_E2E_FAILED")
            return 1
        # The regression is specifically "adopt forgot to restart", so a run that
        # did not observe a restart is not a pass even if every step printed OK.
        if "restarts=1" not in output:
            print("the journey never observed exactly one restart -- the fix is not proven")
            print("SHELL_E2E_FAILED")
            return 1
        print(f"qq pairing e2e passed {len(steps)} step(s)")
        print("SHELL_E2E_OK")
        return 0

    print(f"e2e failed with exit {result.returncode}")
    artifacts = SHELL / "dist" / "qq-pairing-e2e"
    if (artifacts / "report.json").exists():
        print(f"   see {artifacts / 'report.json'} and 01-pairing.png")
    print("SHELL_E2E_FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
