"""规格 §1：备份与迁移都带着谱系信息，迁移之后身份延续、写入世代抬一格。"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BACKUP = REPO / "core" / "src" / "sora" / "store" / "backup.py"
MIGRATION = REPO / "core" / "src" / "sora" / "continuity" / "migration.py"


def test_a_backup_manifest_carries_the_lineage() -> None:
    """备份带谱系：还原时才知道备份的是哪位实例的哪条分支。"""

    source = BACKUP.read_text(encoding="utf-8")
    # 只看备份清单那一块：读取面里也有一个同名键，不能靠全文出现就算过。
    start = source.index("manifest = {")
    block = source[start : source.index("man_path = paths.backups", start)]
    assert '"lineage": lineage' in block, "备份清单里没有谱系"
    assert "_read_lineage" in source
    assert "app_meta WHERE key LIKE 'lineage.%'" in source


def test_a_migration_package_declares_the_instance_it_came_from() -> None:
    """迁移包声明来源实例的五个标识与写入世代。"""

    source = MIGRATION.read_text(encoding="utf-8")
    for field in (
        "character_id",
        "lineage_id",
        "instance_id",
        "branch_id",
        "writer_epoch",
        "instance_state",
    ):
        assert f'"{field}"' in source, f"迁移包少了 {field}"


def test_only_an_active_instance_can_migrate() -> None:
    """已经在迁移中或已退役的实例不能再发一份包。"""

    source = MIGRATION.read_text(encoding="utf-8")
    assert 'if state != "active":' in source
    assert "only 'active' instances can migrate" in source


def test_the_handoff_token_is_never_written_down() -> None:
    """交接口令只给一次：包里只存它的摘要。"""

    source = MIGRATION.read_text(encoding="utf-8")
    assert 'hashlib.sha256(token.encode("utf-8")).hexdigest()' in source
    assert "returned exactly once" in source
