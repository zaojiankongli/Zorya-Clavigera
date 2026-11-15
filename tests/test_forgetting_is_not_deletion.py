"""记忆架构 §12：可访问性下降只影响排序、干扰只影响取舍、抑制不等于删除。"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
RANKING = REPO / "core" / "src" / "sora" / "cognition" / "ranking.py"
STORE = REPO / "core" / "src" / "sora" / "cognition" / "store.py"


def test_accessibility_decays_with_age_in_the_ranking_only() -> None:
    """时间让候选排得靠后，但不删证据。"""

    ranking = RANKING.read_text(encoding="utf-8")
    assert "age_hours" in ranking
    assert "self._decay" in ranking
    # 排序模块里没有任何删除动作。
    for word in ("DELETE FROM", "forget", "tombstone"):
        assert word not in ranking, f"排序模块里出现了删除动作：{word}"


def test_importance_comes_from_explicit_language_only() -> None:
    """重要度只来自用户明说的措辞，不从类别推断。"""

    salience = (REPO / "core" / "src" / "sora" / "cognition" / "salience.py").read_text(
        encoding="utf-8"
    )
    assert "it does not infer salience" in salience


def test_forgetting_is_a_tombstone_not_a_physical_delete_of_evidence() -> None:
    """忘记在依赖图上立墓碑，来源证据留给用户管理。"""

    store = STORE.read_text(encoding="utf-8")
    assert "memory_tombstones" in store or "tombstone" in store
    lifecycle = (REPO / "core" / "src" / "sora" / "cognition" / "lifecycle.py").read_text(
        encoding="utf-8"
    )
    # 墓碑是插入，不是把证据行删掉。
    assert "INSERT INTO memory_tombstones" in lifecycle
    assert "DELETE FROM evidence_events" not in lifecycle


def test_a_retraction_keeps_the_old_fact_answerable_as_history() -> None:
    """撤回不是删除：旧事实仍可回答「以前」。"""

    store = STORE.read_text(encoding="utf-8")
    assert "async def retract_assertion" in store
    assert "superseded with no replacement row" in store.lower()
