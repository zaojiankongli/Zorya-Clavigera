from sora.cognition.vocabulary import (
    LANGUAGE_RESOURCES,
    PREDICATE_IDS,
    PREDICATES,
    UNRECORDED_PROTOTYPES,
    language_terms,
    predicate_spec,
)


def test_predicate_ids_are_unique_and_complete():
    ids = [spec.id for spec in PREDICATES]
    assert len(ids) == len(set(ids))
    assert PREDICATE_IDS == set(ids)


def test_every_predicate_declares_a_label():
    assert all(spec.label.strip() for spec in PREDICATES)


def test_prototype_ids_are_unique_across_recorded_and_unrecorded():
    ids = [spec.id for predicate in PREDICATES for spec in predicate.prototypes]
    ids += [spec.id for spec in UNRECORDED_PROTOTYPES]
    assert len(ids) == len(set(ids))


def test_language_resource_ids_are_unique():
    ids = [resource.id for resource in LANGUAGE_RESOURCES]
    assert len(ids) == len(set(ids))


def test_unknown_predicate_fails_at_the_lookup():
    try:
        predicate_spec("not_a_predicate")
    except ValueError as error:
        assert "not_a_predicate" in str(error)
    else:
        raise AssertionError("an undeclared predicate must not resolve")


def test_unknown_language_resource_fails_at_the_lookup():
    try:
        language_terms("not_a_resource")
    except ValueError as error:
        assert "not_a_resource" in str(error)
    else:
        raise AssertionError("an undeclared resource must not resolve")


def test_single_valued_predicates_carry_no_embed_seeds():
    """单值槽位不种种子：管线拒绝用模糊片段填单值槽，种子只会是装饰。"""

    dead = [
        spec.id
        for spec in PREDICATES
        if spec.embed_seeds and not spec.multi_valued
    ]
    assert dead == []


def test_emotion_lexicon_has_one_declaration():
    """三处情绪判定读同一份资源，不再各自维护一张表。"""

    from sora.memory.encode import _EMOTION_MARKERS as encode_markers
    from sora.memory.salience import _AROUSAL_MARKERS as salience_markers
    from sora.presence.group_chatter import _EMOTION_MARKERS as chatter_markers

    declared = language_terms("emotion")
    assert encode_markers == declared
    assert salience_markers == declared
    assert chatter_markers == declared


def test_temporal_tokens_have_one_declaration():
    """问句时间线索只有一份声明，两个模块都从它派生。"""

    from sora.cognition.query_intent import _CURRENT_TOKENS as intent_current
    from sora.cognition.query_intent import _EARLIEST_TOKENS as intent_earliest
    from sora.cognition.retrieval import _EARLIEST_TOKENS as retrieval_earliest

    assert intent_earliest == language_terms("earliest_time")
    assert retrieval_earliest == language_terms("earliest_time")
    assert intent_current == language_terms("current_time")


def test_derived_views_match_the_declaration():
    """派生视图不复制数据：谓词标签、单值表、动词短语表、种子表都来自声明。"""

    from sora.cognition.extractors import _SEMANTIC_SEEDS
    from sora.cognition.predicates import MULTI_VALUED_PREDICATES, VERB_PHRASE_PREDICATES
    from sora.cognition.retrieval import _PREDICATE_EMBED, PREDICATE_PROTOTYPES

    assert _PREDICATE_EMBED == {spec.id: spec.label for spec in PREDICATES}
    assert MULTI_VALUED_PREDICATES == {
        spec.id for spec in PREDICATES if spec.multi_valued
    }
    assert VERB_PHRASE_PREDICATES == {
        spec.id for spec in PREDICATES if spec.verb_phrase
    }
    assert _SEMANTIC_SEEDS == {
        spec.id: spec.embed_seeds for spec in PREDICATES if spec.embed_seeds
    }
    declared_prototypes = [
        (spec.id, predicate.id)
        for predicate in PREDICATES
        for spec in predicate.prototypes
    ] + [(spec.id, None) for spec in UNRECORDED_PROTOTYPES]
    assert [(item.id, item.predicate) for item in PREDICATE_PROTOTYPES] == declared_prototypes
