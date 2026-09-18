from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class VoiceProfile:
    id: str
    kind: str
    label: str
    requires_key: bool
    notes: str = ""


PROFILES: list[VoiceProfile] = [
    VoiceProfile(
        id="disabled",
        kind="disabled",
        label="关闭语音",
        requires_key=False,
        notes="零 Provider 默认",
    ),
    VoiceProfile(
        id="mimo-tts-template",
        kind="mimo_tts",
        label="MiMo TTS 模板（mimo-v2.5-tts / 冰糖）",
        requires_key=True,
        notes="仅配置模板；无用户 Key 不连接",
    ),
]


def mimo_settings() -> dict[str, str] | None:
    key = os.environ.get("SORA_MIMO_API_KEY") or os.environ.get("MIMO_API_KEY")
    if not key:
        return None
    return {
        "api_key": key,
        "model": os.environ.get("SORA_MIMO_TTS_MODEL", "mimo-v2.5-tts"),
        "voice": os.environ.get("SORA_MIMO_TTS_VOICE", "冰糖"),
    }


class SpeechSynthesizer(Protocol):
    profile_id: str

    async def synthesize(self, *, text: str) -> bytes: ...


class SpeechRecognizer(Protocol):
    profile_id: str

    async def transcribe(self, *, audio: bytes) -> str: ...


class VoiceSession(Protocol):
    profile_id: str

    async def cancel(self) -> None: ...


class DisabledSynthesizer:
    profile_id = "disabled"

    async def synthesize(self, *, text: str) -> bytes:
        raise RuntimeError("tts_disabled: no provider configured")


class DisabledRecognizer:
    profile_id = "disabled"

    async def transcribe(self, *, audio: bytes) -> str:
        raise RuntimeError("asr_disabled: no provider configured")


class MiMoTTSTemplate:
    """Template adapter — does not call network without user key."""

    profile_id = "mimo-tts-template"

    def __init__(self, settings: dict[str, str]) -> None:
        self._settings = settings

    async def synthesize(self, *, text: str) -> bytes:
        # M3 skeleton: real PCM stream requires approved network path + cost notice.
        raise RuntimeError(
            "tts_template_not_connected: configure and complete capability probe first"
        )


def build_synthesizer(profile_id: str = "disabled") -> SpeechSynthesizer:
    if profile_id == "mimo-tts-template":
        settings = mimo_settings()
        if settings is None:
            return DisabledSynthesizer()
        return MiMoTTSTemplate(settings)
    return DisabledSynthesizer()


def list_voice_profiles() -> list[dict[str, Any]]:
    has_mimo_key = mimo_settings() is not None
    out = []
    for p in PROFILES:
        out.append(
            {
                "id": p.id,
                "kind": p.kind,
                "label": p.label,
                "requires_key": p.requires_key,
                "available": (not p.requires_key) or has_mimo_key,
                "notes": p.notes,
            }
        )
    return out


async def speak_or_decline(
    synthesizer: SpeechSynthesizer, *, text: str, utterance_id: str
) -> dict[str, Any]:
    """Never fake playback when provider is disabled."""
    try:
        pcm = await synthesizer.synthesize(text=text)
    except Exception as exc:
        return {
            "utterance_id": utterance_id,
            "ok": False,
            "error": str(exc),
            "profile_id": synthesizer.profile_id,
        }
    return {
        "utterance_id": utterance_id,
        "ok": True,
        "bytes": len(pcm),
        "profile_id": synthesizer.profile_id,
    }
