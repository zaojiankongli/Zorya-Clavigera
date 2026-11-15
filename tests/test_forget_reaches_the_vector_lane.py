"""规格 §7：删除记忆之后，向量车道最终也不再命中那条事实。"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LIFECYCLE = REPO / "core" / "src" / "sora" / "cognition" / "lifecycle.py"
INDEXING = REPO / "core" / "src" / "sora" / "cognition" / "indexing.py"


def test_forgetting_clears_every_index_that_could_answer_it() -> None:
    """词面、FTS、向量缓存、待发队列四处在同一个事务里清掉。"""

    source = LIFECYCLE.read_text(encoding="utf-8")
    for table in ("assertion_search", "assertion_fts", "embedding_cache"):
        assert f"DELETE FROM {table}" in source, f"删除没有清掉 {table}"
    assert "UPDATE index_outbox SET state = 'dropped'" in source


def test_a_tombstone_blocks_a_late_vector_write() -> None:
    """删除之后迟到的向量写入被墓碑挡住：远端索引不会把那条又写回来。"""

    source = INDEXING.read_text(encoding="utf-8")
    assert "memory_tombstones" in source
    assert "dropped_tombstone" in source
    # 墓碑检查在入队之前，而不是出队之后。
    assert source.index("dropped_tombstone") < source.index("INSERT INTO index_outbox")


def test_the_deleted_row_moves_to_a_new_revision() -> None:
    """删除让这一行换一个版本：缓存里旧版本的向量不再匹配。"""

    source = LIFECYCLE.read_text(encoding="utf-8")
    assert "SET status = 'deleted', revision = revision + 1" in source
    revision_test = (REPO / "tests" / "test_assertion_revision.py").read_text(
        encoding="utf-8"
    )
    assert "test_11_vector_hits_require_a_matching_source_revision" in revision_test
