# 配置文件读取的两道门：BOM 与解析失败可见性。
#
# 一次真实事故：PowerShell 的 Set-Content -Encoding UTF8 给 provider-env.json 写了
# BOM，而读取用 utf-8 解码后直接 json.loads，遇到 BOM 抛 JSONDecodeError，异常被
# 当成「文件不存在」吞掉。表现是文件里明明有密钥、Core 却退回离线档位，用户得不到
# 任何提示——整个 Provider 配置被静默忽略。

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from sora.config import provider_env_file, provider_env_file_settings


@pytest.fixture()
def config_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SORA_DATA_ROOT", str(tmp_path))
    target = tmp_path / "config"
    target.mkdir(parents=True, exist_ok=True)
    return target / "provider-env.json"


def test_a_plain_file_is_read(config_root: Path) -> None:
    config_root.write_text(json.dumps({"SORA_MODEL_PROFILE": "offline-v1"}), encoding="utf-8")
    assert provider_env_file_settings()["SORA_MODEL_PROFILE"] == "offline-v1"


def test_a_file_with_a_bom_is_still_read(config_root: Path) -> None:
    """PowerShell 的 Set-Content -Encoding UTF8 会写 BOM。"""

    payload = json.dumps({"SORA_OBS_URL": "ws://127.0.0.1:4455"})
    config_root.write_bytes(b"\xef\xbb\xbf" + payload.encode("utf-8"))
    settings = provider_env_file_settings()
    assert settings["SORA_OBS_URL"] == "ws://127.0.0.1:4455"


def test_a_missing_file_is_silent(config_root: Path) -> None:
    """没有配置文件是正常状态：零 Provider 是默认。"""

    assert not config_root.exists()
    assert provider_env_file_settings() == {}


def test_a_malformed_file_says_so(config_root: Path, caplog: pytest.LogCaptureFixture) -> None:
    """文件在但解析不了：必须留下一条日志，否则用户只会看到「配了密钥还是离线」。"""

    config_root.write_text("{ not json", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        settings = provider_env_file_settings()
    assert settings == {}
    assert any("not valid JSON" in record.message for record in caplog.records)


def test_a_non_object_file_says_so(config_root: Path, caplog: pytest.LogCaptureFixture) -> None:
    config_root.write_text("[1, 2, 3]", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        settings = provider_env_file_settings()
    assert settings == {}
    assert any("not a JSON object" in record.message for record in caplog.records)


def test_the_path_follows_the_data_root(config_root: Path) -> None:
    assert provider_env_file() == config_root
