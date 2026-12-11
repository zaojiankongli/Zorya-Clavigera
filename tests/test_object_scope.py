from __future__ import annotations

import pytest

from sora.cognition.object_scope import (
    DEFAULT_OBJECT_SCOPE_REGISTRY,
    MarkerObjectScope,
    ObjectScopeRegistry,
    matches_object_scope,
)


def test_color_scope_is_bounded_and_does_not_guess_unrelated_objects() -> None:
    assert matches_object_scope("color", "蓝色")
    assert matches_object_scope("color", "深蓝")
    assert not matches_object_scope("color", "咖啡")


def test_object_scope_registry_is_immutable_and_allow_listed() -> None:
    extended = DEFAULT_OBJECT_SCOPE_REGISTRY.register(
        MarkerObjectScope(id="music", markers=("音乐", "歌曲"))
    )

    assert not DEFAULT_OBJECT_SCOPE_REGISTRY.contains("music")
    assert extended.contains("music")
    assert extended.matches("music", "歌曲")
    with pytest.raises(ValueError, match="scope ids must be unique"):
        ObjectScopeRegistry.from_scopes(
            (
                MarkerObjectScope(id="same", markers=("a",)),
                MarkerObjectScope(id="same", markers=("b",)),
            )
        )
    with pytest.raises(ValueError, match="unknown object scope"):
        matches_object_scope("missing", "蓝色")


def test_default_scopes_declare_whether_their_marker_table_is_complete() -> None:
    assert DEFAULT_OBJECT_SCOPE_REGISTRY.is_complete("color")
    assert not DEFAULT_OBJECT_SCOPE_REGISTRY.is_complete("food")
    assert not DEFAULT_OBJECT_SCOPE_REGISTRY.is_complete("drink")
    with pytest.raises(ValueError, match="unknown object scope"):
        DEFAULT_OBJECT_SCOPE_REGISTRY.is_complete("missing")


def test_marker_object_scope_defaults_to_an_incomplete_marker_table() -> None:
    scope = MarkerObjectScope(id="music", markers=("音乐", "歌曲"))

    assert scope.complete is False
    assert not ObjectScopeRegistry.from_scopes((scope,)).is_complete("music")


def test_eating_and_drinking_questions_infer_their_declared_domains() -> None:
    assert DEFAULT_OBJECT_SCOPE_REGISTRY.infer("我喜欢吃什么", "likes") == "food"
    assert DEFAULT_OBJECT_SCOPE_REGISTRY.infer("我喜欢喝什么", "likes") == "drink"
