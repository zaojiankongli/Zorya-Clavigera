from __future__ import annotations

import base64
from pathlib import Path

import pytest_asyncio
from starlette.testclient import TestClient

from sora.ipc import CoreContext, create_ipc_app
from sora.ports.voice import (
    DisabledSynthesizer,
    build_synthesizer,
    list_voice_profiles,
    speak_or_decline,
)
from sora.store import apply_migrations, create_engine, dispose_engine, health_probe


def test_voice_profiles_default_disabled(monkeypatch) -> None:
    monkeypatch.delenv("SORA_MIMO_API_KEY", raising=False)
    monkeypatch.delenv("MIMO_API_KEY", raising=False)
    profiles = list_voice_profiles()
    disabled = next(p for p in profiles if p["id"] == "disabled")
    mimo = next(p for p in profiles if p["id"] == "mimo-tts-template")
    assert disabled["available"] is True
    assert mimo["available"] is False


async def test_speak_disabled_does_not_fake_audio() -> None:
    syn = DisabledSynthesizer()
    res = await speak_or_decline(syn, text="你好", utterance_id="u1")
    assert res["ok"] is False
    assert "disabled" in res["error"] or "tts_disabled" in res["error"]


async def test_speak_success_returns_audio_for_shell_playback() -> None:
    class EchoSynthesizer:
        profile_id = "echo"

        async def synthesize(self, *, text: str) -> bytes:
            return text.encode()

    expected = "早上好".encode()
    res = await speak_or_decline(
        EchoSynthesizer(), text="早上好", utterance_id="u3"
    )
    assert res["ok"] is True
    assert base64.b64decode(res["audio_base64"]) == expected
    assert res["bytes"] == len(expected)
    assert res["encoding"] == "pcm_s16le"
    assert res["sample_rate"] == 24000


def test_build_synthesizer_fallback(monkeypatch) -> None:
    monkeypatch.delenv("SORA_MIMO_API_KEY", raising=False)
    monkeypatch.delenv("MIMO_API_KEY", raising=False)
    assert build_synthesizer("mimo-tts-template").profile_id == "disabled"
    assert build_synthesizer("disabled").profile_id == "disabled"


@pytest_asyncio.fixture
async def ctx(tmp_path: Path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)

    async def health() -> bool:
        return await health_probe(engine)

    yield CoreContext(
        token="v-tok",
        data_dir=str(tmp_path),
        health_fn=health,
        synthesizer=DisabledSynthesizer(),
        voice_profile="disabled",
        voice_profiles=list_voice_profiles(),
    )
    await dispose_engine(engine)


def test_ws_voice_speak_declines(ctx: CoreContext) -> None:
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"v": 1, "revision": 0, "type": "auth", "payload": {"token": "v-tok"}})
        assert ws.receive_json()["type"] == "hello.ack"
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "voice.speak",
                "payload": {"text": "你好", "utterance_id": "u2"},
            }
        )
        st = ws.receive_json()
        assert st["type"] == "voice.state"
        assert st["payload"]["ok"] is False
