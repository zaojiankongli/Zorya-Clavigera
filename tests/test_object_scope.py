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
