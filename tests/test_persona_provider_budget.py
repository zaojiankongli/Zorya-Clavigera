"""Provider A/B budget gates: arithmetic and config checks precede any network.

The provider dialogue eval must never reach the network before its dry-run
budget check passes, and an unconfigured chat provider is a SKIP — never an
implicit live call.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "core" / "scripts" / "eval_persona_dialogue.py"
CORE_DIR = SCRIPT.parents[1]


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        cwd=CORE_DIR,
        env=None,
    )


def test_provider_ab_budget_check_fails_before_any_network(monkeypatch) -> None:
    # 8 cases x 2 profiles = 16 > 12: the run must refuse before any request,
    # regardless of provider configuration. The upper bound itself proves the
    # two-profile arithmetic.
    monkeypatch.setenv("SORA_OPENAI_API_KEY", "budget-test-key")
    completed = _run("--provider", "--max-requests", "12")
    assert "PROVIDER_BUDGET_FAIL" in completed.stdout
    assert "request_upper_bound=16" in completed.stdout
    assert "SKIP PROVIDER_BUDGET" in completed.stdout
    assert completed.returncode == 2


def test_provider_ab_skips_cleanly_when_chat_provider_unconfigured(monkeypatch) -> None:
    for name in ("SORA_OPENAI_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    # The conftest fixture keeps the local config file away, so
    # openai_settings() is None and the run is a SKIP with zero requests.
    completed = _run("--provider", "--max-requests", "64")
    assert "SKIP PROVIDER_BUDGET" in completed.stdout
    assert "chat provider unconfigured" in completed.stdout
    assert "PERSONA_DIALOGUE_PROVIDER_SKIPPED" in completed.stdout
    assert completed.returncode == 0
