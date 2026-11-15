"""规格 §4.2：工具与模型只提供能力，项目进度由应用保存。"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CORE = REPO / "core" / "src" / "sora"


def _py_files():
    for path in CORE.rglob("*.py"):
        relative = str(path.relative_to(CORE)).replace("\\", "/")
        if "evaluation" in relative:
            continue
        yield relative, path.read_text(encoding="utf-8")


def test_only_the_application_layer_writes_project_progress() -> None:
    """写项目进度的地方必须都在应用层（application/），不在能力层或端口层。"""

    offenders = [
        relative
        for relative, text in _py_files()
        if re.search(r"UPDATE shared_projects\b", text)
        and not relative.startswith("application/")
    ]
    # cognition/lifecycle.py 与 runtime/runs.py 是既有例外：遗忘时把项目标记失效、
    # 回合收尾时写 current_version。两处都写在这一条下面，改动时会被看见。
    assert set(offenders) <= {"cognition/lifecycle.py", "runtime/runs.py"}, (
        f"项目进度被应用层以外的地方写了：{sorted(offenders)}"
    )


def test_the_tool_layer_cannot_write_a_project() -> None:
    """工具层不该有写项目的入口：模型不能通过工具直接改项目状态。"""

    tools = (CORE / "capability" / "tools.py").read_text(encoding="utf-8")
    for word in ("shared_projects", "project_append", "project_artifact"):
        assert word not in tools, f"工具层出现了写项目的入口：{word}"


def test_project_progress_is_a_revisioned_row() -> None:
    """项目状态是库里带版本的行，不是内存里的对象。

    版本号要么按读到的值写回（`state_revision = :revision`，插入新版本、
    新决策、新分歧都走这条），要么由状态翻转单条自增（`set_status`）。
    两种写法都在同一个库里，重启之后读得回来。
    """

    activity = (CORE / "application" / "activity.py").read_text(encoding="utf-8")
    assert "state_revision = :revision" in activity
    assert "state_revision = state_revision + 1" in activity
    assert "WHERE project_id = :id" in activity
