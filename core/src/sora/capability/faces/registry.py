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

# Runtime slots (model-face-routing §1/§4.1). The speaker slot is the only
# true replacement group -- one ConversationModel behind every turn, chosen
# by SORA_MODEL_PROFILE; every other slot is independent and combines freely.
SLOTS: dict[str, tuple[str, ...]] = {
    "speaker": ("chat-openai", "omni-chat", "chat-offline"),
    "voice_out": ("tts-mimo",),
    "call": ("omni-realtime",),
    "perceive": ("asr-openai",),
    # 看：对方发来的图片由这一槽的端口转成一句话（入站消息链的读侧）。
    "see": ("vision-openai",),
    "decide": ("decision-clef",),
}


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
    # Keys that configure the face but whose absence never blocks it: the
    # builder applies defaults. Used by the TTS/realtime/omni optional knobs
    # (voice, model, format) so "configured" keeps meaning "required keys set".
    optional_settings_keys: tuple[str, ...] = ()
    # Slot membership (model-face-routing §4.1): which runtime slot this face
    # competes for, and its candidate order inside that slot. Faces without a
    # slot stay catalog-visible but are never routed by resolve_face.
    slot: str | None = None
    # Required value of the slot's profile switch, if the slot has one. A face
    # whose profile key holds a different value is "configured but not
    # selected" -- available() must say no or the diagnostics lie (D1).
    profile_key: str | None = None
    profile_values: tuple[str, ...] = ()
    # Dotted path to the adapter module's settings resolver (e.g.
    # "sora.ports.model.openai_settings"). The resolver -- not settings_keys --
    # is the construction source of truth: it encodes required-vs-optional,
    # legacy env fallbacks (OPENAI_API_KEY, MIMO_API_KEY) and defaults, which
    # a static key list can only approximate. Availability uses the same
    # resolver, so "the catalog says configured" and "the builder would
    # construct" can never drift apart again.
    settings_resolver: str | None = None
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
        if (self.profile_key is None) != (not self.profile_values):
            raise ValueError(
                "profile_key and profile_values must be declared together"
            )

    def manifest_entry(self) -> dict[str, Any]:
        return {
            "face_id": self.face_id,
            "family": self.family,
            "description": self.description,
            "modalities_out": list(self.modalities_out),
            "capabilities": dict(self.capabilities),
            "context_projection": self.context_projection,
            "ledger_modality": self.ledger_modality,
            "slot": self.slot,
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
        """Existence + configuration + profile switch + reachability.

        Never raises. An unconfigured face is NOT available (a chat gateway
        without a key is not "healthy, just keyless"); a configured face whose
        profile switch points elsewhere is NOT available either -- "available"
        means "would route right now", or the diagnostics lie about a fully
        configured machine (model-face-routing D1). A configured face without
        a probe is available; a probed face additionally passes its TTL cache.
        """
        if not _configured(spec):
            return False
        if not _profile_selects(spec):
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
        selected = {
            spec.face_id for spec in (self.selected_face(sid) for sid in self.slot_ids())
            if spec is not None
        }
        for fid in self.ids():
            spec = self._faces[fid]
            configured = _configured(spec)
            profile_active = _profile_selects(spec)
            rows.append(
                {
                    "face_id": fid,
                    "family": spec.family,
                    "slot": spec.slot,
                    "available": configured and profile_active,
                    "selected": fid in selected,
                    "configured": configured,
                    # Why a configured face is not routable right now; the
                    # settings surface turns this into an actionable hint.
                    "inactive_reason": (
                        None
                        if (configured and profile_active)
                        else (
                            "unconfigured"
                            if not configured
                            else "profile_not_active"
                        )
                    ),
                }
            )
        return rows

    # --- slot routing (model-face-routing §4.1) ---

    def slot_ids(self) -> tuple[str, ...]:
        """Slots that have at least one registered face, in SLOTS order."""
        present = {spec.slot for spec in self._faces.values() if spec.slot}
        return tuple(s for s in SLOTS if s in present)

    def slot_faces(self, slot: str) -> tuple[FaceSpec, ...]:
        """A slot's faces in candidate order (SLOTS declaration = priority).

        Declaration order, not sorted ids: the offline fallback must sit LAST
        in the speaker slot regardless of how face ids sort alphabetically.
        """
        order = SLOTS.get(slot, ())
        declared = tuple(
            spec
            for spec in (self._faces.get(fid) for fid in order)
            if spec is not None
        )
        # Faces registered outside SLOTS keep id order after the declared ones
        # (tests and third-party slots); builtin faces are all declared.
        declared_ids = {spec.face_id for spec in declared}
        extras = tuple(
            spec
            for spec in (self._faces.get(fid) for fid in self.ids())
            if spec is not None and spec.slot == slot and spec.face_id not in declared_ids
        )
        return declared + extras

    def selected_face(self, slot: str) -> FaceSpec | None:
        """The face that WOULD route for this slot right now, or None.

        This is the single selection fact (model-face-routing §4.1): assembly
        asks this once and freezes the answer into CoreContext, so
        autonomy.status and capabilities.list quote one truth instead of each
        re-reading the environment.
        """
        for spec in self.slot_faces(slot):
            if self.available(spec):
                return spec
        return None

    def invalidate_availability(self) -> None:
        self._availability.invalidate()


def _settings_present(keys: tuple[str, ...]) -> bool:
    """Environment half of the probe: pure local check, no network.

    Provider-env file values count (they are injected as env by the shell),
    so this reads the merged view the adapters themselves use.
    """
    required = [k for k in keys if not k.endswith("_PROFILE")]
    if not required:
        return True
    # A face is "configured" when every non-profile key has a value; the
    # profile switch itself decides whether it is ACTIVE.
    return all(_setting_nonempty(k) for k in required)


def _load_resolver(dotted: str) -> Callable[[], dict[str, str] | None]:
    """Import a settings resolver by dotted path, cached by importlib.

    The resolver lives in the adapter module (which pulls no network stack at
    import -- these are the plain ``*_settings_from_env`` functions), so the
    spec stays pure data while availability and construction share ONE
    source of truth.
    """
    from importlib import import_module

    module_name, _, attr = dotted.rpartition(".")
    module = import_module(module_name)
    fn = getattr(module, attr)
    if not callable(fn):  # pragma: no cover - declarative wiring mistake
        raise ValueError(f"settings resolver is not callable: {dotted}")
    return fn


def _configured(spec: FaceSpec) -> bool:
    """Whether the face's own settings resolver would hand over settings.

    With ``settings_resolver`` declared, the adapter module's function is
    authoritative -- it encodes legacy env fallbacks (OPENAI_API_KEY,
    MIMO_API_KEY) and required-vs-optional that a static key list can only
    approximate, so the catalog's "configured" is exactly "buildable".
    Falls back to the static key check for specs without a resolver.
    """
    if spec.settings_resolver is None:
        return _settings_present(spec.settings_keys)
    try:
        return _load_resolver(spec.settings_resolver)() is not None
    except Exception:  # noqa: BLE001 - a broken resolver means unavailable
        logger.warning(
            "face %r settings resolver %r failed; treating as unconfigured",
            spec.face_id,
            spec.settings_resolver,
            exc_info=True,
        )
        return False


def _setting_nonempty(name: str) -> bool:
    import os

    from sora.config import provider_env_file_settings

    return bool(
        os.environ.get(name) or provider_env_file_settings().get(name)
    )


def _setting_value(name: str) -> str:
    import os

    from sora.config import provider_env_file_settings

    return (
        os.environ.get(name, "")
        or provider_env_file_settings().get(name, "")
    ).strip()


def _profile_selects(spec: FaceSpec) -> bool:
    """Whether the slot's profile switch currently points at this face.

    Faces without a profile requirement are always selected by settings; a
    face with ``profile_values`` is selected only when its profile key holds
    one of them. The default value of an absent switch must match the
    runtime builders' default (offline-v1 / disabled), or the catalog and the
    real adapter disagree about what is active.
    """
    if spec.profile_key is None:
        return True
    return _setting_value(spec.profile_key) in spec.profile_values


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
    """Resolve a face's settings; None = unconfigured.

    With ``settings_resolver`` declared, the adapter module's function is
    authoritative and its ADAPTER-SHAPED payload (api_key/base_url/...) is
    returned as-is -- the family builder consumes exactly what the real
    runtime builder consumes, so there is no key-name translation to drift
    (the ASR face passing SORA_* names to a recognizer expecting base_url
    was exactly that drift). Static key fallback: env > provider-env, value
    presence only; optional keys ride along, required keys gate.
    """
    if spec.settings_resolver is not None:
        try:
            return _load_resolver(spec.settings_resolver)()
        except Exception:  # noqa: BLE001 - broken resolver = unconfigured
            logger.warning(
                "face %r settings resolver %r failed in settings_for",
                spec.face_id,
                spec.settings_resolver,
                exc_info=True,
            )
            return None

    import os

    from sora.config import provider_env_file_settings

    file_settings = provider_env_file_settings()

    def pick(name: str) -> str:
        return os.environ.get(name, "") or file_settings.get(name, "")

    out: dict[str, str] = {}
    for key in (*spec.settings_keys, *spec.optional_settings_keys):
        value = pick(key)
        if value:
            out[key] = value
    required = [k for k in spec.settings_keys if not k.endswith("_PROFILE")]
    if required and not all(pick(k) for k in required):
        return None
    return out


def resolve_face(slot: str) -> Any | None:
    """Build the adapter for a slot's first available face; None = zero face.

    The single selection entry point (model-face-routing §4.1): profile
    switches, required-key presence and probe health decide the candidate
    order once, here -- callers never re-derive routing from raw env.
    """
    spec = faces.selected_face(slot)
    if spec is None:
        return None
    return build_face(spec.face_id)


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


def selected_face_ids() -> dict[str, str]:
    """slot -> face_id snapshot of what would route right now.

    Assembly freezes this into CoreContext so the diagnostic surface quotes
    the frozen selection instead of re-reading the environment after startup
    (a settings change mid-process must not retroactively rewrite history).
    """
    return {
        slot: spec.face_id
        for slot in faces.slot_ids()
        if (spec := faces.selected_face(slot)) is not None
    }


# The process-level registry faces/*.py modules register into at import.
faces = FaceRegistry()
FACES = faces._faces  # read-view alias for internal resolution
