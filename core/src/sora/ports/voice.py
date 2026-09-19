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
        label="MiMo TTS（mimo-v2.5-tts / 冰糖 / PCM）",
        requires_key=True,
        notes="非流式：整段返回，分句流式由语句队列层处理",
    ),
]


def mimo_settings() -> dict[str, str] | None:
    key = os.environ.get("SORA_MIMO_API_KEY") or os.environ.get("MIMO_API_KEY")
    if not key:
        return None
    return {
        "api_key": key,
        "base_url": os.environ.get("SORA_MIMO_BASE_URL", "https://api.xiaomimimo.com/v1"),
        "model": os.environ.get("SORA_MIMO_TTS_MODEL", "mimo-v2.5-tts"),
        "voice": os.environ.get("SORA_MIMO_TTS_VOICE", "冰糖"),
        "format": os.environ.get("SORA_MIMO_TTS_FORMAT", "pcm"),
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
    """Real MiMo TTS adapter (M3): OpenAI-compatible chat/completions audio output.

    MiMo exposes TTS at {base_url}/chat/completions with an assistant-role
    message carrying the text to speak; audio returns base64 in
    choices[0].message.audio.data. The gateway has NO streaming interface —
    one call returns the whole utterance (sentence-level streaming would be
    multiple calls, handled at the utterance-queue layer later).
    """

    profile_id = "mimo-tts-template"

    def __init__(
        self,
        settings: dict[str, str],
        *,
        timeout_s: float = 30.0,
        transport: Any = None,  # optional httpx.AsyncBaseTransport, for tests
    ) -> None:
        self._settings = settings
        self._timeout_s = timeout_s
        self._transport = transport

    async def synthesize(self, *, text: str) -> bytes:
        import base64

        import httpx

        if not text.strip():
            raise ValueError("tts_empty_text")
        payload = {
            "model": self._settings["model"],
            "modalities": ["text", "audio"],
            "audio": {"voice": self._settings["voice"], "format": self._settings["format"]},
            "messages": [{"role": "assistant", "content": text}],
        }
        headers = {
            "Authorization": f"Bearer {self._settings['api_key']}",
            "Content-Type": "application/json",
        }
        url = self._settings["base_url"].rstrip("/") + "/chat/completions"
        client_kwargs: dict[str, Any] = {"timeout": self._timeout_s}
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        try:
            async with httpx.AsyncClient(**client_kwargs) as client:
                resp = await client.post(url, json=payload, headers=headers)
            if resp.status_code >= 400:
                detail = str(resp.text[:200])
                raise RuntimeError(f"tts_gateway_error {resp.status_code}: {detail}")
            obj = resp.json()
            audio = (obj.get("choices") or [{}])[0].get("message", {}).get("audio") or {}
            data = audio.get("data")
            if not data:
                raise RuntimeError("tts_gateway_error: no audio in response")
            return base64.b64decode(data)
        except RuntimeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"tts_connect_error: {exc}. 请检查网络与配置。") from exc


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
