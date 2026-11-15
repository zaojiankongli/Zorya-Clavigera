from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def test_prompt_assembly_emits_registered_metric_artifact(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    output = tmp_path / "prompt-assembly.json"
    result = subprocess.run(
        [
            sys.executable,
            str(root / "core" / "scripts" / "prompt_assembly.py"),
            "--json-out",
            str(output),
        ],
        cwd=root / "core",
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["report_type"] == "performance-metric"
    assert report["measurement"] == {
        "id": "prompt-assembly",
        "performance_component": "ai-runtime",
        "provider": "disabled",
        "basis": "offline-stand-in",
    }
    metrics = report["metrics"]
    assert metrics["units"] == "milliseconds"
    assert metrics["steps"]
    assert metrics["serial_to_concurrent_ratio"] > 0
    assert metrics["winner"] in {"serial", "gather"}
    assert metrics["context_builder"]["items"] == 24
    assert metrics["context_builder"]["included_items"] > 0
    assert metrics["context_builder"]["section_usage"]
    assert metrics["context_builder"]["drop_reasons"]
    assert metrics["context_builder"]["median_ms"] >= 0
    assert metrics["nickname_lookup_ab"]["winner"] in {"direct", "legacy"}
    assert metrics["nickname_lookup_ab"]["direct_to_legacy_ratio"] > 0
