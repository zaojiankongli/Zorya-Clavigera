"""记忆架构 §10.2：检索走的是 FTS5 那张表；同名的那张普通表不参与检索。"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CORE = REPO / "core" / "src" / "sora"


def test_the_lexical_channel_reads_the_fts5_virtual_table() -> None:
    """词面检索读的是 assertion_search（FTS5），并且用 bm25 排序。"""

    retrieval = (CORE / "cognition" / "retrieval.py").read_text(encoding="utf-8")
    assert "bm25(assertion_search)" in retrieval
    assert "FROM assertion_search" in retrieval
    assert "assertion_search MATCH" in retrieval


def test_the_plain_table_of_the_same_name_is_not_read_anywhere() -> None:
    """同名普通表 assertion_fts 没有任何读取与写入，只在遗忘时被删。"""

    readers: list[str] = []
    for path in CORE.rglob("*.py"):
        relative = str(path.relative_to(CORE)).replace("\\", "/")
        text = path.read_text(encoding="utf-8")
        for line in text.splitlines():
            if "assertion_fts" in line and not line.strip().startswith("#"):
                if "CREATE TABLE" in line or "DELETE FROM" in line:
                    continue
                readers.append(f"{relative}: {line.strip()}")
    assert not readers, f"这张表被读写了：{readers}"


def test_the_vector_channel_has_an_explicit_abstain_floor() -> None:
    """向量通道有明确的弃答下限，不是一个「总取最像的」。"""

    from sora.cognition.retrieval import VECTOR_ABSTAIN_MIN_COSINE

    assert VECTOR_ABSTAIN_MIN_COSINE == 0.78
