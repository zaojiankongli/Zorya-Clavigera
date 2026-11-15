"""规格 §4.1：首批活动保持少而完整；「没有执行器」这件事要报得出来。"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest_asyncio

from sora.application.activity import ActivityStore
from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
from sora.application.activity_execution import (
    LOCAL_CURATION_KIND,
    ActivityStepService,
)
from sora.application.activity_model_step import READING_KIND, STORY_KIND
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

BASE = datetime(2026, 11, 15, 6, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "executors.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


def _service(engine) -> ActivityStepService:
    return ActivityStepService(
        engine,
        activity=ActivityStore(engine),
        clock=FakeClock(BASE),
        runtime_instance_id="executor-probe",
        budget=ActivityBudgetStore(engine, clock=FakeClock(BASE)),
        budget_limits=BudgetLimits(request_count=10, input_tokens=1000, output_tokens=1000),
    )


async def test_the_three_first_batch_kinds_are_declared(engine) -> None:
    """首批三种活动：读材料、写故事、整理记忆。"""

    assert {LOCAL_CURATION_KIND, READING_KIND, STORY_KIND} == {
        "memory_curation",
        "reading",
        "story",
    }


async def test_without_a_provider_only_the_local_kind_can_run(engine) -> None:
    """零 Provider：只有不需要模型的整理能跑，别的种类不是「选择」而是不存在。"""

    service = _service(engine)
    assert service.available_kinds() == (LOCAL_CURATION_KIND,)
    assert STORY_KIND not in service.available_kinds()
    assert READING_KIND not in service.available_kinds()


def test_the_assembly_registers_model_executors_only_with_a_provider() -> None:
    """装配层的零 Provider 规则：没有配置聊天模型就不注册要联网的执行器。"""

    app_source = (
        Path(__file__).resolve().parents[1] / "core" / "src" / "sora" / "app.py"
    ).read_text(encoding="utf-8")
    gate = app_source.index('if provider_status["chat"] == "configured":')
    registration = app_source.index("steps.register_executor(")
    assert gate < registration, "执行器在没有 Provider 时也被注册了"
    window = app_source[gate:registration]
    assert "STORY_KIND" in window and "READING_KIND" in window


async def test_registering_an_executor_widens_the_available_set(engine) -> None:
    """注册进来的种类才成为可选项：读数跟着注册表走，不跟着偏好走。"""

    from sora.application.activity_model_step import ModelStepExecutor

    service = _service(engine)

    class _Model:
        profile_id = "stub"

    service.register_executor(
        ModelStepExecutor(kind=STORY_KIND, model=_Model(), policy=None)  # type: ignore[arg-type]
    )
    assert STORY_KIND in service.available_kinds()
    assert READING_KIND not in service.available_kinds()
