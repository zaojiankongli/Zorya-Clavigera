"""Two-level capability registration: catalog (top) + domain registries.

Design: docs/compose/spec/utterance-ledger-plan-20261011.md §7-§8 (v3).
Top level follows the Hermes agent registry discipline (analysis doc 05):

- Declaration-as-registration: a module-level ``registry.register(...)``
  call inside ``sora/capability/faces/*.py`` is the whole procedure; there
  is no central list to keep in sync.
- ``discover_capabilities()`` is the Sora adaptation of Hermes'
  ``discover_builtin_tools()``: an AST pre-scan imports only modules whose
  top level actually registers, and one broken module degrades to "one
  fewer face" (warning logged), never a failed startup. The divergence is
  deliberate and mirrors the tool-registry slice: Hermes fires discovery as
  an import side effect (developer tool, plugins are routine); Sora is a
  frozen onedir desktop companion that calls discovery explicitly once at
  assembly time so startup stays deterministic.
- A probe failure (check_fn False or raising) marks ONE face unavailable.
  The rest of the software keeps working -- the zero-provider fallbacks are
  the normal shape here, not an emergency path.

The catalog itself carries no domain knowledge: it knows that a category
exists and holds its registry handle. Domain semantics (approval flows,
context projections, probe TTLs) live in the domain registries.
"""

from __future__ import annotations

import ast
import importlib
import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

logger = logging.getLogger(__name__)


class DomainRegistry(Protocol):
    """What the catalog requires of a domain registry -- and nothing more.

    Three methods, all domain-agnostic: the catalog never learns what a
    "tool" or a "face" is, it only counts and probes them.
    """

    def entries(self) -> int: ...

    def healthy_count(self) -> int: ...
        # ^ how many entries currently pass their availability checks

    def diagnostics(self) -> list[dict[str, Any]]: ...
        # ^ per-entry status rows for the settings/diagnostic surface


@dataclass(frozen=True, slots=True)
class CapabilityCategory:
    """One declared capability category in the system-wide catalog.

    Registering a category is the top-level step ("this kind of thing
    exists"); binding a concrete item happens in that category's domain
    registry ("register again at the adapter layer") -- the two-level
    registration the product asked for.
    """

    name: str  # "model_faces" | "tools" | "sensors" | ...
    description: str
    registry: DomainRegistry


class CapabilityCatalog:
    """Process-level, immutable-after-assembly catalog of categories.

    Same-name registration is rejected by default (a category declared twice
    is a startup wiring mistake, and it must be loud, not silent): Hermes'
    default-deny override policy applied one level up.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._categories: dict[str, CapabilityCategory] = {}

    def register(self, category: CapabilityCategory, *, override: bool = False) -> bool:
        with self._lock:
            existing = self._categories.get(category.name)
            if existing is not None and not override:
                logger.error(
                    "capability category REJECTED: %r already declared by %r",
                    category.name,
                    existing.description,
                )
                return False
            self._categories[category.name] = category
            return True

    def get(self, name: str) -> CapabilityCategory | None:
        with self._lock:
            return self._categories.get(name)

    def mount(self, category: CapabilityCategory) -> bool:
        """Attach a domain registry after initial assembly (same rules as
        register). Lets the catalog exist before late-constructed domains
        (e.g. the tool runtime) without ordering the whole app around it."""
        return self.register(category)

    def names(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._categories))

    def overview(self) -> list[dict[str, Any]]:
        """Catalog view for the settings/diagnostic surface (read-only).

        One row per category: how many entries, how many currently healthy.
        A probe failure shows up here as a number, never as an exception.
        """
        rows: list[dict[str, Any]] = []
        for name in self.names():
            category = self._categories[name]
            try:
                total = category.registry.entries()
                healthy = category.registry.healthy_count()
                detail = category.registry.diagnostics()
            except Exception:  # noqa: BLE001 - diagnostics must never raise
                logger.warning("category %r diagnostics failed", name, exc_info=True)
                total, healthy, detail = 0, 0, []
            rows.append(
                {
                    "name": name,
                    "description": category.description,
                    "entries": total,
                    "healthy": healthy,
                    "detail": detail,
                }
            )
        return rows


def _module_registers_faces(module_path: Path, registry_attr: str) -> bool:
    """True when the module has a top-level ``<registry>.register(...)`` call.

    Hermes 05 (registry.py:43): only module-body statements count, so helper
    modules that register inside a function are not picked up. AST, not
    regex, for the same reason -- a call in a comment or a nested def must
    not trigger an import.
    """
    try:
        tree = ast.parse(module_path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        # 读不动或语法坏了，这个模块的面就永远不会注册：工具会像「不存在」一样
        # 消失，所以这里必须留下文件名。
        logger.warning("face module could not be parsed: %s", module_path.name, exc_info=True)
        return False
    for node in tree.body:
        if not isinstance(node, ast.Expr) or not isinstance(node.value, ast.Call):
            continue
        func = node.value.func
        target = None
        if isinstance(func, ast.Attribute) and func.attr == "register":
            target = func.value
        if target is None:
            continue
        if isinstance(target, ast.Name) and target.id == registry_attr:
            return True
        if (
            isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and target.value.id == registry_attr
        ):
            return True
    return False


def discover_capabilities(package_dir: Path | None = None) -> list[str]:
    """Import face modules whose top level registers; skip the rest.

    The Sora adaptation of Hermes' ``discover_builtin_tools``: AST pre-scan
    decides which modules to import (no central list), and a module that
    fails to import degrades to a warning -- "one fewer face", never a dead
    process.
    """
    if package_dir is None:
        package_dir = Path(__file__).parent / "faces"
    if not package_dir.is_dir():
        return []
    imported: list[str] = []
    for path in sorted(package_dir.glob("*.py")):
        if path.name.startswith("_") or path.name == "registry.py":
            continue
        if not _module_registers_faces(path, "faces"):
            continue
        module_name = f"sora.capability.faces.{path.stem}"
        try:
            importlib.import_module(module_name)
            imported.append(module_name)
        except Exception:  # noqa: BLE001 - one broken module, not one dead app
            logger.warning("could not import face module %s", module_name, exc_info=True)
    return imported
