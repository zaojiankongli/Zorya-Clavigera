from __future__ import annotations

import asyncio
import base64
import inspect
import os
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Protocol

from sora.config import provider_env_file_settings

#: 合成与识别共用的连接池形状。每句一次新建客户端时，连接池与 TLS 会话无法
#: 复用，流式路径下每句都要一次握手。释放的责任在装配层：Core 关机时调
#: close_voice_adapters，与 embedding 同一条纪律（谁建谁关）。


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

    async def transcribe(self, *, audio: bytes, mime_type: str = "audio/webm") -> str: ...


class VoiceSession(Protocol):
    profile_id: str

    async def cancel(self) -> None: ...


class DisabledSynthesizer:
    profile_id = "disabled"

    async def synthesize(self, *, text: str) -> bytes:
        raise RuntimeError("tts_disabled: no provider configured")


class DisabledRecognizer:
    profile_id = "disabled"

    async def transcribe(self, *, audio: bytes, mime_type: str = "audio/webm") -> str:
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
        # 连接池：每句一次新建客户端时，一次握手都省不下来。
        self._client: Any | None = None
        self._client_lock = asyncio.Lock()
        self._closed = False

    async def _get_client(self) -> Any:
        import httpx

        async with self._client_lock:
            if self._closed:
                raise RuntimeError("tts_client_closed")
            if self._client is None:
                # trust_env=False：与 recognizer 同一纪律（P-388 先例）。
                client_kwargs: dict[str, Any] = {
                    "timeout": self._timeout_s,
                    "trust_env": False,
                }
                if self._transport is not None:
                    client_kwargs["transport"] = self._transport
                self._client = httpx.AsyncClient(**client_kwargs)
            return self._client

    async def aclose(self) -> None:
        """关闭连接池；重复调用是安全的。"""

        async with self._client_lock:
            self._closed = True
            client, self._client = self._client, None
        if client is not None:
            await client.aclose()

    async def synthesize(self, *, text: str) -> bytes:
        return await self._synthesize_payload(text, None)

    async def synthesize_styled(
        self, *, text: str, style_instruction: str
    ) -> bytes:
        """Style rides the spec §4 user-message slot; the text itself is
        never rewritten (optimize_text=False discipline)."""
        return await self._synthesize_payload(text, style_instruction)

    async def _synthesize_payload(self, text: str, style: str | None) -> bytes:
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
        try:
            client = await self._get_client()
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
        self._client: Any | None = None
        self._client_lock = asyncio.Lock()
        self._closed = False

    async def _get_client(self) -> Any:
        import httpx

        async with self._client_lock:
            if self._closed:
                raise RuntimeError("asr_client_closed")
            if self._client is None:
                # trust_env=False：网关地址由用户显式配置，环境代理不该截走
                # 它（P-388 在 media_fetch 建立的同一纪律；本机假服务的测试
                # 请求被系统代理 502 是这条纪律缺失的实证）。
                client_kwargs: dict[str, Any] = {
                    "timeout": self._timeout_s,
                    "trust_env": False,
                }
                if self._transport is not None:
                    client_kwargs["transport"] = self._transport
                self._client = httpx.AsyncClient(**client_kwargs)
            return self._client

    async def aclose(self) -> None:
        """关闭连接池；重复调用是安全的。"""

        async with self._client_lock:
            self._closed = True
            client, self._client = self._client, None
        if client is not None:
            await client.aclose()

    async def transcribe(self, *, audio: bytes, mime_type: str = "audio/webm") -> str:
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
        try:
            client = await self._get_client()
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


async def close_voice_adapters(*adapters: Any) -> None:
    """关闭语音适配器持有的连接池。None 与不带 aclose 的适配器都跳过。"""

    for adapter in adapters:
        close = getattr(adapter, "aclose", None)
        if close is None:
            continue
        await close()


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

#: 一个句子结束的标点。流式切句与批量切句共用这一份，两个地方各写一遍就会漂。
_UTTERANCE_TERMINALS = "。！？!?；;\n"


@dataclass(frozen=True, slots=True)
class AudioFrame:
    """One ordered piece of synthesized audio (voice-architecture §3.1)."""

    utterance_id: str
    sequence: int
    pcm: bytes
    sample_rate: int
    sample_format: str
    is_final: bool


class StreamingSentenceSplitter:
    """把不断长大的文本流切成可以送去合成的句子。

    批量路径（``min_len=0``）沿用语句队列一直用的规则：短句往后并，直到
    ``max_len`` 或文本结束。流式路径传一个正数 ``min_len``，于是**第一个
    够长的完整句子立刻放出去**，不必等整段回复到齐——这一条正是流式合成的
    全部意义：首句可以先说，后面的句子边说边到。
    """

    def __init__(self, *, max_len: int = 80, min_len: int = 0) -> None:
        if max_len <= 0:
            raise ValueError("max_len must be positive")
        if min_len < 0:
            raise ValueError("min_len must not be negative")
        if min_len > max_len:
            raise ValueError("min_len must not exceed max_len")
        self._max_len = max_len
        self._min_len = min_len
        self._pending = ""

    def feed(self, text: str) -> list[str]:
        """Return the utterances completed by this delta (possibly none)."""

        self._pending += text
        released: list[str] = []
        while True:
            cut = self._next_cut()
            if cut is None:
                return released
            piece = self._pending[:cut].strip()
            self._pending = self._pending[cut:]
            if piece:
                released.append(piece)

    def flush(self) -> list[str]:
        """Release whatever is left at the end of the stream."""

        rest = self._pending.strip()
        self._pending = ""
        return [rest] if rest else []

    def _next_cut(self) -> int | None:
        for index, char in enumerate(self._pending):
            if char not in _UTTERANCE_TERMINALS:
                continue
            if self._min_len and len(self._pending[: index + 1].strip()) < self._min_len:
                continue
            return index + 1
        if len(self._pending) >= self._max_len:
            return self._max_len
        return None


