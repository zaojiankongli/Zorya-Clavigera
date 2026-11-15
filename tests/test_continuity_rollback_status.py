# 回滚残留的 stat 只在「文件不存在」时才算「没有残留」；其他读失败要留警告。

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace

from sora.ipc.handlers.continuity import conversion_rollback_status


def test_an_unreadable_archive_path_is_logged(tmp_path: Path, monkeypatch, caplog) -> None:
    """权限不对这一类读失败：答案照旧是「没有」，但要留痕。"""

    paths = SimpleNamespace(backups=tmp_path, db_path=Path("sora.db"))
    real_stat = Path.stat

    def denied(self, *args, **kwargs):
        if self.name == "sora.db":
            raise PermissionError("denied")
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", denied)
    with caplog.at_level(logging.WARNING):
        status = conversion_rollback_status(paths)

    assert status == {"exists": False, "bytes": None, "relative_path": None}
    assert "rollback archive could not be stat'ed" in caplog.text


def test_a_missing_archive_stays_quiet(tmp_path: Path, caplog) -> None:
    """正常情形（没有残留）不该刷日志。"""

    paths = SimpleNamespace(backups=tmp_path, db_path=Path("sora.db"))
    with caplog.at_level(logging.WARNING):
        status = conversion_rollback_status(paths)

    assert status["exists"] is False
    assert "rollback archive" not in caplog.text
