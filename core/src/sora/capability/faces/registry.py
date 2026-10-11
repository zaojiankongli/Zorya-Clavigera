"""Model-face adapter registry: existence, capability declaration, probing.

Design: docs/compose/spec/utterance-ledger-plan-20261011.md §8.2-§8.3.
A face is one way the companion speaks or perceives ("chat over an
OpenAI-compatible gateway", "omni voice chat", "realtime call", "TTS",
"decision classifier"). Registration is declarative -- the entry states the
adapter family, output modalities, capabilities (never guessed from a model
name), the context projection it consumes and the ledger modality it
produces, plus an optional ``check_fn`` probe.

The three-level discipline mirrors the tool registry (Hermes 05):

- existence: ``faces.register(FaceSpec(...))`` at module top level;
- availability: ``check_fn`` through the TTL+grace cache -- a probe that
  fails (or raises) hides ONE face; the software keeps working and the
  zero-provider fallbacks are the normal shape, not an emergency;
- use: ``build_face(face_id)`` resolves settings and constructs the
  adapter declared by the family.
"""

from __future__ import annotations

import logging
import threading
import time as time_mod
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sora.capability.tools import _AvailabilityCache

logger = logging.getLogger(__name__)

CheckFn = Callable[[], bool]


def _default_clock() -> float:
    return time_mod.monotonic()


CONTEXT_PROJECTIONS = frozenset(
    {"full", "instructions_snapshot", "style_line", "none"}
)
LEDGER_MODALITIES = frozenset({"text", "voice", "call", "image"})


@dataclass(frozen=True, slots=True)
class FaceSpec:
    """Declarative metadata for one model face (Hermes ``ToolEntry`` shape).

    ``family`` names an adapter constructor registered separately in
    ``FAMILY_BUILDERS``; keeping the builder out of the spec lets spec
    modules stay pure data (importable for AST discovery without importing
    network stacks).
    """

    face_id: str
    family: str
    description: str
    modalities_out: tuple[str, ...]
    capabilities: dict[str, bool]
    context_projection: str
    ledger_modality: str
    settings_keys: tuple[str, ...] = ()
    check_fn: CheckFn | None = None

    def __post_init__(self) -> None:
        if not self.face_id.strip():
            raise ValueError("face id must be non-empty")
        if self.context_projection not in CONTEXT_PROJECTIONS:
            raise ValueError(
                f"unknown context projection: {self.context_projection}"
            )
        if self.ledger_modality not in LEDGER_MODALITIES:
            raise ValueError(f"unknown ledger modality: {self.ledger_modality}")
        if not self.modalities_out:
            raise ValueError("face must declare at least one output modality")

    def manifest_entry(self) -> dict[str, Any]:
        return {
            "face_id": self.face_id,
            "family": self.family,
            "description": self.description,
            "modalities_out": list(self.modalities_out),
            "capabilities": dict(self.capabilities),
            "context_projection": self.context_projection,
            "ledger_modality": self.ledger_modality,
        }


