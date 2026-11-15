# 换库的临时文件与 DPAPI 包装失败时要留警告：否则读数像「本来就没事」。

from __future__ import annotations

import logging
from pathlib import Path

from sora.continuity import vault as vault_module
from sora.continuity.vault import Vault, VaultError
from sora.store.sqlcipher_driver import sweep_converted_leftovers


def test_a_leftover_conversion_target_that_cannot_be_removed_is_logged(
    tmp_path: Path, monkeypatch, caplog
) -> None:
    """删不掉的换库目标会留到下次启动，日志里要看得到名字。"""

    leftover = tmp_path / "state.converted.db"
    leftover.write_bytes(b"x")
    real_unlink = Path.unlink

    def denied(self, *args, **kwargs):
        if self.name == leftover.name:
            raise PermissionError("denied")
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", denied)
    with caplog.at_level(logging.WARNING):
        swept = sweep_converted_leftovers(tmp_path, "state.converted.db")

    assert swept == []
    assert "converted leftover not removed" in caplog.text


def test_privacy_creation_without_dpapi_is_logged(tmp_path: Path, monkeypatch, caplog) -> None:
    """DPAPI 包装失败仍然建好隐私库（只认密码），但要留痕。"""

    def broken(_data: bytes) -> bytes:
        raise VaultError("dpapi unavailable")

    monkeypatch.setattr(vault_module, "_dpapi_protect", broken)
    with caplog.at_level(logging.WARNING):
        Vault(tmp_path / "vault.json").create_privacy("correct horse")

    assert "dpapi wrap unavailable at creation" in caplog.text