def split_into_utterances(text_content: str, *, max_len: int = 80) -> list[str]:
    """Split finished assistant text into synthesizable utterances.

    The BATCH rule merges adjacent sentences up to ``max_len`` characters: a
    person who pressed play is not waiting on the first syllable, so fewer and
    longer requests cost less. The STREAMING rule (StreamingSentenceSplitter)
    does the opposite on purpose -- it releases the first complete sentence as
    early as possible. Both read the same ``_UTTERANCE_TERMINALS`` table; the
    only difference is whether merging is worth more than latency.
    """

    stripped = text_content.strip()
    if not stripped:
        return []
    pieces: list[str] = []
    for part in re.split(r"(?<=[。！？!?；;\n])\s*", stripped):
        body = part.strip()
        if not body:
            continue
        # 超长且没有终止标点的片段先按 max_len 硬切：流式分句器在同样情况下也是
        # 这么切的，批量路径不能把一条远超网关上限的文本整段送出去。
        pieces.extend(body[at : at + max_len] for at in range(0, len(body), max_len))
    utterances: list[str] = []
    for piece in pieces:
        if utterances and len(utterances[-1]) + len(piece) <= max_len:
            utterances[-1] = utterances[-1] + piece
        else:
            utterances.append(piece)
    return utterances or [stripped]


async def stream_synthesis(
    synthesizer: SpeechSynthesizer,
    *,
    text: str,
    utterance_id: str,
    style_instruction: str | None = None,
) -> AsyncIterator[AudioFrame]:
    """Yield ordered frames for one utterance, provider capability or not.

    An adapter exposing ``synthesize_stream`` yields PCM chunks and may
    deliver audio before the sentence it is reading has finished playing; the
    MiMo adapter has no such interface (the gateway returns one blob), so a
    whole-utterance call surfaces as ONE final frame. Callers never branch on
    provider capability -- they consume frames.
    """

    sample_rate = int(getattr(synthesizer, "audio_sample_rate", 24000))
    sample_format = str(getattr(synthesizer, "audio_encoding", "pcm_s16le"))
    stream = getattr(synthesizer, "synthesize_stream", None)
    if callable(stream):
        sequence = 0
        previous: bytes | None = None
        async for chunk in stream(text=text, utterance_id=utterance_id):
            if previous is not None:
                yield AudioFrame(
                    utterance_id=utterance_id,
                    sequence=sequence,
                    pcm=previous,
                    sample_rate=sample_rate,
                    sample_format=sample_format,
                    is_final=False,
                )
                sequence += 1
            previous = chunk
        if previous is not None:
            yield AudioFrame(
                utterance_id=utterance_id,
                sequence=sequence,
                pcm=previous,
                sample_rate=sample_rate,
                sample_format=sample_format,
                is_final=True,
            )
            return
    pcm = await _synthesize_once(
        synthesizer, text=text, style_instruction=style_instruction
    )
    yield AudioFrame(
        utterance_id=utterance_id,
        sequence=0,
        pcm=pcm,
        sample_rate=sample_rate,
        sample_format=sample_format,
        is_final=True,
    )


async def _synthesize_once(
    synthesizer: SpeechSynthesizer,
    *,
    text: str,
    style_instruction: str | None,
) -> bytes:
    style = style_instruction if style_instruction and style_instruction.strip() else None
    if style is not None:
        styled = getattr(synthesizer, "synthesize_styled", None)
        if callable(styled):
            return await synthesize_styled_guard(styled, text, style)
    return await synthesizer.synthesize(text=text)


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


def _accepts_style(synthesize) -> bool:
    """这个钩子接受 style_instruction 吗（按签名判断，不靠抛错探测）。"""

    try:
        return "style_instruction" in inspect.signature(synthesize).parameters
    except (TypeError, ValueError):
        return False


async def synthesize_styled_guard(synthesize, text: str, style: str) -> bytes:
    """调用可选的带风格合成钩子；没有风格入参就退回普通合成。

    用签名判断而不是 ``except TypeError``：后者会把适配器内部真实的 TypeError
    （网络层、解码）也当成「旧签名」，再发一次带副作用的合成请求。
    """

    if not _accepts_style(synthesize):
        return await synthesize(text=text)
    return await synthesize(text=text, style_instruction=style)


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
            pcm = await synthesize_styled_guard(synthesize, text, style)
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
