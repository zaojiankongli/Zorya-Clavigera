from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path

from sora.cognition.encoding import extract_user_assertions

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "core"
    / "scripts"
    / "backfill_batch_header_evidence.py"
)
spec = importlib.util.spec_from_file_location("backfill_batch_header_evidence", SCRIPT)
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_colon_in_a_spoken_line_is_not_treated_as_a_speaker_prefix() -> None:
    content = (
        "（下面几条是刚才发来的消息；每条前面标了发来的时间，按顺序一起回。）\n"
        "[11-18 15:16] 朋友说：我喜欢猫\n"
        "[11-18 15:17] 我的爱好：跑步\n"
        "[11-18 15:18] 阿策：我叫阿策\n"
    )
    lines = module.strip_batch_header(content, speaker_name="阿策").splitlines()
    assert lines == ["朋友说：我喜欢猫", "我的爱好：跑步", "我叫阿策"]
    facts = [
        (item["subject"], item["predicate"], item["object"])
        for line in lines
        for item in extract_user_assertions(line)
    ]
    assert not any(item[0] == "user" and item[1] == "likes" and item[2] == "猫" for item in facts)


def test_backup_uses_sqlite_backup_for_readable_databases(tmp_path: Path) -> None:
    source = tmp_path / "state.db"
    conn = sqlite3.connect(source)
    conn.execute("CREATE TABLE probe (value TEXT)")
    conn.execute("INSERT INTO probe VALUES ('consistent')")
    conn.commit()
    conn.close()
    memory = tmp_path / "memory-independent.db"
    conn = sqlite3.connect(memory)
    conn.execute("CREATE TABLE items (value TEXT)")
    conn.execute("INSERT INTO items VALUES ('saved')")
    conn.commit()
    conn.close()

    backups = module.backup_databases(tmp_path)

    assert len(backups) == 2
    for original, backup in zip((source, memory), backups, strict=True):
        assert backup != original
        assert backup.exists()
        check = sqlite3.connect(backup)
        assert check.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] > 0
        check.close()
    first = sqlite3.connect(backups[0])
    assert first.execute("SELECT value FROM probe").fetchone() == ("consistent",)
    first.close()
