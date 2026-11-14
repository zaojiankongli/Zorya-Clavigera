# R3 的门禁：两档节奏必须真的不同，而且切换不能静默发生。
#
# companion 是产品默认（day cap 5、冷却 45 分钟、按关系阶段再压）；
# stage 是直播节奏（day cap 60、冷却 5 分钟、不叠乘关系阶段表）。
# 一条 ``SORA_CADENCE`` 决定用哪一档；不认识的值退回 companion——
# 打字错一个字不该把她悄悄切到更快的节奏上。

from __future__ import annotations

import pytest

from sora.application.cadence import (
    COMPANION,
    POLICIES,
    STAGE,
    CadencePolicy,
    policy_from_env,
)
from sora.persona.initiatives import DAILY_INITIATIVE_CAP, daily_cap_for_stage


def test_companion_is_the_product_default() -> None:
    assert COMPANION.daily_cap == DAILY_INITIATIVE_CAP
    assert COMPANION.respects_stage_table is True
    for stage in ("新识", "朋友", "挚友", "默契"):
        assert COMPANION.cap_for_stage(stage) == daily_cap_for_stage(stage)


def test_stage_buys_a_bigger_allowance_and_skips_the_relationship_table() -> None:
    assert STAGE.daily_cap > DAILY_INITIATIVE_CAP
    assert STAGE.respects_stage_table is False
    for stage in ("新识", "朋友", "挚友", "默契"):
        assert STAGE.cap_for_stage(stage) == STAGE.daily_cap


def test_stage_is_still_bounded() -> None:
    """无限制的 stage 会把两档的差别抹掉，也会悄悄带坏陪伴侧的预算承诺。"""

    assert STAGE.daily_cap > 0
    assert STAGE.cooldown_min > 0
    assert STAGE.min_gap_s > 0
    assert STAGE.cooldown_min < COMPANION.cooldown_min
    assert STAGE.min_gap_s < COMPANION.min_gap_s


def test_env_selects_a_policy_and_unknown_values_keep_the_quiet_one() -> None:
    assert policy_from_env({}) is COMPANION
    assert policy_from_env({"SORA_CADENCE": "stage"}) is STAGE
    assert policy_from_env({"SORA_CADENCE": " STAGE "}) is STAGE
    # 打字错误、空值、以及未来才会出现的名字，都退回 companion。
    for raw in ("stagee", "live", "", "  "):
        assert policy_from_env({"SORA_CADENCE": raw}) is COMPANION


def test_the_registry_names_every_policy_once() -> None:
    assert set(POLICIES) == {COMPANION.name, STAGE.name}
    assert POLICIES["companion"] is COMPANION
    assert POLICIES["stage"] is STAGE


@pytest.mark.parametrize(
    "override",
    [
        {"daily_cap": 0},
        {"cooldown_min": 0},
        {"poll_interval_s": 0},
        {"min_gap_s": -1},
        {"name": "  "},
    ],
)
def test_impossible_policies_are_refused_at_construction(override: dict) -> None:
    fields = {
        "name": "test",
        "daily_cap": 5,
        "cooldown_min": 45,
        "poll_interval_s": 1.0,
        "min_gap_s": 90.0,
    }
    fields.update(override)
    with pytest.raises(ValueError):
        CadencePolicy(**fields)
