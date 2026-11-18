"""Static architecture gates for core/src/sora (ADR §4.1).

Two contracts, both read from source so they cost nothing at runtime:

1. Layering: a module may import from its own layer or lower layers. An
   upward import is allowed only when listed in ALLOWED_UPWARD with a reason;
   the list is a ratchet -- a new violation fails, and an entry whose import
   disappeared fails too, so the list only shrinks.
2. Tooling isolation: evaluation/measurement modules are never reachable from
   the production entry point (``sora.__main__``), so they stay out of the
   frozen Core and production code cannot start depending on eval fixtures.

``if TYPE_CHECKING:`` imports are ignored (no runtime edge). Function-local
imports count: a lazy import is still a dependency, just a deferred one.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "core" / "src" / "sora"

LAYERS: tuple[tuple[str, ...], ...] = (
    # provider_env is pure declaration data (dataclasses + stdlib only): the one
    # place the provider config surface is defined, consumed by codegen and by
    # Core. It imports nothing, so it belongs with the foundation.
    # health is stdlib-only bookkeeping every layer may report into; it imports
    # nothing from sora, so it belongs with the foundation.
    # toolchain is stdlib-only lookup of node/pnpm for the gates and the node
    # behaviour checks; it imports nothing from sora, so it belongs with the foundation.
    (
        "__init__", "config", "protocol", "vector_math", "scratch", "subproc", "provider_env",
        "health", "toolchain",
    ),  # 0 foundation
    ("ports", "store", "continuity"),  # 1 infrastructure
    ("cognition", "presence", "inner", "persona", "gateway", "memory"),  # 2 domain
    ("capability", "application"),  # 3 services
    ("runtime",),  # 4 turn orchestration
    ("ipc",),  # 5 transport
    ("app", "__main__"),  # 6 composition root
)

# Offline evaluation / measurement code. Lives in the package for script and
# test convenience; must never be on the production import path.
TOOLING_TOP = {"evaluation", "evaluation_data", "quality_diagnostics", "reporting", "performance"}
TOOLING_MODULES = {
    "sora.cognition.open_retrieval_provider",
    "sora.cognition.open_retrieval_runner",
}

# (importer, imported module) -> why it is tolerated. Shrink, never grow casually.
ALLOWED_UPWARD: dict[tuple[str, str], str] = {
    ("sora.config", "sora.application.activity_autonomy"): (
        "config parses env into AutonomyPolicy; type lives with its consumer"
    ),
    ("sora.config", "sora.application.activity_budget"): (
        "config parses env into BudgetLimits; type lives with its consumer"
    ),
    ("sora.config", "sora.continuity.vault"): (
        "provider secrets reuse the vault's DPAPI seam; moving it down would "
        "split the vault exception hierarchy callers catch"
    ),
    ("sora.store.db", "sora.cognition.lifecycle"): (
        "a historical data migration reuses forget/invalidate logic; should be "
        "frozen into the migration so later domain edits cannot change it"
    ),
}


TOOLING_LAYER = len(LAYERS)  # above everything: production may never import it


def _layer_of(module: str) -> int:
    if _is_tooling(module):
        return TOOLING_LAYER
    top = module.split(".")[1] if "." in module else "__init__"
    for index, names in enumerate(LAYERS):
        if top in names:
            return index
    raise AssertionError(f"{module}: top-level package {top!r} has no layer; add it to LAYERS")


def _is_tooling(module: str) -> bool:
    parts = module.split(".")
    return (
        (len(parts) > 1 and parts[1] in TOOLING_TOP)
        or module in TOOLING_MODULES
        or parts[-1].endswith("_eval")
    )


def _module_name(path: Path) -> str:
    parts = path.relative_to(SRC).with_suffix("").parts
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(("sora", *parts))


def _runtime_imports(path: Path) -> set[str]:
    """Absolute sora.* modules imported outside ``if TYPE_CHECKING:``."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skipped: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and ast.unparse(node.test) in {
            "TYPE_CHECKING",
            "typing.TYPE_CHECKING",
        }:
            skipped.update(id(n) for stmt in node.body for n in ast.walk(stmt))
    found: set[str] = set()
    for node in ast.walk(tree):
        if id(node) in skipped:
            continue
        if (
            isinstance(node, ast.ImportFrom)
            and node.module
            and (node.module == "sora" or node.module.startswith("sora."))
        ):
            assert node.level == 0
            found.add(node.module)
            # `from pkg import submodule` -- kept only if it names a real module
            found.update(f"{node.module}.{a.name}" for a in node.names)
        elif isinstance(node, ast.Import):
            found.update(a.name for a in node.names if a.name.startswith("sora."))
    return found


def _graph() -> dict[str, set[str]]:
    modules = {_module_name(p): p for p in SRC.rglob("*.py")}
    return {name: _runtime_imports(path) & modules.keys() for name, path in modules.items()}


def test_imports_respect_layers() -> None:
    violations: set[tuple[str, str]] = set()
    for importer, imported in _graph().items():
        if _is_tooling(importer):
            continue
        for target in imported:
            if _layer_of(target) > _layer_of(importer):
                violations.add((importer, target))
    new = sorted(violations - ALLOWED_UPWARD.keys())
    stale = sorted(ALLOWED_UPWARD.keys() - violations)
    assert not new, f"upward imports (move the code down or justify in ALLOWED_UPWARD): {new}"
    assert not stale, f"ALLOWED_UPWARD entries no longer needed, delete them: {stale}"


def test_tooling_unreachable_from_entry_point() -> None:
    graph = _graph()
    seen: set[str] = set()
    stack = ["sora.__main__"]
    while stack:
        module = stack.pop()
        if module in seen:
            continue
        seen.add(module)
        parts = module.split(".")
        stack.extend(".".join(parts[:i]) for i in range(1, len(parts)))  # parent __init__
        stack.extend(graph.get(module, ()))
    reached = sorted(m for m in seen if m in graph and _is_tooling(m))
    assert not reached, f"evaluation code on the production import path: {reached}"


def test_every_top_level_package_has_a_layer() -> None:
    for module in _graph():
        _layer_of(module)
