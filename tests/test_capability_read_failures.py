# 能力目录与技能文件读不动时要留警告：那个能力会像不存在一样消失。

from __future__ import annotations

import logging
from pathlib import Path

from sora.capability.catalog import _module_registers_faces
from sora.capability.skill_files import _parse_skill_file


def test_a_face_module_that_cannot_be_parsed_is_logged(tmp_path: Path, caplog) -> None:
    """语法坏掉的面模块不会被导入，日志里要留下它的文件名。"""

    broken = tmp_path / "broken_face.py"
    broken.write_text("def (\n", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        registers = _module_registers_faces(broken, "faces")

    assert registers is False
    assert "face module could not be parsed: broken_face.py" in caplog.text


def test_a_skill_file_that_cannot_be_read_is_logged(tmp_path: Path, monkeypatch, caplog) -> None:
    """技能文件读不动时从索引里消失，但要能看到是哪个文件。"""

    path = tmp_path / "note.md"
    path.write_text("---\n---\n", encoding="utf-8")
    real_read = Path.read_text

    def denied(self, *args, **kwargs):
        if self.name == "note.md":
            raise PermissionError("denied")
        return real_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", denied)
    with caplog.at_level(logging.WARNING):
        parsed = _parse_skill_file(path)

    assert parsed is None
    assert "skill file could not be read: note.md" in caplog.text
