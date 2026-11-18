from __future__ import annotations

import pytest

from sora.evaluation import EVALUATION_REGISTRY, EvaluationRegistry, EvaluationSpec


def test_evaluation_registry_selects_c1_profile_without_changing_catalog_order() -> None:
    c1 = EVALUATION_REGISTRY.select(component="C1")

    assert [spec.id for spec in c1] == [
        "c1-memory-retrieval-contract",
        "c1-memory-retrieval-quality",
        "c1-open-memory-retrieval-quality",
        "c1-runtime-memory-lifecycle",
        "c1-vector-rerank-contract",
        "c1-open-memory-retrieval-provider",
        "c1-memory-subjective-provider",
        "embedding-chinese-provider",
    ]
    assert EVALUATION_REGISTRY.select(("c1-vector-rerank-contract",))[0].component == "C1"
    assert EVALUATION_REGISTRY.components == ("C0", "C1", "C2", "C3", "C4", "C5", "M1", "M3")
    m1 = EVALUATION_REGISTRY.select(component="M1")
    assert [spec.id for spec in m1] == [
        "m1-persona-dialogue-contract",
        "m1-persona-dialogue-provider",
    ]
    provider = EVALUATION_REGISTRY.select(("m1-persona-dialogue-provider",))[0]
    assert provider.external_provider is True
    subjective = EVALUATION_REGISTRY.select(("c1-memory-subjective-provider",))[0]
    assert subjective.external_provider is True
    assert subjective.expected_cases == 3


def test_evaluation_registry_is_immutable_and_rejects_empty_profiles() -> None:
    spec = EvaluationSpec(
        id="test-evaluation",
        title="test",
        version="1",
        component="TEST",
        test_files=("../tests/test_evaluation.py",),
    )
    extended = EVALUATION_REGISTRY.register(spec)

    assert all(item.id != spec.id for item in EVALUATION_REGISTRY.specs)
    assert extended.specs[-1] is spec
    with pytest.raises(ValueError, match="unknown evaluation id"):
        extended.select(("missing",))
    with pytest.raises(ValueError, match="evaluation ids must be unique"):
        extended.select(("test-evaluation", "test-evaluation"))


def test_evaluation_registry_rejects_duplicate_ids() -> None:
    spec = EvaluationSpec(
        id="duplicate",
        title="test",
        version="1",
        component="TEST",
        test_files=("../tests/test_evaluation.py",),
    )
    with pytest.raises(ValueError, match="evaluation ids must be unique"):
        EvaluationRegistry.from_specs((spec, spec))
