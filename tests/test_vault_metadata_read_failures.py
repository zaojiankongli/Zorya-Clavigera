# 保险库元数据读不出来、路径读不动时都要留痕：前者别显示成「不知道模式」，后者别当成可以创建。

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from sora.application.vault_service import VaultService
from sora.continuity.vault import Vault, VaultError


def test_a_corrupt_metadata_file_is_logged(tmp_path: Path, caplog) -> None:
    """元数据坏了，状态仍是「有保险库、模式未知」，但日志里要说明读失败。"""

    path = tmp_path / "vault.json"
    path.write_text("{not json", encoding="utf-8")

    with caplog.at_level(logging.WARNING):
        status = VaultService(Vault(path)).status()

    assert status.exists is True
    assert status.mode is None
    assert "vault status: metadata could not be read" in caplog.text


def test_creation_refuses_an_unreadable_vault_path(tmp_path: Path, monkeypatch) -> None:
    """路径读不动时创建必须失败：否则会覆盖掉打开这个库的唯一凭据。"""

    path = tmp_path / "vault.json"
    real_stat = Path.stat

    def denied(self, *args, **kwargs):
        if self.name == "vault.json":
            raise PermissionError("denied")
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", denied)
    with pytest.raises(VaultError):
        Vault(path).create_privacy("correct horse")

    # 用未被替换的 stat 确认没有写出任何文件（exists() 此刻也会走被替换的那条路）。
    with pytest.raises(FileNotFoundError):
        real_stat(path)


def test_creation_still_refuses_a_vault_that_exists(tmp_path: Path) -> None:
    """正常情形照旧：已经存在就拒绝创建。"""

    path = tmp_path / "vault.json"
    Vault(path).create_convenience()
    with pytest.raises(Exception) as excinfo:
        Vault(path).create_convenience()
    assert "already exists" in str(excinfo.value)
