"""Resolve provider visibility from the same settings used by runtime adapters."""

from __future__ import annotations

from sora.config import PROVIDER_STATUS, vector_retrieval_enabled
from sora.ports.decision import decision_settings_from_env
from sora.ports.embedding import embedding_settings_from_env
from sora.ports.model_profiles import active_profile_id, openai_settings
from sora.ports.vision import vision_profile_from_env, vision_settings
from sora.ports.voice import asr_settings, mimo_settings, voice_profile_from_env
from sora.provider_env import VISION_PROFILE_ENABLED


def resolve_provider_status() -> dict[str, str]:
    """Return configured/disabled states without connecting to any provider."""
    status = dict(PROVIDER_STATUS)
    if active_profile_id() == "openai-compatible-default" and openai_settings() is not None:
        status["chat"] = "configured"
    voice_profile = voice_profile_from_env()
    if voice_profile == "mimo-tts-template" and mimo_settings() is not None:
        status["tts"] = "configured"
    elif mimo_settings() is not None:
        # Key present but the voice profile switch is off: surface the exact
        # missing step so the shell can tell the user what to set.
        status["tts"] = "needs_profile"
    if asr_settings() is not None:
        status["asr"] = "configured"
    if embedding_settings_from_env() is not None and vector_retrieval_enabled():
        status["embedding"] = "configured"
    # 视觉与朗读同构：档位指向它且密钥齐全才算 configured；只有密钥而档位
    # 不到位时给出准确的下一步（needs_profile），而不是含糊的 disabled。
    # 档位判定用 provider_env 的闭词汇，与 build_vision 同一真值来源。
    if vision_profile_from_env() in VISION_PROFILE_ENABLED and vision_settings() is not None:
        status["vision"] = "configured"
    elif vision_settings() is not None:
        status["vision"] = "needs_profile"
    if decision_settings_from_env() is not None:
        status["decision"] = "configured"
    from sora.ports.omni import omni_settings_from_env

    if omni_settings_from_env() is not None:
        status["omni"] = "configured"
    return status
