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

def test_the_resolved_status_is_what_the_runtime_reads(monkeypatch) -> None:
    """运行时读的是同一个字典：解析结果必须原地写回 PROVIDER_STATUS。

    2026-11-21 之前没有任何地方写这个字典，检索与索引的门禁一直读到零 Provider
    基线，向量通道因此无论设置如何都不工作——而 embedding provider 本身是按
    解析结果建好的。解析一次，写回一次。
    """

    saved = dict(status_mod.PROVIDER_STATUS)
    try:
        monkeypatch.setattr(status_mod, 'embedding_settings_from_env', lambda: dict(_SETTINGS))
        monkeypatch.setattr(status_mod, 'vector_retrieval_enabled', lambda: True)
        status_mod.resolve_provider_status()
        assert status_mod.PROVIDER_STATUS['embedding'] == 'configured'

        monkeypatch.setattr(status_mod, 'vector_retrieval_enabled', lambda: False)
        status_mod.resolve_provider_status()
        assert status_mod.PROVIDER_STATUS['embedding'] == 'disabled'
    finally:
        status_mod.PROVIDER_STATUS.clear()
        status_mod.PROVIDER_STATUS.update(saved)
