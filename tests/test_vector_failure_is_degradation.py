"""规格 §7：向量或云 API 故障时本地状态完整，相关能力明确降级，不写成关系变化。"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
RUNS = REPO / "core" / "src" / "sora" / "runtime" / "runs.py"
HEALTH = REPO / "core" / "src" / "sora" / "health.py"


def test_a_failed_query_embedding_falls_back_to_lexical_and_says_so() -> None:
    """检索降级：拿不到查询向量就只用词面，并且留一条警告。"""

    source = RUNS.read_text(encoding="utf-8")
    assert "query embedding failed; lexical only" in source
    block = source[source.index("async def query_vector_factory") :]
    block = block[: block.index("if callable(hit_query)")]
    assert "query_vector = None" in block, "失败时没有退到词面检索"
    assert "return None" in block


def test_a_vector_failure_is_a_degraded_part_not_a_relationship_change() -> None:
    """故障写进健康面，不写进关系。"""

    health = HEALTH.read_text(encoding="utf-8")
    assert "STATE_DEGRADED" in health
    runs_source = RUNS.read_text(encoding="utf-8")
    block = runs_source[runs_source.index("query embedding failed") :][:400]
    for word in ("trust", "relationship", "familiar"):
        assert word not in block, f"检索降级分支改动了关系状态：{word}"


def test_the_vector_probe_reports_its_reason() -> None:
    """探针失败时健康面只剩 unavailable：原因必须留在日志里（已有用例守着）。"""

    probe_test = (REPO / "tests" / "test_vector_probe_read_failures.py").read_text(
        encoding="utf-8"
    )
    assert "向量检索探针失败" in probe_test
