"""Omni voice model port: speech-capable chat completions (stage 1).

Design: docs/compose/spec/omni-voice-plan-20261011.md. Stage 1 rides the
existing turn pipeline: the omni model is a ConversationModel whose terminal
chunk carries the utterance audio alongside the transcript, so transcripts
persist and memory extraction runs through the exact same path as text
models -- "Omni never writes the store directly" (voice-architecture §2.2)
holds structurally.

Wire shape is the OpenAI/DashScope common denominator (survey §0):
``input`` messages + ``modalities:["text","audio"]`` + ``audio:{voice,format}``,
SSE response with ``delta.audio.data`` (base64 chunks) and
``delta.audio.transcript``. DashScope hard-requires streaming; OpenAI supports
it -- one adapter, both endpoints, switched purely by configuration.

Zero-provider discipline: no settings, no adapter, no connection. Errors are
sanitized ModelProviderError -- response bodies, URLs and credentials never
cross the boundary.
"""

from __future__ import annotations

import base64
import json
import logging
import os
from collections.abc import AsyncIterator
from typing import Any

import httpx

from sora.config import provider_env_file_settings
from sora.ports.model import (
    ModelChunk,
    ModelProviderError,
)

logger = logging.getLogger(__name__)


def omni_settings_from_env() -> dict[str, str] | None:
    """Omni chat-audio settings; None leaves the profile unavailable."""
    file_settings = provider_env_file_settings()

    def pick(name: str) -> str:
        return os.environ.get(name, "") or file_settings.get(name, "")

    key = pick("SORA_OMNI_API_KEY")
    base = pick("SORA_OMNI_BASE_URL")
    model = pick("SORA_OMNI_MODEL")
    if not key or not base or not model:
        return None
    return {
        "api_key": key,
        "base_url": base,
        "model": model,
        "voice": pick("SORA_OMNI_VOICE") or "alloy",
        "format": pick("SORA_OMNI_FORMAT") or "wav",
    }


class OmniChatModel:
    """Speech-to-speech chat completions (OpenAI/DashScope common shape).

    Text in (the turn pipeline already holds the ASR transcript), audio +
    transcript out. Tools are not offered in stage 1 -- ``supports_tools``
    is False so the runtime never sends a schema the endpoint may half-honor.
    """

    profile_id = "omni-compatible"
    supports_tools = False
    # wav out per the common shape; DashScope documents 24kHz mono 16-bit and
    # OpenAI realtime-era audio is the same rate family. The shell wraps PCM
    # in a WAV header itself, so the declared pair drives playback only.
    audio_encoding = "wav"
    audio_sample_rate = 24000

    def __init__(
        self,
        settings: dict[str, str],
        *,
        timeout_s: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._timeout_s = timeout_s
        self._transport = transport

    def _build_messages(
        self, *, system: str, history: list[dict[str, Any]], user_text: str
    ) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
        for item in history:
            role = item.get("role")
            if role not in ("user", "assistant"):
                continue
            content = item.get("content")
            if isinstance(content, str) and content.strip():
                messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": user_text})
        return messages

    async def stream(
        self,
        *,
        system: str,
        history: list[dict[str, Any]],
        user_text: str,
        tools: list[dict[str, Any]] | None = None,
        limits: Any = None,
    ) -> AsyncIterator[ModelChunk]:
        del tools, limits  # stage 1: no tools, no request limits declared
        payload = {
            "model": self._settings["model"],
            "modalities": ["text", "audio"],
            "audio": {
                "voice": self._settings["voice"],
                "format": self._settings["format"],
            },
            "stream": True,
            "messages": self._build_messages(
                system=system, history=history, user_text=user_text
            ),
        }
        headers = {
            "Authorization": f"Bearer {self._settings['api_key']}",
            "Content-Type": "application/json",
        }
        url = self._settings["base_url"].rstrip("/") + "/chat/completions"
        client_kwargs: dict[str, Any] = {"timeout": self._timeout_s}
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        audio_parts: list[str] = []
        transcript_parts: list[str] = []
        try:
            async with httpx.AsyncClient(**client_kwargs) as client:
                async with client.stream(
                    "POST", url, headers=headers, json=payload
                ) as response:
                    if response.status_code >= 400:
                        await response.aread()
                        raise ModelProviderError(
                            "http_error", status_code=response.status_code
                        )
                    async for line in response.aiter_lines():
                        chunk = self._parse_sse_line(line)
                        if chunk is None:
                            continue
                        audio, transcript = chunk
                        if audio:
                            audio_parts.append(audio)
                        if transcript:
                            transcript_parts.append(transcript)
        except ModelProviderError:
            raise
        except TimeoutError:
            raise ModelProviderError("timeout") from None
        except Exception as exc:  # noqa: BLE001 - sanitize at the boundary
            logger.warning("omni stream failed: %s", type(exc).__name__)
            raise ModelProviderError("transport_error") from exc
        audio_b64 = "".join(audio_parts)
        if not audio_b64 and not transcript_parts:
            # Nothing arrived at all: protocol-shaped failure, never silence.
            raise ModelProviderError("protocol_error")
        yield ModelChunk(text="".join(transcript_parts), done=False)
        yield ModelChunk(
            text="".join(transcript_parts),
            done=True,
            audio_base64=audio_b64 or None,
        )

    @staticmethod
    def _parse_sse_line(line: str) -> tuple[str, str] | None:
        """One SSE line -> (audio_base64_fragment, transcript_fragment)."""
        stripped = line.strip()
        if not stripped.startswith("data:"):
            return None
        data = stripped[5:].strip()
        if not data or data == "[DONE]":
            return None
        try:
            obj = json.loads(data)
        except ValueError:
            return None
        if not isinstance(obj, dict):
            return None
        choices = obj.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            return None
        delta = choices[0].get("delta")
        if not isinstance(delta, dict):
            return None
        audio = delta.get("audio")
        audio_fragment = ""
        transcript_fragment = ""
        if isinstance(audio, dict):
            data_value = audio.get("data")
            if isinstance(data_value, str):
                audio_fragment = data_value
            transcript_value = audio.get("transcript")
            if isinstance(transcript_value, str):
                transcript_fragment = transcript_value
        # Some endpoints stream the transcript as plain text delta alongside
        # audio chunks; honor both shapes.
        if not transcript_fragment:
            content = delta.get("content")
            if isinstance(content, str):
                transcript_fragment = content
        return audio_fragment, transcript_fragment


def decode_audio(audio_b64: str) -> bytes:
    return base64.b64decode(audio_b64)
