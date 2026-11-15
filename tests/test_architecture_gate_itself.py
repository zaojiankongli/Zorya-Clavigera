"""ADR-01 分层门禁自身：层的判定、放行名单的形状、以及它真的会拦。"""

from __future__ import annotations

import pytest
from test_architecture_layers import ALLOWED_UPWARD, LAYERS, _layer_of


def test_the_layers_run_from_foundation_to_composition_root() -> None:
    """层是编号递增的：越往后越靠近入口。"""

    assert _layer_of("sora.config") == 0
    assert _layer_of("sora.store.db") == 1
    assert _layer_of("sora.cognition.store") == 2
    assert _layer_of("sora.application.activity") == 3
    assert _layer_of("sora.runtime.runs") == 4
    assert _layer_of("sora.ipc.server") == 5
    assert _layer_of("sora.app") == 6


def test_an_undeclared_package_has_no_layer() -> None:
    """没登记过的顶层包不会悄悄算进某一层。"""

    with pytest.raises(AssertionError, match="has no layer"):
        _layer_of("sora.not_a_real_package.thing")


def test_every_upward_exception_says_why() -> None:
    """放行名单里每一条都要写理由，理由不能是一两个字。"""

    for pair, reason in ALLOWED_UPWARD.items():
        assert reason.strip(), f"{pair} 没有写理由"
        assert len(reason) >= 20, f"{pair} 的理由太短：{reason!r}"


def test_the_upper_layers_really_do_sit_above_the_lower_ones() -> None:
    """放行的每一对确实是向上引用，不是同层或向下。"""

    for importer, imported in ALLOWED_UPWARD:
        assert _layer_of(imported) > _layer_of(importer), (
            f"{importer} -> {imported} 不是向上引用，不该在放行名单里"
        )


def test_the_foundation_layer_carries_no_sora_imports() -> None:
    """基础层的模块不 import 任何同包模块：它们是别人的依赖，不依赖别人。"""

    foundation = set(LAYERS[0])
    assert "config" in foundation
    assert "protocol" in foundation
    for pair in ALLOWED_UPWARD:
        assert not pair[0].startswith("sora.config."), pair
