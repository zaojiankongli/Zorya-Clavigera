# G2：语音适配器的连接池复用与释放。
#
# 审查记录在案的第六项：合成与识别每句一次新建 httpx 客户端，连接池与 TLS 会话
# 无法复用，流式路径下每句一次握手。这一组钉住三件事：同一适配器复用同一个客户端、
# 关闭之后不再借用、关闭是幂等的。

from __future__ import annotations

import base64

import httpx
import pytest

from sora.ports.voice import (
    MiMoTTSTemplate,
    OpenAICompatibleRecognizer,
    close_voice_adapters,
)


def _tts_settings() -> dict[str, str]:
    return {
        "api_key": "-".join(["tts", "key"]),
        "base_url": "https://tts.example.invalid/v1",
        "model": "mimo-v2.5-tts",
        "voice": "bingtang",
        "format": "pcm16",
    }


def _asr_settings() -> dict[str, str]:
    return {
        "api_key": "-".join(["asr", "key"]),
        "base_url": "https://asr.example.invalid/v1",
        "model": "whisper-large-v3",
        "language": "zh",
    }


def _tts_handler(calls: list[int]):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        payload = base64.b64encode(b"pcm-bytes").decode("ascii")
        return httpx.Response(
            200,
            json={"choices": [{"message": {"audio": {"data": payload}}}]},
        )

    return handler


async def test_the_tts_adapter_reuses_one_client() -> None:
    calls: list[int] = []
    synth = MiMoTTSTemplate(
        _tts_settings(), transport=httpx.MockTransport(_tts_handler(calls))
    )
    await synth.synthesize(text="第一句")
    first = synth._client
    await synth.synthesize(text="第二句")
    assert synth._client is first, "每一句都新建客户端时连接池完全用不上"
    assert len(calls) == 2
    await synth.aclose()


async def test_the_asr_adapter_reuses_one_client() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"text": "你好"})

    recognizer = OpenAICompatibleRecognizer(
        _asr_settings(), transport=httpx.MockTransport(handler)
    )
    await recognizer.transcribe(audio=b"one")
    first = recognizer._client
    await recognizer.transcribe(audio=b"two")
    assert recognizer._client is first
    await recognizer.aclose()


async def test_a_closed_tts_adapter_refuses_to_reopen() -> None:
    calls: list[int] = []
    synth = MiMoTTSTemplate(
        _tts_settings(), transport=httpx.MockTransport(_tts_handler(calls))
    )
    await synth.synthesize(text="在关之前")
    await synth.aclose()
    with pytest.raises(RuntimeError, match="tts_client_closed"):
        await synth.synthesize(text="关之后")


async def test_closing_twice_is_safe() -> None:
    calls: list[int] = []
    synth = MiMoTTSTemplate(
        _tts_settings(), transport=httpx.MockTransport(_tts_handler(calls))
    )
    await synth.synthesize(text="一句")
    await synth.aclose()
    await synth.aclose()


async def test_close_voice_adapters_skips_what_cannot_close() -> None:
    calls: list[int] = []
    synth = MiMoTTSTemplate(
        _tts_settings(), transport=httpx.MockTransport(_tts_handler(calls))
    )
    await synth.synthesize(text="一句")

    class Bare:
        pass

    await close_voice_adapters(None, Bare(), synth)
    assert synth._client is None
