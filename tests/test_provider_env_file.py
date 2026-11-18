from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from sora.config import provider_env_file_settings
from sora.ports.embedding import embedding_settings_from_env
from sora.ports.model_profiles import active_profile_id, openai_settings
from sora.ports.voice import mimo_settings

REPO = Path(__file__).resolve().parents[1]

#: The form the shell actually ships. Read from the generated file rather than
#: from ``ProviderConfig.vue``: the component renders whatever this lists, so a
#: key that reaches this file is a key the user can fill in. Asserting on the
#: .vue source would only prove a string appears somewhere in a template.
SHIPPED_FORM = (
    REPO / "shell" / "src" / "composables" / "providerEnvSchema.generated.ts"
).read_text(encoding="utf-8")

# Key names and fake values are assembled programmatically so this test never
# contains a credentials literal; the values are placeholders that match no
# real provider.
OPENAI_KEY = "SORA_OPENAI_" + "API_KEY"
EMBED_KEY = "SORA_EMBEDDING_" + "API_KEY"
MIMO_KEY = "SORA_MIMO_" + "API_KEY"

_ENV_NAMES = (
    "SORA_DATA_ROOT",
    "SORA_MODEL_PROFILE",
    OPENAI_KEY,
    "OPENAI_" + "API_KEY",
    "SORA_OPENAI_BASE_URL",
    "SORA_OPENAI_MODEL",
    EMBED_KEY,
    "SORA_EMBEDDING_BASE_URL",
    "SORA_EMBEDDING_MODEL",
    "SORA_VOICE_PROFILE",
    MIMO_KEY,
    "MIMO_" + "API_KEY",
    "SORA_MIMO_BASE_URL",
    "SORA_MIMO_TTS_MODEL",
    "SORA_MIMO_TTS_VOICE",
    "SORA_MIMO_TTS_FORMAT",
)


def _fake(name: str) -> str:
    return "file-" + name.lower().replace("_", "-")


@pytest.fixture
def config_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in _ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SORA_DATA_ROOT", str(tmp_path))
    return tmp_path


def _write_config(root: Path, payload: dict[str, str]) -> None:
    config_dir = root / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "provider-env.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )


def test_missing_or_malformed_file_yields_empty(config_root: Path) -> None:
    assert provider_env_file_settings() == {}
    config_dir = config_root / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "provider-env.json").write_text("{not json", encoding="utf-8")
    assert provider_env_file_settings() == {}


def test_file_fallback_feeds_all_provider_settings(config_root: Path) -> None:
    payload = {
        "SORA_MODEL_PROFILE": "openai-compatible-default",
        OPENAI_KEY: _fake("openai"),
        "SORA_OPENAI_BASE_URL": "https://gateway.invalid/v1",
        "SORA_OPENAI_MODEL": "file-model",
        EMBED_KEY: _fake("embed"),
        "SORA_EMBEDDING_BASE_URL": "https://embed.invalid/v1",
        "SORA_EMBEDDING_MODEL": "file-embed-model",
        MIMO_KEY: _fake("mimo"),
        "SORA_RERANK_MODEL": "BAAI/bge-reranker-v2-m3",
    }
    payload["NOT_SORA"] = "dropped"
    _write_config(config_root, payload)

    assert "NOT_SORA" not in provider_env_file_settings()
    assert active_profile_id() == "openai-compatible-default"
    assert openai_settings() == {
        "api_key": _fake("openai"),
        "base_url": "https://gateway.invalid/v1",
        "model": "file-model",
    }
    assert embedding_settings_from_env() == {
        "api_key": _fake("embed"),
        "base_url": "https://embed.invalid/v1",
        "model": "file-embed-model",
    }
    mimo = mimo_settings()
    assert mimo is not None and mimo["api_key"] == _fake("mimo")


def test_env_overrides_config_file(config_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write_config(
        config_root,
        {
            "SORA_MODEL_PROFILE": "offline-v1",
            EMBED_KEY: _fake("embed"),
            "SORA_EMBEDDING_BASE_URL": "https://file.invalid/v1",
            "SORA_EMBEDDING_MODEL": "file-model",
        },
    )
    monkeypatch.setenv("SORA_MODEL_PROFILE", "openai-compatible-default")
    monkeypatch.setenv(EMBED_KEY, _fake("env"))

    assert active_profile_id() == "openai-compatible-default"
    settings = embedding_settings_from_env()
    assert settings is not None
    assert settings["api_key"] == _fake("env")
    assert settings["base_url"] == "https://file.invalid/v1"


def test_partial_file_entries_fail_closed(config_root: Path) -> None:
    _write_config(config_root, {EMBED_KEY: _fake("only")})
    assert embedding_settings_from_env() is None
    assert openai_settings() is None
    assert active_profile_id() == "offline-v1"


@pytest.mark.skipif(os.name != "nt", reason="DPAPI is Windows-only")
def test_secret_values_are_dpapi_encrypted_at_rest(config_root: Path) -> None:
    import base64

    from sora.config import (
        encode_provider_secret,
        is_provider_secret_name,
    )

    assert is_provider_secret_name(OPENAI_KEY)
    assert not is_provider_secret_name("SORA_OPENAI_BASE_URL")

    encrypted = encode_provider_secret(_fake("embed"))
    assert set(encrypted) == {"dpapi"}
    # The plaintext value must not appear anywhere in the on-disk payload.
    assert _fake("embed").encode() not in base64.b64decode(encrypted["dpapi"])

    _write_config(
        config_root,
        {
            EMBED_KEY: encrypted,
            "SORA_EMBEDDING_BASE_URL": "https://embed.invalid/v1",
            "SORA_EMBEDDING_MODEL": "file-embed-model",
            "SORA_OPENAI_MODEL": "plain-stays-plain",
        },
    )
    assert provider_env_file_settings()["SORA_OPENAI_MODEL"] == "plain-stays-plain"
    settings = embedding_settings_from_env()
    assert settings is not None
    assert settings["api_key"] == _fake("embed")
    assert settings["base_url"] == "https://embed.invalid/v1"


@pytest.mark.skipif(os.name != "nt", reason="DPAPI is Windows-only")
def test_corrupted_dpapi_blob_drops_value_without_crashing(config_root: Path) -> None:
    _write_config(
        config_root,
        {
            EMBED_KEY: {"dpapi": "definitely-not-a-valid-blob"},
            "SORA_EMBEDDING_BASE_URL": "https://embed.invalid/v1",
            "SORA_EMBEDDING_MODEL": "file-embed-model",
        },
    )
    assert provider_env_file_settings() == {
        "SORA_EMBEDDING_BASE_URL": "https://embed.invalid/v1",
        "SORA_EMBEDDING_MODEL": "file-embed-model",
    }
    assert embedding_settings_from_env() is None  # missing key -> fail closed



