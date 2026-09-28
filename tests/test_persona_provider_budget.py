"""Provider A/B budget gates: arithmetic and config checks precede any network.

The provider dialogue eval must never reach the network before its dry-run
budget check passes, and an unconfigured chat provider is a SKIP — never an
implicit live call.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "core" / "scripts" / "eval_persona_dialogue.py"
CORE_DIR = SCRIPT.parents[1]
DATASET = CORE_DIR.parent / "evals" / "persona_dialogue_v1.json"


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
    # cases x 2 profiles: the run must refuse before any request, regardless of provider
    # configuration. The bound is derived from the checked-in dataset instead of being
    # copied here, because adding evaluation cases silently raised the real request
    # budget -- the hand-written 16 was exactly what went stale when the own_life cases
    # landed, and a stale literal in a test reads like a passing guard.
    monkeypatch.setenv("SORA_OPENAI_API_KEY", "budget-test-key")
    dataset = json.loads(DATASET.read_text(encoding="utf-8"))
    expected_bound = len(dataset["cases"]) * 2
    completed = _run("--provider", "--max-requests", "12")
    assert "PROVIDER_BUDGET_FAIL" in completed.stdout
    assert f"request_upper_bound={expected_bound}" in completed.stdout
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
