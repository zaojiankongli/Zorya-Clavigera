"""A run failure must not send the user to check something that is not broken (P-365).

The shell turns Core's run reason into the sentence under the failed bubble. Measured
2026-10-29 against the configured provider: a real completion answered **HTTP 503
"ServiceUnavailableError: The request queue is full."**, Core recorded
`model_provider_http_error (HTTP 503)`, and `describeRunError` threw the status away and
rendered

    模型服务返回了错误（检查 API Key、模型名和额度）。

-- i.e. it told the person to inspect the key and the model name, the two things that were
working, and said nothing about the provider being busy. The shell has no JS test runner
(only eslint and the build), but Node 24 can import the TS module directly, so the sentence
is checked as BEHAVIOUR by `shell/e2e/core-error-text.test.mjs` rather than as source text.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from node_runtime import find_node

SHELL = Path(__file__).resolve().parent.parent / "shell"
SCRIPT = SHELL / "e2e" / "core-error-text.test.mjs"


def test_run_error_sentences_follow_the_http_status() -> None:
    node = find_node()
    if node is None:
        pytest.skip("node is not on PATH; the sentence check needs it")
    assert SCRIPT.exists(), f"{SCRIPT} is the check itself"

    result = subprocess.run(
        [node, str(SCRIPT)],
        cwd=SHELL,
        capture_output=True,
        text=True,
        timeout=180,
    )

    assert result.returncode == 0, (
        "a run-error sentence sends the user to the wrong place:\n"
        f"stdout: {result.stdout[-2000:]}\nstderr: {result.stderr[-2000:]}"
    )
    assert "CORE_ERROR_TEXT_OK" in result.stdout, (
        "the check must print its own marker; a silent pass is not a pass"
    )
