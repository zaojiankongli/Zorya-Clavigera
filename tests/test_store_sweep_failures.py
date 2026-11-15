# 清理删不掉时要留警告：暂存文件会一直算进容量，明文残留是隐私问题。

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace

from sora.store.backup import _record_conversion_outcome, sweep_restore_tmp


def test_a_restore_temp_that_cannot_be_removed_is_logged(
    tmp_path: Path, monkeypatch, caplog
) -> None:
    """删不掉的还原临时文件会留成孤儿，日志里要看得到它的名字。"""

    orphan = tmp_path / "state.db.restore-abc.tmp"
    orphan.write_bytes(b"x")
    paths = SimpleNamespace(data=tmp_path)

    real_unlink = Path.unlink

    def denied(self, *args, **kwargs):
        if self.name == orphan.name:
            raise PermissionError("denied")
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", denied)
    with caplog.at_level(logging.WARNING):
        swept = sweep_restore_tmp(paths)

    assert swept == []
    assert "restore temp leftover not removed" in caplog.text and orphan.name in caplog.text


def test_a_conversion_outcome_that_cannot_be_written_is_logged(tmp_path: Path, caplog) -> None:
    """结果文件写不进去，用户就只剩「什么都没发生」，所以要留痕。"""

    not_a_dir = tmp_path / "backups"
    not_a_dir.write_text("occupied", encoding="utf-8")
    paths = SimpleNamespace(backups=not_a_dir)

    with caplog.at_level(logging.WARNING):
        _record_conversion_outcome(paths, {"converted": False, "error": "boom"})

    assert "conversion outcome not recorded" in caplog.text
