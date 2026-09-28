"""Persona content assembly (static registry + runtime slots)."""

from sora.persona.assembly import PersonaSlots, build_persona, persona_summary
from sora.persona.registry import (
    DEFAULT_PERSONA_PROFILE_REGISTRY,
    PersonaBlockSpec,
    PersonaProfile,
    PersonaProfileRegistry,
)

__all__ = [
    "DEFAULT_PERSONA_PROFILE_REGISTRY",
    "PersonaBlockSpec",
    "PersonaProfile",
    "PersonaProfileRegistry",
    "PersonaSlots",
    "build_persona",
    "persona_summary",
]
