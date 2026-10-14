"""§16/§17 验收审计：把十条验收从「有覆盖」升级为可核对的钉。

§16 首版五条里机器可核对的一半，写成运行时常量/schema 钉：需求五种
在八信号词表内、Goal 两型可达、四种 Activity mode、项目表存在、
Agenda 视图与作息状态可达。§17 五条的验收各有专用测试文件（docstring
点名条款），这里钉的是「那份文件还在、还点名该条款」——防静默删除，
不重复实现断言。

诚实缺口（本审计不做的，见 spec goals-life-acceptance-audit-20261014.md）：
- H1 类真人验收（§17-2 的「两周」由测试造时，不是真实等待）；
- F1/F2 外部条件项（路线图 §11.5 状态快照里仍开放）；
- §16-4 是能力级覆盖（表+机制在），不是预置两个具体项目实例。
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.activity_modes import ACTIVITY_MODES
from sora.application.life import GOAL_TYPES
from sora.presence.needs_vocab import NEED_IDS
from sora.store import apply_migrations, create_engine, dispose_engine

TESTS_DIR = Path(__file__).resolve().parent

# §16-1 原文点名的五种（goals-life-v1.md §16 第一条）。
SECTION_16_NEEDS_FIVE = ("curiosity", "connection", "rest", "competence", "order")
# §16-2 原文点名的 Goal 两型（Action 是 goal_steps 行，不是 goal kind）。
SECTION_16_GOAL_KINDS_TWO = ("project", "activity")
# §16-3 原文点名的四种 Activity mode。
SECTION_16_MODES_FOUR = ("virtual", "cognitive", "tool_backed", "shared")


@pytest_asyncio.fixture()
async def engine(tmp_path: Path):
    engine_ = await create_engine(tmp_path / "audit.db")
    applied = await apply_migrations(engine_)
    assert "0049_project_disagreements" in applied
    try:
        yield engine_
    finally:
        await dispose_engine(engine_)


def _source(name: str) -> str:
    return (TESTS_DIR / name).read_text(encoding="utf-8")


# ---- §16：机器可核对的一半 -------------------------------------------------


def test_section_16_needs_five_live_inside_the_eight_signal_vocabulary() -> None:
    """§16-1：五种 Need ⊆ §2 八信号词表（扩展不删词）。"""
    known = set(NEED_IDS)
    missing = [need for need in SECTION_16_NEEDS_FIVE if need not in known]
    assert not missing, f"§16 names needs the vocabulary dropped: {missing}"


@pytest.mark.asyncio
async def test_section_16_goal_kinds_cover_project_and_activity(engine) -> None:
    """§16-2：Goal 两型可达；Action 是 goal_steps 行（表在即覆盖）。"""
    kinds = set(GOAL_TYPES)
    assert set(SECTION_16_GOAL_KINDS_TWO) <= kinds
    async with engine.connect() as conn:
        rows = await conn.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
        tables = {row[0] for row in rows}
    assert "goal_steps" in tables, "§16-2: Action rows live in goal_steps"


def test_section_16_lists_exactly_the_four_activity_modes() -> None:
    """§16-3：Activity mode 闭集就是四种，无第五种混入。"""
    assert set(ACTIVITY_MODES) == set(SECTION_16_MODES_FOUR)


@pytest.mark.asyncio
async def test_section_16_projects_are_reachable_in_a_fresh_schema(engine) -> None:
    """§16-4：personal/shared 两种 project 的机制都在（能力级覆盖）。

    shared project 走 shared_projects 表；personal project 走
    create_goal(kind="project", owner="companion")——kind 词表含
    project 即机制可达，本审计不预置具体项目实例（诚实缺口见模块
    docstring）。
    """
    assert "project" in set(GOAL_TYPES)
    async with engine.connect() as conn:
        rows = await conn.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
        tables = {row[0] for row in rows}
    assert "shared_projects" in tables


def test_section_16_agenda_view_and_life_rhythm_are_reachable() -> None:
    """§16-5：Agenda 视图方法在（§7 切片的读面承重）。

    诚实说明：「休眠恢复」没有可钉的专词——作息状态机与 life.status
    是两个概念（探察误记教训），这里只钉 Agenda 视图本身。
    """
    from sora.presence.agenda import AgendaStore

    assert callable(getattr(AgendaStore, "view", None))


# ---- §17：引用钉（专用测试文件仍点名该条款） ------------------------------


def test_section_17_criterion_1_is_still_pinned_by_its_suite() -> None:
    """§17-1：没有执行工具不能增加阅读进度。"""
    src = _source("test_reading_progress.py")
    assert "§17" in src and "criterion 1" in src
    assert "def test_" in src


def test_section_17_criterion_2_is_still_pinned_by_its_suite() -> None:
    """§17-2：用户离开两周，共同项目停在 waiting（测试造时，非真实两周）。"""
    src = _source("test_waiting_vs_stalled.py")
    assert "§17" in src and "criterion 2" in src
    assert "def test_" in src


def test_section_17_criterion_3_is_still_pinned_by_its_suite() -> None:
    """§17-3：暂停自己的项目，再恢复原步骤（terminal guard 的 pause 专节）。"""
    src = _source("test_goal_status_terminal_guard.py")
    assert "criterion 3" in src
    assert "def test_" in src


def test_section_17_criterion_4_is_still_pinned_by_its_suite() -> None:
    """§17-4：低 connection 只增加互动候选，不责备（care_offer 双闸）。

    「不产生责备」是结构性的：needs 只产候选不产文本责备，所以没有
    「责备」字面可钉；这里钉的是产生候选的那道闸还被测试盯着。
    """
    signals = _source("test_needs_signals.py")
    assert "care_offer" in signals and "connection" in signals
    assert "def test_" in signals


def test_section_17_criterion_5_is_still_pinned_by_its_suite() -> None:
    """§17-5：失败记录原因，不伪装成功（结局与重试两路各有钉）。"""
    outcome = _source("test_activity_outcome.py")
    retry = _source("test_retry_adaptation.py")
    assert "§17" in outcome and "faking success" in outcome
    assert "§17" in retry and "criterion 5" in retry
