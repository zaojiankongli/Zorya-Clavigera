from __future__ import annotations

import base64
import json

import httpx
import pytest

from sora.ports.voice import MiMoTTSTemplate


def _transport_ok() -> httpx.MockTransport:
    audio = base64.b64encode(b"\x01\x00\x02\x00fake").decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["model"] == "mimo-v2.5-tts"
        assert payload["audio"] == {"voice": "冰糖", "format": "pcm"}
        assert payload["messages"][0]["role"] == "assistant"
        assert request.headers["Authorization"].startswith("Bearer ")
        return httpx.Response(200, json={
            "choices": [{"message": {
                "role": "assistant", "content": None,
                "audio": {"id": "a1", "data": audio,
                          "expires_at": None, "transcript": None}}}],
        })

    return httpx.MockTransport(handler)


async def test_mimo_synthesize_returns_pcm() -> None:
    syn = MiMoTTSTemplate(
        {"api_key": "k", "base_url": "https://gw.test/v1",
         "model": "mimo-v2.5-tts", "voice": "冰糖", "format": "pcm"},
        transport=_transport_ok(),
    )
    pcm = await syn.synthesize(text="你好")
    assert pcm[:4] == b"\x01\x00\x02\x00"
    assert syn.profile_id == "mimo-tts-template"


async def test_mimo_gateway_error_is_clear() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "invalid key"}})

    syn = MiMoTTSTemplate(
        {"api_key": "bad", "base_url": "https://gw.test/v1",
         "model": "mimo-v2.5-tts", "voice": "冰糖", "format": "pcm"},
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(RuntimeError, match="tts_gateway_error 401"):
        await syn.synthesize(text="你好")


async def test_mimo_empty_text_rejected() -> None:
    syn = MiMoTTSTemplate(
        {"api_key": "k", "base_url": "https://gw.test/v1",
         "model": "m", "voice": "冰糖", "format": "pcm"},
        transport=_transport_ok(),
    )
    with pytest.raises(ValueError, match="tts_empty_text"):
        await syn.synthesize(text="  ")


async def test_mimo_missing_audio_is_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant"}}]})

    syn = MiMoTTSTemplate(
        {"api_key": "k", "base_url": "https://gw.test/v1",
         "model": "m", "voice": "冰糖", "format": "pcm"},
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(RuntimeError, match="no audio"):
        await syn.synthesize(text="你好")
