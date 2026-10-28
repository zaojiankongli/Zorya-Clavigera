"""CoreContext attribute contract (architecture-evolution §7.2 S6).

CoreContext is a 60-odd attribute bag passed as ``ctx: Any`` to every IPC
handler, the gateway and the producer registry, and the project runs no type
checker -- so ``ctx.relatonship`` would only fail at runtime, in whichever
branch happened to execute. Grouping the bag by domain was considered and
deferred (41 of the attributes have exactly one consumer domain, so the split
would be mechanical churn, not relief); this file pins the contract instead:

1. every attribute read or written through ``ctx`` -- including the
   ``getattr(ctx, "...")`` and ``requires=(...)`` string forms -- is declared
   on CoreContext;
2. writes after construction go only to the declared late-bound / session-state
   attributes, so the bag does not quietly become a shared-state bus;
3. every declared attribute has a reader (no dead fields).
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "core" / "src" / "sora"
SERVER = SRC / "ipc" / "server.py"
# Modules that hold a CoreContext (as ``ctx`` or ``self.ctx``).
CONSUMERS = [
    SERVER,
    SRC / "app.py",
    SRC / "gateway" / "service.py",
    *sorted((SRC / "ipc" / "handlers").glob("*.py")),
]

# Assigned after construction, with the reason it cannot be a constructor arg.
LATE_BOUND = {
    "runs": "RunController needs ctx.emit, so it is built after ctx",
    "tools": "ToolRuntime is built alongside RunController",
    "committer": "built alongside RunController",
    "gateway": "LocalChannelGateway takes ctx itself",
    "autonomy_start_heartbeat": "LifeLoop needs runs.has_active_run",
    "autonomy_heartbeat_running": "LifeLoop needs runs.has_active_run",
    "on_vault_unlocked": (
        "the sealed-boot completion callback closes over the holder, which only "
        "exists inside run_forever (S2b)"
    ),
}
# Session state handlers own and mutate; each is the single home of that fact.
SESSION_STATE = {
    "presentation": "presentation.set/reset replace the current presentation",
    # P-317: one fact with one owner -- when the person pinned her face, her mood
    # stops moving it. Kept beside `presentation` because it qualifies that state.
    "presentation_emotion_pinned": (
        "presentation.set with an explicit emotion pins the face; reset unpins it"
    ),
    "autonomy_policy": "autonomy.configure applies the effective policy",
    "autonomy_budget": "autonomy.configure applies the effective budget",
    "autonomy_last_reason": "life tick records why it did nothing (autonomy.status)",
    "_realtime": "the one live omni voice session",
    "_realtime_pump": "its receive pump task",
    # Sealed boot (S4): the window ends when the unlock lands, and the very reply
    # that ends it must stop saying "blocked" -- otherwise the shell keeps its
    # unlock screen up over a Core that is fully assembled.
    "startup_blocked": "vault.unlock clears it once the runtime is assembled",
    "startup_block_reason": "cleared with startup_blocked (they are one fact)",
}


def _declared() -> set[str]:
    tree = ast.parse(SERVER.read_text(encoding="utf-8"))
    cls = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == "CoreContext")
    names: set[str] = set()
    for node in cls.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name != "__init__":
            names.add(node.name)
    init = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "__init__")
    for node in ast.walk(init):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "self"
            and isinstance(node.ctx, ast.Store)
        ):
            names.add(node.attr)
    return names


def _is_ctx(node: ast.AST) -> bool:
    if isinstance(node, ast.Name):
        return node.id == "ctx"
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "ctx"
        and isinstance(node.value, ast.Name)
        and node.value.id == "self"
    )


def _accesses() -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """(reads, writes): attribute -> files, from every consumer module."""
    reads: dict[str, set[str]] = {}
    writes: dict[str, set[str]] = {}
    for path in CONSUMERS:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        where = path.relative_to(SRC).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and _is_ctx(node.value):
                bucket = writes if isinstance(node.ctx, ast.Store) else reads
                bucket.setdefault(node.attr, set()).add(where)
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "getattr"
                and len(node.args) >= 2
                and _is_ctx(node.args[0])
                and isinstance(node.args[1], ast.Constant)
            ):
                reads.setdefault(str(node.args[1].value), set()).add(where)
            elif isinstance(node, ast.keyword) and node.arg == "requires":
                # ProducerRegistry resolves these names with getattr(ctx, name).
                for elt in getattr(node.value, "elts", []):
                    if isinstance(elt, ast.Constant):
                        reads.setdefault(str(elt.value), set()).add(where)
    # Inside the class itself, self.X reads count (emit uses _emitters, ...).
    tree = ast.parse(SERVER.read_text(encoding="utf-8"))
    cls = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == "CoreContext")
    for node in ast.walk(cls):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "self"
            and isinstance(node.ctx, ast.Load)
        ):
            reads.setdefault(node.attr, set()).add("ipc/server.py:CoreContext")
    return reads, writes


def test_every_ctx_access_is_declared() -> None:
    declared = _declared()
    reads, writes = _accesses()
    unknown = {
        f"{name} ({', '.join(sorted(files))})"
        for name, files in {**reads, **writes}.items()
        if name not in declared
    }
    assert not unknown, f"ctx attributes not declared on CoreContext: {sorted(unknown)}"


def test_post_construction_writes_are_declared() -> None:
    _, writes = _accesses()
    allowed = LATE_BOUND.keys() | SESSION_STATE.keys()
    undeclared = {
        f"{name} ({', '.join(sorted(files))})"
        for name, files in writes.items()
        if name not in allowed
    }
    assert not undeclared, (
        "new mutable state on ctx; add it to LATE_BOUND/SESSION_STATE with a "
        f"reason, or give it a proper owner: {sorted(undeclared)}"
    )
    stale = sorted(allowed - writes.keys())
    assert not stale, f"no longer written after construction, drop from the list: {stale}"


def test_every_declared_attribute_has_a_reader() -> None:
    reads, _ = _accesses()
    dead = sorted(n for n in _declared() if n not in reads)
    assert not dead, f"CoreContext attributes nobody reads: {dead}"
