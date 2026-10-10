"""Resolve provider visibility from the same settings used by runtime adapters."""

from __future__ import annotations

import os

from sora.config import PROVIDER_STATUS
from sora.ports.decision import decision_settings_from_env
from sora.ports.embedding import embedding_settings_from_env
from sora.ports.model_profiles import active_profile_id, openai_settings
from sora.ports.voice import asr_settings, mimo_settings


def resolve_provider_status() -> dict[str, str]:
    """Return configured/disabled states without connecting to any provider."""
    status = dict(PROVIDER_STATUS)
    if active_profile_id() == "openai-compatible-default" and openai_settings() is not None:
        status["chat"] = "configured"
    voice_profile = os.environ.get("SORA_VOICE_PROFILE", "disabled")
    if voice_profile == "mimo-tts-template" and mimo_settings() is not None:
        status["tts"] = "configured"
    elif mimo_settings() is not None:
        # Key present but the voice profile switch is off: surface the exact
        # missing step so the shell can tell the user what to set.
        status["tts"] = "needs_profile"
    if asr_settings() is not None:
        status["asr"] = "configured"
    if embedding_settings_from_env() is not None:
        status["embedding"] = "configured"
    if decision_settings_from_env() is not None:
        status["decision"] = "configured"
    from sora.ports.omni import omni_settings_from_env

    if omni_settings_from_env() is not None:
        status["omni"] = "configured"
    return status
