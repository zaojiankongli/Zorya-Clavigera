"""Protocol surface governance (architecture-evolution §7.2 S7).

The F2 drift (Core emitting life.snapshot_changed before the EventType
declared it) exposed the gap: CommandType has an enum + TS generation,
the EVENT surface had neither gate. Two invariants here:

1. every string literal Core emits (``emit("...")`` / ``_broadcast(...)``)
   is a declared EventType value;
2. the generated TypeScript EventType union contains every Python enum
   value (a stale regeneration cannot ship).

Source-scan based, no runtime needed; fails name the offending literal.
"""

from __future__ import annotations

import re
from pathlib import Path

from sora.protocol.messages import EventType

REPO_ROOT = Path(__file__).resolve().parents[1]
CORE_SRC = REPO_ROOT / "core" / "src" / "sora"
TS_ENVELOPE = REPO_ROOT / "packages" / "protocol" / "src" / "envelope.ts"

_EMIT_PATTERNS = (
    re.compile(r"""emit\(\s*["']([a-z][a-z0-9_.]+)["']"""),
    re.compile(r"""_broadcast\(\s*["']([a-z][a-z0-9_.]+)["']"""),
    # make_*_event builders carry event names too (they become envelopes).
    re.compile(r"""make_conversation_event\(\s*["']([a-z][a-z0-9_.]+)["']"""),
)


def _emitted_literals() -> set[str]:
    found: set[str] = set()
    for path in CORE_SRC.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        for pattern in _EMIT_PATTERNS:
            found.update(pattern.findall(text))
    return found


def test_every_emitted_event_is_declared() -> None:
    declared = {str(event) for event in EventType}
    emitted = _emitted_literals()
    undeclared = sorted(emitted - declared)
    assert not undeclared, f"emitted but undeclared events: {undeclared}"


def test_ts_event_union_covers_python_enum() -> None:
    declared = {str(event) for event in EventType}
    ts_text = TS_ENVELOPE.read_text(encoding="utf-8")
    match = re.search(r"export type EventType = ([^;]+);", ts_text)
    assert match is not None, "TS EventType union not found"
    ts_literals = set(re.findall(r"'([a-z][a-z0-9_.]+)'", match.group(1)))
    missing = sorted(declared - ts_literals)
    assert not missing, (
        f"regenerate the protocol: TS missing {missing} "
        "(uv run python scripts/generate_protocol.py)"
    )
