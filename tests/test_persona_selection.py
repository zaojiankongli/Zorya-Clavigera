"""Persona selection: a pack profile can become THE persona (P0/B4 closure).

The previous slice converted packs into profiles and stopped at "which one is
active is a product decision". This slice makes the decision exist, the way
SORA_MODEL_PROFILE already works: an env-selected profile id, resolved against
a merged registry (built-ins + verified pack profiles), fail-soft on an
unknown selection — a bad name must fall back to the shipped persona AND be
reported, not crash the composition and not silently pretend nothing happened.
"""

from __future__ import annotations

from pathlib import Path

from sora.capability.content_pack import persona_registry_from_pack_selection
from sora.persona.registry import PersonaProfile, PersonaProfileRegistry

REPO = Path(__file__).resolve().parents[1]


def _registry_with_pack() -> PersonaProfileRegistry:
    from sora.persona.registry import PersonaBlockSpec

    pack_profile = PersonaProfile(
        id="calm-persona",
        version="1",
        blocks=(
            PersonaBlockSpec(
                id="calm-persona.block-10",
                version="1",
                order=10,
                section="persona",
                text="平静一点。",
            ),
        ),
    )
    return PersonaProfileRegistry().register(pack_profile)


def test_unknown_selection_falls_back_to_default() -> None:
    """A name nobody registered must not crash composition."""

    registry = _registry_with_pack()
    resolved = persona_registry_from_pack_selection(
        registry, "no-such-persona", default_profile_id="conversation-v2"
    )
    assert resolved.selected.id == "conversation-v2"
    assert resolved.fallback_reason is not None
    assert "no-such-persona" in resolved.fallback_reason


def test_a_pack_profile_can_be_selected() -> None:
    """A verified pack id selects its own profile."""

    registry = _registry_with_pack()
    resolved = persona_registry_from_pack_selection(
        registry, "calm-persona", default_profile_id="conversation-v2"
    )
    assert resolved.selected.id == "calm-persona"
    assert resolved.fallback_reason is None


def test_none_selection_selects_the_default() -> None:
    """No selection is the shipped behavior, unchanged."""

    registry = _registry_with_pack()
    resolved = persona_registry_from_pack_selection(
        registry, None, default_profile_id="conversation-v2"
    )
    assert resolved.selected.id == "conversation-v2"
    assert resolved.fallback_reason is None


def test_a_blank_selection_is_the_same_as_none() -> None:
    registry = _registry_with_pack()
    resolved = persona_registry_from_pack_selection(
        registry, "   ", default_profile_id="conversation-v2"
    )
    assert resolved.selected.id == "conversation-v2"
    assert resolved.fallback_reason is None


def test_the_app_reads_the_selection_from_the_environment() -> None:
    """Composition wires SORA_PERSONA_PROFILE through the resolution seam."""

    source = (REPO / "core" / "src" / "sora" / "app.py").read_text(encoding="utf-8")
    assert "SORA_PERSONA_PROFILE" in source, (
        "composition does not read the persona selection"
    )
    assert "persona_registry_from_pack_selection" in source, (
        "composition bypasses the resolution seam"
    )


def test_diag_reports_the_active_persona() -> None:
    """The diagnostic page names the active persona and any fallback."""

    source = (REPO / "core" / "src" / "sora" / "ipc" / "handlers" / "system.py").read_text(
        encoding="utf-8"
    )
    assert "persona" in source.split("def diag_get", 1)[1].split("async def ", 1)[0], (
        "diag.get does not report the active persona"
    )
