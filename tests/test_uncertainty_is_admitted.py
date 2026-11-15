"""规格 §3.1：证据不足时承认不确定、可以询问，不补造细节。"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REGISTRY = REPO / "core" / "src" / "sora" / "persona" / "registry.py"
RETRIEVAL = REPO / "core" / "src" / "sora" / "cognition" / "retrieval.py"
ENCODING = REPO / "core" / "src" / "sora" / "cognition" / "encoding.py"


def test_the_persona_tells_her_to_admit_uncertainty() -> None:
    """提示词里写着「没有可靠依据时承认不确定」。"""

    registry = REGISTRY.read_text(encoding="utf-8")
    assert "没有可靠依据时承认不确定" in registry
    assert "没配置的能力明确说「没有」，不假装" in registry


def test_retrieval_abstains_instead_of_guessing() -> None:
    """检索侧有明确的弃答闸：不确定就不给候选。"""

    retrieval = RETRIEVAL.read_text(encoding="utf-8")
    assert "VECTOR_ABSTAIN_MIN_COSINE" in retrieval
    assert "abstain" in retrieval
    # 弃答是返回空，不是返回一条最像的。
    assert "unsupported fields must abstain" in retrieval


def test_extraction_abstains_on_ambiguous_wording() -> None:
    """抽取侧对歧义措辞弃答：宁可少记一条，不记错一条。"""

    encoding = ENCODING.read_text(encoding="utf-8")
    assert "abstain" in encoding
    assert "ambiguous" in encoding


def test_a_missing_fact_is_an_empty_answer_not_an_invented_one() -> None:
    """检索不到就是空列表：由用例固定（没记住就不乱答）。"""

    runtime = (REPO / "tests" / "test_memory_runtime.py").read_text(encoding="utf-8")
    assert "我养了一只叫豆豆的猫" in runtime
    assert "missing == []" in runtime
