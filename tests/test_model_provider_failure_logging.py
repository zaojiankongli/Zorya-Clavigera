# 模型网关的兜底只给一个 provider_error：至少把异常类型留在日志里（正文绝不记）。

from __future__ import annotations

import logging

import httpx
import pytest

from sora.ports.model import ModelProviderError, OpenAICompatibleModel


def _broken_transport() -> httpx.MockTransport:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise RuntimeError("secret-looking body: sk-abc123")

    return httpx.MockTransport(handler)


async def test_an_unexpected_provider_error_logs_only_its_type(caplog) -> None:
    """兜底仍然抛 provider_error，日志里只出现类型名，不出现异常正文。"""

    model = OpenAICompatibleModel(
        {"base_url": "https://example.invalid/v1", "api_key": "test-key", "model": "m"},
        transport=_broken_transport(),
    )

    with caplog.at_level(logging.WARNING):
        with pytest.raises(ModelProviderError) as excinfo:
            async for _chunk in model.stream(system="s", history=[], user_text="hi"):
                pass

    assert excinfo.value.code == "provider_error"
    assert "model provider call failed: RuntimeError" in caplog.text
    assert "sk-abc123" not in caplog.text
