"""规格 §3.1：她自己的活动与产物要区分虚拟叙事与真正完成的阅读／创作／检索。"""

from __future__ import annotations

import pytest

from sora.application.activity_modes import UnknownActivityModeError, mode_for


def test_a_resting_step_is_virtual_and_a_joint_project_step_is_not() -> None:
    """休息声明「不产出」，就不能算成共同项目里的一份贡献。"""

    assert mode_for("story", produces_nothing=True) == "virtual"
    assert mode_for("story", project_owner="shared", produces_nothing=True) == "virtual"
    assert mode_for("story", project_owner="shared") == "shared"
    assert mode_for("story") == "cognitive"


def test_virtual_is_judged_before_the_shared_owner() -> None:
    """顺序是判据的一部分：先认「没产出」，才轮到「谁的项目」。"""

    resting_in_joint = mode_for(
        "story", project_owner="shared", produces_nothing=True
    )
    assert resting_in_joint == "virtual"


def test_an_undeclared_kind_is_refused_instead_of_guessed() -> None:
    with pytest.raises(UnknownActivityModeError):
        mode_for("a_kind_nobody_registered")