class FaceRegistry:
    """face_id -> FaceSpec with conflict policy, probes and domain protocol.

    Implements the catalog's ``DomainRegistry`` protocol (entries /
    healthy_count / diagnostics) so the top level stays domain-blind.
    """

    def __init__(self, *, clock: Callable[[], float] | None = None) -> None:
        self._lock = threading.Lock()
        self._faces: dict[str, FaceSpec] = {}
        if clock is None:
            self._availability = _AvailabilityCache()
        else:
            self._availability = _AvailabilityCache(clock=clock)
        self._generation = 0

    @property
    def generation(self) -> int:
        return self._generation

    def register(self, spec: FaceSpec, *, override: bool = False) -> bool:
        """Same id+family refreshes silently; same id across families is
        rejected unless ``override=True`` (Hermes' default-deny policy)."""
        with self._lock:
            existing = self._faces.get(spec.face_id)
            if existing is not None and existing.family != spec.family:
                if not override:
                    logger.error(
                        "face registration REJECTED: %r (family %r) would "
                        "shadow existing family %r",
                        spec.face_id,
                        spec.family,
                        existing.family,
                    )
                    return False
                logger.info(
                    "face %r: family %r overriding %r (override=True opt-in)",
                    spec.face_id,
                    spec.family,
                    existing.family,
                )
            self._faces[spec.face_id] = spec
            self._generation += 1
            return True

    def get(self, face_id: str) -> FaceSpec | None:
        with self._lock:
            return self._faces.get(face_id)

    def ids(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._faces))

    def available(self, spec: FaceSpec) -> bool:
        """Existence + configuration + environment + reachability.

        Never raises. An unconfigured face is NOT available (a chat gateway
        without a key is not "healthy, just keyless"); a configured face
        without a probe is available (offline/default faces never needed the
        network); a probed face additionally passes its TTL-cached check.
        """
        if not _settings_present(spec.settings_keys):
            return False
        if spec.check_fn is None:
            return True
        return self._availability.available(spec.check_fn)

    def available_ids(self) -> tuple[str, ...]:
        return tuple(fid for fid in self.ids() if self.available(self._faces[fid]))

    def manifest(self, *, only_available: bool = False) -> list[dict[str, Any]]:
        rows = []
        for fid in self.ids():
            spec = self._faces[fid]
            if only_available and not self.available(spec):
                continue
            rows.append(spec.manifest_entry())
        return rows

    # --- DomainRegistry protocol (for the top-level catalog) ---

    def entries(self) -> int:
        return len(self.ids())

    def healthy_count(self) -> int:
        return len(self.available_ids())

    def diagnostics(self) -> list[dict[str, Any]]:
        rows = []
        for fid in self.ids():
            spec = self._faces[fid]
            rows.append(
                {
                    "face_id": fid,
                    "family": spec.family,
                    "available": self.available(spec),
                    "configured": _settings_present(spec.settings_keys),
                }
            )
        return rows

    def invalidate_availability(self) -> None:
        self._availability.invalidate()


def _settings_present(keys: tuple[str, ...]) -> bool:
    """Environment half of the probe: pure local check, no network.

    Provider-env file values count (they are injected as env by the shell),
    so this reads the merged view the adapters themselves use.
    """
    import os

    from sora.config import provider_env_file_settings

    file_settings = provider_env_file_settings()

    def present(name: str) -> bool:
        return bool(os.environ.get(name) or file_settings.get(name))

    required = [k for k in keys if not k.endswith("_PROFILE")]
    if not required:
        return True
    # A face is "configured" when every non-profile key has a value; the
    # profile switch itself decides whether it is ACTIVE.
    return all(present(k) for k in required)


# --- family builders: family name -> adapter constructor ---

FAMILY_BUILDERS: dict[str, Callable[[dict[str, str]], Any]] = {}


def register_family(name: str, builder: Callable[[dict[str, str]], Any]) -> None:
    """Declare how a family constructs its adapter from resolved settings.

    Builders live here (not in FaceSpec) so spec modules stay importable
    without pulling network stacks -- the AST discovery pass only imports
    modules that register faces, and those modules register pure data.
    Idempotent for the same builder: reassembly (tests, app restarts in one
    process) must not explode; a DIFFERENT builder under the same family name
    is a wiring mistake and stays loud.
    """
    existing = FAMILY_BUILDERS.get(name)
    if existing is not None and existing is not builder:
        raise ValueError(f"family already registered: {name}")
    FAMILY_BUILDERS[name] = builder


def settings_for(spec: FaceSpec) -> dict[str, str] | None:
    """Resolve a face's settings (env > provider-env); None = unconfigured."""
    import os

    from sora.config import provider_env_file_settings

    file_settings = provider_env_file_settings()

    def pick(name: str) -> str:
        return os.environ.get(name, "") or file_settings.get(name, "")

    out: dict[str, str] = {}
    for key in spec.settings_keys:
        value = pick(key)
        if value:
            out[key] = value
    required = [k for k in spec.settings_keys if not k.endswith("_PROFILE")]
    if required and not all(pick(k) for k in required):
        return None
    return out


def build_face(face_id: str) -> Any | None:
    """Construct the face's adapter; None when unconfigured or unbuildable.

    Never raises for missing configuration -- the caller's zero-provider
    fallback is the designed behavior, not an error path.
    """
    spec = FACES.get(face_id)
    if spec is None:
        return None
    builder = FAMILY_BUILDERS.get(spec.family)
    if builder is None:
        logger.warning("face %r has no builder for family %r", face_id, spec.family)
        return None
    settings = settings_for(spec)
    if settings is None:
        return None
    try:
        return builder(settings)
    except Exception:  # noqa: BLE001 - a broken face degrades, never crashes
        logger.warning("face %r construction failed", face_id, exc_info=True)
        return None


# The process-level registry faces/*.py modules register into at import.
faces = FaceRegistry()
FACES = faces._faces  # read-view alias for internal resolution
