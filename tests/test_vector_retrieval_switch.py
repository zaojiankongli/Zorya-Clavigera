# 向量检索可逆总开关：默认停用；embedding 配置仍在，开关开启即恢复。零 Provider。
from __future__ import annotations

from sora.config import vector_retrieval_enabled
from sora.ports import status as status_mod

_SETTINGS = {'api_key': 'k', 'base_url': 'https://example.invalid/v1', 'model': 'm'}


def test_switch_defaults_off(monkeypatch) -> None:
    monkeypatch.delenv('SORA_VECTOR_RETRIEVAL', raising=False)
    assert vector_retrieval_enabled() is False


def test_env_truthy_enables(monkeypatch) -> None:
    monkeypatch.setenv('SORA_VECTOR_RETRIEVAL', '1')
    assert vector_retrieval_enabled() is True


def test_env_non_truthy_stays_off(monkeypatch) -> None:
    monkeypatch.setenv('SORA_VECTOR_RETRIEVAL', 'maybe')
    assert vector_retrieval_enabled() is False


def test_embedding_stays_disabled_while_switch_off(monkeypatch) -> None:
    monkeypatch.setattr(status_mod, 'embedding_settings_from_env', lambda: dict(_SETTINGS))
    result = status_mod.resolve_provider_status()
    assert result['embedding'] == 'disabled'


def test_switch_on_restores_embedding(monkeypatch) -> None:
    monkeypatch.setattr(status_mod, 'embedding_settings_from_env', lambda: dict(_SETTINGS))
    monkeypatch.setattr(status_mod, 'vector_retrieval_enabled', lambda: True)
    result = status_mod.resolve_provider_status()
    assert result['embedding'] == 'configured'


def test_switch_on_without_settings_stays_disabled(monkeypatch) -> None:
    monkeypatch.setattr(status_mod, 'embedding_settings_from_env', lambda: None)
    monkeypatch.setattr(status_mod, 'vector_retrieval_enabled', lambda: True)
    result = status_mod.resolve_provider_status()
    assert result['embedding'] == 'disabled'
