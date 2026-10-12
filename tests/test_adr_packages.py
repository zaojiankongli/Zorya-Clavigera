"""The architecture contract's package table matches core/pyproject.toml.

ADR v2 drifted for a month: it listed Alembic, APScheduler, keyring and
pydantic-settings as adopted while none were installed, and readers (agents
included) took the document at its word. Each row of §3.1 now starts its
status with 采用 / 可选 / 未采用, and only package names are in backticks;
this test holds the table to the manifest.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ADR = REPO / "docs" / "spec" / "companion-architecture-v2.md"
PYPROJECT = REPO / "core" / "pyproject.toml"

# Optional components installed on demand, outside the lock file (AGENTS.md).
OUT_OF_LOCK = {"sqlcipher3"}


def _normalise(name: str) -> str:
    return re.split(r"[\[<>=~! ]", name, maxsplit=1)[0].strip().lower().replace("_", "-")


def _manifest() -> tuple[set[str], set[str]]:
    project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]
    required = {_normalise(d) for d in project["dependencies"]}
    optional = {
        _normalise(d) for deps in project.get("optional-dependencies", {}).values() for d in deps
    }
    return required, optional


def _table_rows() -> list[tuple[list[str], str]]:
    text = ADR.read_text(encoding="utf-8")
    section = text[text.index("### 3.1 核心运行包") : text.index("### 3.2 前端与开发包")]
    rows: list[tuple[list[str], str]] = []
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 3 or cells[0] in {"用途", "---"} or set(cells[0]) <= {"-"}:
            continue
        packages = [_normalise(p) for p in re.findall(r"`([^`]+)`", cells[1])]
        rows.append((packages, cells[2]))
    return rows


def test_package_table_status_matches_manifest() -> None:
    required, optional = _manifest()
    rows = _table_rows()
    assert rows, "§3.1 table not found or empty"
    problems: list[str] = []
    for packages, status in rows:
        status_word = next((w for w in ("未采用", "可选", "采用") if status.startswith(w)), None)
        if status_word is None:
            problems.append(f"{packages}: status must start with 采用/可选/未采用: {status!r}")
            continue
        for package in packages:
            if status_word == "采用" and package not in required:
                problems.append(f"{package}: ADR says 采用 but not in [project].dependencies")
            if status_word == "可选" and package not in optional | OUT_OF_LOCK:
                problems.append(f"{package}: ADR says 可选 but not an optional extra")
            if status_word == "未采用" and package in required | optional:
                problems.append(f"{package}: ADR says 未采用 but pyproject declares it")
    assert not problems, "\n".join(problems)


def test_every_runtime_dependency_is_in_the_table() -> None:
    required, _ = _manifest()
    listed = {p for packages, _ in _table_rows() for p in packages}
    missing = sorted(required - listed)
    assert not missing, f"runtime dependencies missing from ADR §3.1: {missing}"
