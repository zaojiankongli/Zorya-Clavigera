"""步边界的来源门：cited evidence 必须真的在，且不能已被遗忘（审计发现 F-4）。

此前 `normalize()` 只要求 `input_refs[].source_id` 非空，于是任意字符串都能让
companion 的一步成立：产物落库、项目版本 +1、预算结算，全链都在，唯独它宣称的
"依据"不存在。更糟的是这条产物又是反思候选引用的对象——两层论断踩在同一根空柱上。
`life-project.e2e.mjs` 正是用 `"evidence:e2e-opening-request"` 跑通了这一步。

两处校验，各有各的的理由：

- **派发前**：不存在或已遗忘就直接拒，不留下 attempt、不花钱——被拒的请求不该有成本。
- **提交前**：活儿跑完时来源可能刚被忘掉。授权（同意、撤销、取消）已经在同一个位置
  重验，来源不重验就是留一个洞：用户删掉的依据会被她刚完成的一步悄悄重新引用。
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.activity import ActivityStore
from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
from sora.application.activity_execution import (
    ActivityStepService,
    LocalCurationExecutor,
    StepCommand,
    StepCoordinator,
    StepError,
)
from sora.cognition.lifecycle import forget_assertion
from sora.cognition.store import CognitionStore
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

pytestmark = pytest.mark.asyncio
NOW = datetime(2026, 10, 4, 23, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "gate.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


class ForgetDuringRun(LocalCurationExecutor):
    """Cites a source at dispatch, then the person forgets it before the commit.

    Not a mock of a race -- it drives the real forget path (assertion + evidence
    tombstone) between the two moments the step actually spans.
    """

    kind = "memory_curation"

    def __init__(self, engine, assertion_id: str) -> None:
        super().__init__()
        self._engine = engine
        self._assertion_id = assertion_id

    async def run(self, *, command, project):  # type: ignore[no-untyped-def]
        await forget_assertion(self._engine, self._assertion_id, "mid-run")
        return "她写完了，但依据已经不在。"


def _service(engine, clock) -> tuple[ActivityStore, ActivityStepService]:
    activity = ActivityStore(engine)
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id="gate",
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=BudgetLimits(request_count=50, input_tokens=90_000, output_tokens=20_000),
        coordinator=StepCoordinator(),
    )
    return activity, service


async def _companion_project(activity: ActivityStore, cognition: CognitionStore):
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的桌边短篇", owner="companion")
    evidence = await cognition.append_evidence(content="她想写完那篇短篇的开头", source="user")
    return project, evidence


# --- 派发前 -------------------------------------------------------------------


async def test_a_fake_source_is_refused_before_anything_is_paid_for(
    engine, clock
) -> None:
    activity, service = _service(engine, clock)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的桌边短篇", owner="companion")
    service.register_executor(LocalCurationExecutor())

    with pytest.raises(StepError) as raised:
        await service.execute(
            StepCommand(
                project_id=str(project["project_id"]),
                activity_kind="memory_curation",
                actor="companion",
                trigger="manual",
                idempotency_key="fake-source",
                expected_project_revision=int(project["revision"]),
                input_refs=({"source_id": "evidence:e2e-opening-request"},),
            )
        )
    assert raised.value.code == "source_invalidated", raised.value.code
    async with engine.connect() as conn:
        # 被拒的请求不该留下成本，也不该留下在途尝试。
        attempts = (
            await conn.execute(text("SELECT COUNT(*) FROM activity_attempts"))
        ).scalar_one()
        spend = (
            await conn.execute(text("SELECT COUNT(*) FROM activity_budget_entries"))
        ).scalar_one()
        steps = (await conn.execute(text("SELECT COUNT(*) FROM activity_steps"))).scalar_one()
    assert attempts == 0 and spend == 0 and steps == 0


async def test_a_real_source_still_completes(engine, clock) -> None:
    activity, service = _service(engine, clock)
    cognition = CognitionStore(engine)
    project, evidence = await _companion_project(activity, cognition)
    service.register_executor(LocalCurationExecutor())
    snapshot = await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind="memory_curation",
            actor="companion",
            trigger="manual",
            idempotency_key="real-source",
            expected_project_revision=int(project["revision"]),
            input_refs=({"source_id": evidence},),
        )
    )
    assert snapshot.phase == "succeeded", snapshot.reason_code
    assert snapshot.completed_artifact_id


async def test_a_user_actor_step_is_not_blocked_by_the_gate(engine, clock) -> None:
    """门只管她说"我做了事"的场合：用户自己的记录不需要引用她的依据。"""

    activity, service = _service(engine, clock)
    project = await activity.create_story(title="我们的故事", owner="shared")
    service.register_executor(LocalCurationExecutor())
    snapshot = await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind="memory_curation",
            actor="user",
            trigger="manual",
            idempotency_key="user-no-refs",
            expected_project_revision=int(project["revision"]),
        )
    )
    assert snapshot.phase == "succeeded", snapshot.reason_code


# --- 提交前 -------------------------------------------------------------------


async def test_a_source_forgotten_mid_run_denies_the_commit(engine, clock) -> None:
    activity, service = _service(engine, clock)
    cognition = CognitionStore(engine)
    project, evidence = await _companion_project(activity, cognition)
    assertion = await cognition.upsert_assertion(
        subject="user", predicate="goal", object="写完短篇", source_evidence_id=evidence
    )
    executor = ForgetDuringRun(engine, assertion.id)
    service.register_executor(executor)

    snapshot = await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind="memory_curation",
            actor="companion",
            trigger="manual",
            idempotency_key="forgotten-mid-run",
            expected_project_revision=int(project["revision"]),
            input_refs=({"source_id": evidence},),
        )
    )
    assert snapshot.phase == "failed", snapshot.reason_code
    assert snapshot.reason_code == "source_invalidated"
    async with engine.connect() as conn:
        # 没有产物：被拒的完成不能留下可被反思引用的"依据"。
        assert (
            await conn.execute(text("SELECT COUNT(*) FROM project_artifacts"))
        ).scalar_one() == 0
        revision = (
            await conn.execute(
                text("SELECT state_revision FROM shared_projects WHERE project_id = :id"),
                {"id": str(project["project_id"])},
            )
        ).scalar_one()
    assert int(revision) == int(project["revision"]), "被拒的提交不该推进项目"
