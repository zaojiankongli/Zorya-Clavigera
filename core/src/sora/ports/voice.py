from __future__ import annotations

import base64
import os
from dataclasses import dataclass
from typing import Any, Protocol

from sora.config import provider_env_file_settings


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


def voice_profile_from_env() -> str:
    """Active voice profile id (env > provider-env file > disabled).

    The same precedence every adapter resolver uses. Reading os.environ
    alone here meant a directly-launched Core (no shell injection) with
    SORA_VOICE_PROFILE only in the config file connected MiMo for synthesis
    while reporting profile="disabled" -- the routing snapshot and the real
    adapter disagreed about the one switch that gates them.
    """
    return (
        os.environ.get("SORA_VOICE_PROFILE", "")
        or provider_env_file_settings().get("SORA_VOICE_PROFILE", "")
        or "disabled"
    )


def mimo_settings() -> dict[str, str] | None:
    file_settings = provider_env_file_settings()

    def pick(name: str) -> str:
        return os.environ.get(name, "") or file_settings.get(name, "")

    key = (
        os.environ.get("SORA_MIMO_API_KEY")
        or os.environ.get("MIMO_API_KEY")
        or file_settings.get("SORA_MIMO_API_KEY", "")
    )
    if not key:
        return None
    return {
        "api_key": key,
        "base_url": pick("SORA_MIMO_BASE_URL") or "https://api.xiaomimimo.com/v1",
        "model": pick("SORA_MIMO_TTS_MODEL") or "mimo-v2.5-tts",
        "voice": pick("SORA_MIMO_TTS_VOICE") or "冰糖",
        "format": pick("SORA_MIMO_TTS_FORMAT") or "pcm",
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

    # m3-mimo-tts-live: PCM16 mono, 24000 Hz — verified by WAV header probe.
    audio_encoding = "pcm_s16le"
    audio_sample_rate = 24000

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
        return await self._synthesize_payload(text, None)

    async def synthesize_styled(
        self, *, text: str, style_instruction: str
    ) -> bytes:
        """Style rides the spec §4 user-message slot; the text itself is
        never rewritten (optimize_text=False discipline)."""
        return await self._synthesize_payload(text, style_instruction)

    async def _synthesize_payload(self, text: str, style: str | None) -> bytes:
        import httpx

        if not text.strip():
            raise ValueError("tts_empty_text")
        messages: list[dict[str, Any]] = [
            {"role": "assistant", "content": text}
        ]
        if style and style.strip():
            messages.insert(0, {"role": "user", "content": style.strip()})
        payload = {
            "model": self._settings["model"],
            "modalities": ["text", "audio"],
            "audio": {"voice": self._settings["voice"], "format": self._settings["format"]},
            "messages": messages,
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


# --- ASR (11.7): SpeechRecognizer implementations ---


def asr_settings() -> dict[str, str] | None:
    """OpenAI-compatible transcription endpoint settings; None = disabled.

    Same settings sources as the other providers: process env first, then the
    shell-injected provider-env.json. No key, no adapter, no connection.
    """
    file_settings = provider_env_file_settings()

    def pick(name: str) -> str:
        return os.environ.get(name, "") or file_settings.get(name, "")

    key = pick("SORA_ASR_API_KEY")
    base = pick("SORA_ASR_BASE_URL")
    model = pick("SORA_ASR_MODEL")
    if not key or not base or not model:
        return None
    return {
        "api_key": key,
        "base_url": base,
        "model": model,
        "language": pick("SORA_ASR_LANGUAGE") or "zh",
    }


class OpenAICompatibleRecognizer:
    """Whisper-style /audio/transcriptions adapter (multipart upload).

    The user's push-to-talk clip (webm/opus from MediaRecorder) is posted to
    {base_url}/audio/transcriptions; the transcript text comes back as JSON.
    Transport is injectable for offline tests, mirroring the TTS adapter.
    """

    profile_id = "openai-asr-template"

    def __init__(
        self,
        settings: dict[str, str],
        *,
        timeout_s: float = 30.0,
        transport: Any = None,
    ) -> None:
        self._settings = settings
        self._timeout_s = timeout_s
        self._transport = transport

    async def transcribe(self, *, audio: bytes, mime_type: str = "audio/webm") -> str:
        import httpx

        if not audio:
            raise ValueError("asr_empty_audio")
        url = self._settings["base_url"].rstrip("/") + "/audio/transcriptions"
        headers = {"Authorization": f"Bearer {self._settings['api_key']}"}
        files = {"file": ("clip.webm", audio, mime_type)}
        data = {
            "model": self._settings["model"],
            "language": self._settings.get("language", "zh"),
            "response_format": "json",
        }
        client_kwargs: dict[str, Any] = {"timeout": self._timeout_s}
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        try:
            async with httpx.AsyncClient(**client_kwargs) as client:
                resp = await client.post(url, files=files, data=data, headers=headers)
            if resp.status_code >= 400:
                detail = str(resp.text[:200])
                raise RuntimeError(f"asr_gateway_error {resp.status_code}: {detail}")
            obj = resp.json()
            text_value = obj.get("text")
            if not isinstance(text_value, str):
                raise RuntimeError("asr_gateway_error: no transcript in response")
            return text_value.strip()
        except RuntimeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"asr_connect_error: {exc}. 请检查网络与配置。") from exc


def build_recognizer(
    *, transport: Any = None
) -> SpeechRecognizer:
    settings = asr_settings()
    if settings is None:
        return DisabledRecognizer()
    return OpenAICompatibleRecognizer(settings, transport=transport)


async def transcribe_or_decline(
    recognizer: SpeechRecognizer, *, audio: bytes, mime_type: str = "audio/webm"
) -> dict[str, Any]:
    """Never fake a transcript when provider is disabled."""
    try:
        transcript = await recognizer.transcribe(audio=audio, mime_type=mime_type)
    except Exception as exc:
        return {
            "ok": False,
            "error": str(exc),
            "profile_id": recognizer.profile_id,
        }
    return {
        "ok": True,
        "transcript": transcript,
        "profile_id": recognizer.profile_id,
    }


# --- Utterance queue (11.7): sentence-split synthesis for chained voice ---


def split_into_utterances(text_content: str, *, max_len: int = 80) -> list[str]:
    """Split assistant text into synthesizable utterances.

    Chinese/Western terminal punctuation ends an utterance; commas keep the
    clause attached so short sentences merge up to ``max_len`` characters
    (matching the architecture doc's sentence-chunk pipeline stage). Returns
    at least the stripped original when nothing splits.
    """
    import re

    stripped = text_content.strip()
    if not stripped:
        return []
    pieces = [
        p.strip() for p in re.split(r"(?<=[。！？!?；;\n])\s*", stripped) if p.strip()
    ]
    utterances: list[str] = []
    for piece in pieces:
        if utterances and len(utterances[-1]) + len(piece) <= max_len:
            utterances[-1] = utterances[-1] + piece
        else:
            utterances.append(piece)
    return utterances or [stripped]


async def speak_utterance_queue(
    synthesizer: SpeechSynthesizer,
    *,
    text_content: str,
    utterance_id: str,
    style_instruction: str | None = None,
) -> list[dict[str, Any]]:
    """Synthesize each sentence chunk; failures carry per-utterance errors.

    The shell plays the returned segments in order under one ``utterance_id``,
    so barge-in clears a single queue instead of chasing stray audio.
    ``style_instruction`` is the spec §4 voice-style channel (context
    projection "style_line", context-unification §2.3): one compact line of
    how this line should sound, never the text itself (optimize_text=False).
    Adapters that ignore it are unchanged -- it rides only where the family
    declares a style input.
    """
    results: list[dict[str, Any]] = []
    for index, chunk in enumerate(split_into_utterances(text_content)):
        results.append(
            await speak_or_decline(
                synthesizer,
                text=chunk,
                utterance_id=f"{utterance_id}-{index}",
                style_instruction=style_instruction,
            )
        )
    return results


async def synynthesize_styled_guard(synthesize, text: str, style: str) -> bytes:
    """Call the optional styled-synthesis hook; fall back to plain on error."""
    try:
        return await synthesize(text=text, style_instruction=style)
    except TypeError:
        # Adapter signature predates the style channel: plain synthesis.
        return await synthesize(text=text)  # pragma: no cover - defensive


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
    synthesizer: SpeechSynthesizer,
    *,
    text: str,
    utterance_id: str,
    style_instruction: str | None = None,
) -> dict[str, Any]:
    """Never fake playback when provider is disabled."""
    try:
        style = style_instruction if style_instruction and style_instruction.strip() else None
        synthesize = getattr(synthesizer, "synthesize_styled", None)
        if style is not None and callable(synthesize):
            pcm = await synynthesize_styled_guard(synthesize, text, style)
        else:
            pcm = await synthesizer.synthesize(text=text)
    except Exception as exc:
        return {
            "utterance_id": utterance_id,
            "ok": False,
            "error": str(exc),
            "profile_id": synthesizer.profile_id,
        }
    # The shell needs the audio itself to play it; byte count alone made the
    # synthesis result unverifiable from the client side.
    audio = base64.b64encode(pcm).decode("ascii")
    return {
        "utterance_id": utterance_id,
        "ok": True,
        "bytes": len(pcm),
        "audio_base64": audio,
        "encoding": getattr(synthesizer, "audio_encoding", "pcm_s16le"),
        "sample_rate": getattr(synthesizer, "audio_sample_rate", 24000),
        "profile_id": synthesizer.profile_id,
    }
