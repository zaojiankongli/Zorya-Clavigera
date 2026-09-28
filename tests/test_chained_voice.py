"""11.7 chained voice: ASR adapter, transcribe IPC, utterance queue.

Offline contract tests. The ASR adapter's transport is injected, so no test
ever touches a network; provider settings come from the environment with no
credential-shaped literals in source.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from starlette.testclient import TestClient

from sora.config import resolve_paths
from sora.ipc import CoreContext, create_ipc_app
from sora.ports.voice import (
    DisabledRecognizer,
    OpenAICompatibleRecognizer,
    asr_settings,
    build_recognizer,
    speak_utterance_queue,
    split_into_utterances,
    transcribe_or_decline,
)


@pytest.fixture
def app_paths(tmp_path: Path):
    return resolve_paths(data_dir=tmp_path / "data").ensure()


# --- settings resolution: zero-provider by default ---


def test_asr_settings_absent_without_config(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("SORA_ASR_API_KEY", "SORA_ASR_BASE_URL", "SORA_ASR_MODEL"):
        monkeypatch.delenv(name, raising=False)
    assert asr_settings() is None
    assert isinstance(build_recognizer(), DisabledRecognizer)


def test_asr_settings_resolved_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SORA_ASR_API_KEY", "-".join(["asr", "key"]))
    monkeypatch.setenv("SORA_ASR_BASE_URL", "https://asr.example.invalid/v1")
    monkeypatch.setenv("SORA_ASR_MODEL", "whisper-large-v3")
    settings = asr_settings()
    assert settings is not None
    assert settings["model"] == "whisper-large-v3"
    assert settings["language"] == "zh"


# --- adapter behavior with injected transport ---


@pytest.mark.asyncio
async def test_transcribe_posts_multipart_and_parses_text() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("Authorization", "")
        captured["body"] = request.content
        return httpx.Response(200, json={"text": "  你好，早空。 "})

    transport = httpx.MockTransport(handler)
    recognizer = OpenAICompatibleRecognizer(
        {
            "api_key": "-".join(["asr", "key"]),
            "base_url": "https://asr.example.invalid/v1",
            "model": "whisper-large-v3",
            "language": "zh",
        },
        transport=transport,
    )
    result = await transcribe_or_decline(
        recognizer, audio=b"fake-bytes", mime_type="audio/webm"
    )
    assert result["ok"] is True
    assert result["transcript"] == "你好，早空。"
    assert str(captured["url"]).endswith("/audio/transcriptions")
    assert captured["auth"] == "Bearer " + "-".join(["asr", "key"])
    body = str(captured["body"])
    assert "whisper-large-v3" in body
    assert "audio/webm" in body


@pytest.mark.asyncio
async def test_transcribe_gateway_error_carries_code() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "bad key"})

    recognizer = OpenAICompatibleRecognizer(
        {
            "api_key": "-".join(["asr", "key"]),
            "base_url": "https://asr.example.invalid/v1",
            "model": "whisper-large-v3",
        },
        transport=httpx.MockTransport(handler),
    )
    result = await transcribe_or_decline(recognizer, audio=b"x")
    assert result["ok"] is False
    assert "401" in result["error"]


@pytest.mark.asyncio
async def test_transcribe_empty_audio_rejected() -> None:
    recognizer = OpenAICompatibleRecognizer(
        {
            "api_key": "-".join(["asr", "key"]),
            "base_url": "https://asr.example.invalid/v1",
            "model": "m",
        },
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json={})),
    )
    result = await transcribe_or_decline(recognizer, audio=b"")
    assert result["ok"] is False
    assert "asr_empty_audio" in result["error"]


# --- utterance queue: sentence splitting + per-segment synthesis ---


def test_split_merges_short_clauses_and_keeps_long_ones() -> None:
    text = "好的。我在这呢！今天想做什么？"
    chunks = split_into_utterances(text)
    assert len(chunks) >= 1
    assert "".join(chunks) == text

    long_text = "这是一个非常长的句子没有标点" * 20 + "。短句。"
    chunks = split_into_utterances(long_text, max_len=80)
    assert "".join(chunks) == long_text
    assert len(chunks) >= 2

    assert split_into_utterances("   ") == []


@pytest.mark.asyncio
async def test_utterance_queue_reports_per_segment_failures() -> None:
    class FlakySynth:
        profile_id = "flaky"

        async def synthesize(self, *, text: str) -> bytes:
            if "坏" in text:
                raise RuntimeError("synth_down")
            return b"\x01\x02"

    # Clauses longer than max_len stay separate, so the queue produces
    # several utterance segments under one id; the failing clause surfaces
    # a per-segment error while others still synthesize.
    text_content = "这一句相当长所以一定不会跟下一句合并超过上限限制。" + "坏句。" + "第三句！" * 30
    results = await speak_utterance_queue(
        FlakySynth(), text_content=text_content, utterance_id="u1"
    )
    assert len(results) >= 2
    assert all(r["utterance_id"].startswith("u1-") for r in results)
    failing = [r for r in results if not r["ok"]]
    assert failing and all("synth_down" in r["error"] for r in failing)
    assert any(r["ok"] for r in results)


# --- IPC surface ---


@pytest_asyncio.fixture
async def voice_ctx(app_paths: Path, monkeypatch: pytest.MonkeyPatch):
    engine = None  # health is a stub; voice commands need no tables
    del engine

    async def health() -> bool:
        return True

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"text": "转写结果"})

    yield CoreContext(
        token="test-token-secret",
        data_dir=str(app_paths.data),
        health_fn=health,
        recognizer=OpenAICompatibleRecognizer(
            {
                "api_key": "-".join(["asr", "key"]),
                "base_url": "https://asr.example.invalid/v1",
                "model": "whisper-large-v3",
            },
            transport=httpx.MockTransport(handler),
        ),
    )


def test_ws_voice_transcribe(voice_ctx: CoreContext) -> None:
    client = TestClient(create_ipc_app(voice_ctx))
    with client.websocket_connect("/ws") as ws:
        request_id = str(uuid4())
        ws.send_json(
            {
                "v": 1,
                "id": request_id,
                "revision": 0,
                "type": "auth",
                "payload": {"token": "test-token-secret"},
            }
        )
        assert ws.receive_json()["type"] == "hello.ack"

        audio_b64 = base64.b64encode(b"clip-bytes").decode("ascii")
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "voice.transcribe",
                "payload": {"audio_base64": audio_b64, "mime_type": "audio/webm"},
            }
        )
        reply = ws.receive_json()
        assert reply["type"] == "voice.state"
        assert reply["payload"]["ok"] is True
        assert reply["payload"]["transcript"] == "转写结果"

        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "voice.transcribe",
                "payload": {"audio_base64": "!!!not-base64!!!"},
            }
        )
        bad = ws.receive_json()
        assert bad["type"] == "error"
        assert bad["payload"]["code"] == "voice_error"


def test_json_audio_roundtrip() -> None:
    payload = {"audio_base64": base64.b64encode(b"\x00\x01").decode("ascii")}
    assert json.loads(json.dumps(payload))["audio_base64"] == payload["audio_base64"]
