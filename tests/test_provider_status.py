from __future__ import annotations

from sora.ports.status import resolve_provider_status


def test_provider_status_is_disabled_without_complete_configuration(monkeypatch) -> None:
    for name in (
        "SORA_MODEL_PROFILE",
        "SORA_OPENAI_API_KEY",
        "OPENAI_API_KEY",
        "SORA_EMBEDDING_API_KEY",
        "SORA_EMBEDDING_BASE_URL",
        "SORA_EMBEDDING_MODEL",
        "SORA_VOICE_PROFILE",
        "SORA_MIMO_API_KEY",
        "MIMO_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)

    assert set(resolve_provider_status().values()) == {"disabled"}


def test_provider_status_matches_configured_profiles_without_connecting(monkeypatch) -> None:
    monkeypatch.setenv("SORA_MODEL_PROFILE", "openai-compatible-default")
    monkeypatch.setenv("SORA_OPENAI_API_KEY", "test-chat-key")
    monkeypatch.setenv("SORA_VOICE_PROFILE", "mimo-tts-template")
    monkeypatch.setenv("SORA_MIMO_API_KEY", "test-tts-key")
    monkeypatch.setenv("SORA_EMBEDDING_API_KEY", "test-embedding-key")
    monkeypatch.setenv("SORA_EMBEDDING_BASE_URL", "https://embedding.invalid/v1")
    monkeypatch.setenv("SORA_EMBEDDING_MODEL", "test-embedding-model")
    # 向量检索总开关（2026-11-17 默认关）：embedding 配置齐全不再等于
    # configured。这条测的是「配置齐 → 报 configured」的映射，所以把总开关
    # 打开；关着时 embedding 报 disabled 由 test_vector_retrieval_switch.py
    # 覆盖。
    monkeypatch.setenv("SORA_VECTOR_RETRIEVAL", "1")

    status = resolve_provider_status()

    assert status == {
        "chat": "configured",
        "asr": "disabled",
        "tts": "configured",
        "embedding": "configured",
        "decision": "disabled",
        "vision": "disabled",
        "omni": "disabled",
    }


def test_provider_status_flags_tts_key_without_voice_profile(monkeypatch) -> None:
    for name in (
        "SORA_MODEL_PROFILE",
        "SORA_OPENAI_API_KEY",
        "OPENAI_API_KEY",
        "SORA_EMBEDDING_API_KEY",
        "SORA_EMBEDDING_BASE_URL",
        "SORA_EMBEDDING_MODEL",
        "SORA_VOICE_PROFILE",
        "MIMO_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SORA_MIMO_API_KEY", "test-tts-key")

    status = resolve_provider_status()

    # Key alone must not count as configured (the synthesizer stays disabled),
    # but the shell needs to distinguish this from "nothing configured at all".
    assert status["tts"] == "needs_profile"
    assert status["chat"] == "disabled"
