"""C3-b：一步的成功要变成**待确认**的观察，而被遗忘的东西不能被归档救回来。

审计切片 `docs/compose/spec/c3-reflection-audit-20261004.md` 记下三个口子，这片逐个钉住：

- **O2 两端都没接线**：`set_success_observer` 与 `_observe_success` 在 `core/src`、
  `tests`、`shell` 里都是 0 调用点——一个存在但没人按的按钮不算功能。所以这里既测
  行为（成功→一条候选、失败→零条、重放→仍一条），也测运行时装配的形状。
- **O6 容量归档不看状态**：`invalidated` 行会被改写成 `archived`，而恢复只要求
  当前是 `archived`。修法是把"归档只碰活行"变成结构约束，并钉住那条让 restore
  自动安全的不变量（遗忘会连 archived 一起置 invalidated）。
- **O4/O5 候选与确认没有出口**：走真实 WS，不直接调 handler——上一个因此漏掉的
  缺陷是 `CoreContext.steps` 没赋值，枚举与分支都齐全而命令不可达。

候选一律 `provisional=1`：一句"她完成了某步"是事实，不加标记地喂给模型正是
`reflection.py` 自己写下的担忧——事实变成没人说过的性格论断。
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from starlette.testclient import TestClient

from sora.application.activity import ActivityStore
from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
from sora.application.activity_execution import (
    ActivityStepService,
    LocalCurationExecutor,
    StepCommand,
    StepCoordinator,
)
from sora.cognition.lifecycle import forget_assertion, invalidate_projections
from sora.cognition.reflection import ReflectionStore, RetentionStore
from sora.cognition.sources import _KIND_TABLES
from sora.cognition.step_outcome import make_step_success_observer
from sora.cognition.store import CognitionStore
from sora.ipc import CoreContext, create_ipc_app
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

REPO_ROOT = Path(__file__).resolve().parents[1]
TOKEN = "c3-b-token"
NOW = datetime(2026, 10, 4, 21, 0, tzinfo=UTC)

pytestmark = pytest.mark.asyncio


class StubExecutor(LocalCurationExecutor):
    """Produces a real non-empty draft without a Provider and without the project's own material."""

    kind = "memory_curation"

    async def run(self, *, command, project):  # type: ignore[no-untyped-def]
        return "她把散着的三段笔记整理成了一个可看的版本。"


class FlakyExecutor(StubExecutor):
    def __init__(self, *, fail_times: int = 1) -> None:
        super().__init__()
        self.remaining = fail_times

    async def run(self, *, command, project):  # type: ignore[no-untyped-def]
        if self.remaining > 0:
            self.remaining -= 1
            raise RuntimeError("transient failure")
        return await super().run(command=command, project=project)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "c3b.db")
    applied = await apply_migrations(eng)
    assert "0035_reflection_provisional" in applied
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


async def _status(engine, reflection_id: str) -> str:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT status FROM reflections WHERE reflection_id = :id"),
                {"id": reflection_id},
            )
        ).first()
    return "" if row is None else str(row[0])


async def _wired_service(engine, clock, reflection):
    """The step service exactly as the runtime builds it, observer included."""

    activity = ActivityStore(engine)
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id="c3b",
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=BudgetLimits(request_count=50, input_tokens=90_000, output_tokens=20_000),
        coordinator=StepCoordinator(),
    )
    service.set_success_observer(make_step_success_observer(engine, reflection))
    return activity, service


def _command(
    project, key: str, *, actor: str = "user", input_refs: tuple[dict, ...] = ()
) -> StepCommand:  # type: ignore[no-untyped-def]
    return StepCommand(
        project_id=str(project["project_id"]),
        activity_kind="memory_curation",
        actor=actor,
        trigger="manual",
        idempotency_key=key,
        expected_project_revision=int(project["revision"]),
        input_refs=input_refs,
    )


# --- 观察者的接线 -------------------------------------------------------------


async def test_step_success_creates_exactly_one_provisional_candidate(engine, clock) -> None:
    reflection = ReflectionStore(engine)
    activity, service = await _wired_service(engine, clock, reflection)
    project = await activity.create_story(title="她的片段集", owner="shared")
    service.register_executor(StubExecutor())
    snapshot = await service.execute(_command(project, "k1"))
    assert snapshot.phase == "succeeded", snapshot.reason_code

    candidates = await reflection.list_provisional()
    assert len(candidates) == 1
    assert candidates[0]["kind"] == "step_outcome"
    # 候选没有悄悄进入权威读面：默认 list_active() 看不到它。
    assert await reflection.list_active() == []
    assert len(await reflection.list_active(include_provisional=True)) == 1


async def test_candidate_cites_the_artifact_even_when_the_declared_source_is_bogus(
    engine, clock
) -> None:
    """观察只踩在"必定存在的产物"上：步边界只检查 source_id 非空、不检查它是不是行。

    `life-project.e2e.mjs` 正是用了一个不存在于 `evidence_events` 的来源字符串跑通了一步，
    所以把来源列当证据来引用会让评审面静默空掉（发现 F-4）。产物行是 INV-05 保证写进去的，
    它才是这条观察的落点。
    """

    reflection = ReflectionStore(engine)
    activity, service = await _wired_service(engine, clock, reflection)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的片段集", owner="companion")
    service.register_executor(StubExecutor())
    snapshot = await service.execute(
        _command(
            project,
            "bogus-source",
            actor="companion",
            input_refs=({"source_id": "evidence:not-a-real-row"},),
        )
    )
    assert snapshot.phase == "succeeded", snapshot.reason_code

    refs = (await reflection.list_provisional())[0]["evidence"]
    assert refs == [f"project_artifact:{snapshot.completed_artifact_id}"]
    # 引用种类不能跑在注册表前面：每个 kind 都要是 validate_refs 认得的表。
    assert all(ref.split(":", 1)[0] in _KIND_TABLES for ref in refs)
    # 关掉来源列，仍然只有这一条候选（没有第二条来自重试）。
    assert len(await reflection.list_provisional()) == 1


async def test_replayed_success_does_not_add_a_second_candidate(engine, clock) -> None:
    """同一把幂等键重放返回原有成功，不该再产一次观察。"""

    reflection = ReflectionStore(engine)
    activity, service = await _wired_service(engine, clock, reflection)
    project = await activity.create_story(title="她的片段集", owner="shared")
    service.register_executor(StubExecutor())
    first = await service.execute(_command(project, "replay-once"))
    assert first.phase == "succeeded"

    replay = await service.execute(_command(project, "replay-once"))
    assert replay.phase == "succeeded"
    assert replay.completed_artifact_id == first.completed_artifact_id
    assert len(await reflection.list_provisional()) == 1


async def test_failed_step_produces_no_candidate(engine, clock) -> None:
    reflection = ReflectionStore(engine)
    activity, service = await _wired_service(engine, clock, reflection)
    project = await activity.create_story(title="她的片段集", owner="shared")
    service.register_executor(FlakyExecutor(fail_times=99))
    snapshot = await service.execute(_command(project, "always-fails"))
    assert snapshot.phase == "failed"
    assert await reflection.list_provisional() == []


async def test_a_broken_observer_must_not_fail_a_succeeded_step(engine, clock) -> None:
    """兜底路径自己不能坏：这里曾引用未导入的 `logging`（ruff F821）。"""

    reflection = ReflectionStore(engine)
    activity, service = await _wired_service(engine, clock, reflection)

    async def explode(snapshot) -> None:  # type: ignore[no-untyped-def]
        raise RuntimeError("observer is broken")

    service.set_success_observer(explode)
    project = await activity.create_story(title="片段集", owner="shared")
    service.register_executor(StubExecutor())
    snapshot = await service.execute(_command(project, "broken-observer"))
    assert snapshot.phase == "succeeded"


async def test_runtime_assembly_attaches_the_observer() -> None:
    """装配形状钉：观察者必须在 `app.py` 的装配里挂上，否则只有测试能触发它。

    与 `tests/test_life_loop.py:196` 对心跳门的做法一致——能力进到运行时才算存在。
    """

    source = (REPO_ROOT / "core" / "src" / "sora" / "app.py").read_text(encoding="utf-8")
    assert "set_success_observer(" in source
    assert "make_step_success_observer(" in source


# --- 归档、恢复与确认的口 ------------------------------------------------------


async def _reflection_on_new_assertion(
    engine, reflection, cog, *, predicate, obj
) -> tuple[str, str]:
    evidence = await cog.append_evidence(content=f"我叫{obj}", source="c3b")
    assertion = await cog.upsert_assertion(
        subject="user", predicate=predicate, object=obj, source_evidence_id=evidence
    )
    created = await reflection.add_reflection(
        kind="insight", text_content=f"关于{obj}的观察", evidence=[f"assertion:{assertion.id}"]
    )
    return str(assertion.id), str(created["reflection_id"])


async def test_capacity_archive_only_touches_live_reflections(engine) -> None:
    """被遗忘的行留在 invalidated：归档把它改写成 archived 就等于发了一张复活的门票。"""

    reflection = ReflectionStore(engine)
    retention = RetentionStore(engine)
    cog = CognitionStore(engine)
    await retention.ensure_defaults()
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE retention_policies SET max_rows = 1 WHERE name = 'reflections'")
        )

    doomed_assertion, doomed_id = await _reflection_on_new_assertion(
        engine, reflection, cog, predicate="name", obj="阿策"
    )
    _a, kept_1 = await _reflection_on_new_assertion(
        engine, reflection, cog, predicate="home", obj="成都"
    )
    _a, kept_2 = await _reflection_on_new_assertion(
        engine, reflection, cog, predicate="job", obj="编辑"
    )
    assert await forget_assertion(engine, doomed_assertion, "c3b-forget") is True

    actions = await retention.apply_retention()
    assert any(a["policy"] == "reflections" and a["count"] == 1 for a in actions)
    # 两条活行里归档一条（哪条取决于 created_at，本机时钟精度不足以区分同毫秒的行，
    # 所以这里不指认具体是哪一条）；被遗忘的那条状态没被挪动，也不在可恢复清单里。
    assert await _status(engine, doomed_id) == "invalidated"
    archived_ids = [r["reflection_id"] for r in await retention.archived()]
    assert len(archived_ids) == 1
    assert set(archived_ids) <= {kept_1, kept_2}
    assert doomed_id not in archived_ids


async def test_forgetting_evidence_invalidates_even_an_archived_reflection(engine) -> None:
    """这条不变量让 restore 不需要第二道闸：归档行被遗忘后不再是 archived。"""

    reflection = ReflectionStore(engine)
    retention = RetentionStore(engine)
    cog = CognitionStore(engine)
    await retention.ensure_defaults()
    assertion_id, rid = await _reflection_on_new_assertion(
        engine, reflection, cog, predicate="name", obj="阿策"
    )
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE retention_policies SET max_rows = 0 WHERE name = 'reflections'")
        )
    assert any(a["count"] == 1 for a in await retention.apply_retention())
    assert await _status(engine, rid) == "archived"

    assert await forget_assertion(engine, assertion_id, "c3b-forget") is True
    assert await _status(engine, rid) == "invalidated"
    assert await retention.restore_archived(reflection_id=rid) is None
    assert await reflection.list_active() == []


async def test_promote_makes_a_candidate_authoritative(engine) -> None:
    reflection = ReflectionStore(engine)
    cog = CognitionStore(engine)
    evidence = await cog.append_evidence(content="她每周去一次图书馆", source="c3b")
    created = await reflection.add_reflection(
        kind="pattern",
        text_content="她好像每周去一次图书馆",
        evidence=[f"evidence:{evidence}"],
        provisional=True,
    )
    assert await reflection.list_active() == []

    promoted = await reflection.promote(reflection_id=created["reflection_id"])
    assert promoted == {"reflection_id": created["reflection_id"], "provisional": False}
    assert [r["reflection_id"] for r in await reflection.list_active()] == [
        created["reflection_id"]
    ]
    assert await reflection.list_provisional() == []
    # 二次确认不是第二个事件：已经是权威行的 promote 报"没发生"。
    assert await reflection.promote(reflection_id=created["reflection_id"]) is None


async def test_promote_refuses_a_candidate_whose_evidence_was_forgotten(engine) -> None:
    reflection = ReflectionStore(engine)
    cog = CognitionStore(engine)
    assertion_id, rid = await _reflection_on_new_assertion(
        engine, reflection, cog, predicate="name", obj="阿策"
    )
    await reflection.promote(reflection_id=rid)  # 权威行，稍后证明它会被关掉
    assert await forget_assertion(engine, assertion_id, "c3b-forget") is True
    assert await reflection.list_active() == []
    assert await reflection.promote(reflection_id=rid) is None


async def test_candidate_closing_follows_the_artifact_it_cites(engine, clock) -> None:
    """新引用种类必须被传播扫描认得：关掉产物，候选一并关掉，不留一份"她还记得"。

    审计里"逐口审计"的具体化——注册表声明了 `project_artifact`，这里证明关闭动作
    真的走到引用它的反思行上，而不是只有映射表好看。
    """

    reflection = ReflectionStore(engine)
    activity, service = await _wired_service(engine, clock, reflection)
    project = await activity.create_story(title="她的片段集", owner="shared")
    service.register_executor(StubExecutor())
    snapshot = await service.execute(_command(project, "close-artifact"))
    assert snapshot.phase == "succeeded"
    artifact_id = str(snapshot.completed_artifact_id)
    candidates = await reflection.list_provisional()
    assert f"project_artifact:{artifact_id}" in candidates[0]["evidence"]

    async with engine.begin() as conn:
        await invalidate_projections(conn, {artifact_id}, "c3b-forget", NOW.isoformat())

    assert await _status(engine, candidates[0]["reflection_id"]) == "invalidated"
    assert await reflection.list_provisional() == []
    assert await reflection.promote(reflection_id=candidates[0]["reflection_id"]) is None


# --- IPC 出口 ---------------------------------------------------------------


def _ctx(engine, reflection) -> CoreContext:
    async def health() -> bool:
        return True

    return CoreContext(
        token=TOKEN,
        data_dir=str(Path(engine.url.database or ".")),
        health_fn=health,
        reflection=reflection,
    )


def _call(client: TestClient, type_: str, payload: dict) -> dict:
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {
                "v": 1,
                "id": str(uuid4()),
                "revision": 0,
                "type": "auth",
                "payload": {"token": TOKEN},
            }
        )
        assert ws.receive_json()["type"] == "hello.ack"
        ws.send_json(
            {"v": 1, "id": str(uuid4()), "revision": 0, "type": type_, "payload": payload}
        )
        return ws.receive_json()


async def test_candidates_and_promote_are_reachable_over_ipc(engine) -> None:
    """命令必须在真实传输上可达：枚举齐、分支在，而 ctx 没赋值时一样不可达。"""

    reflection = ReflectionStore(engine)
    cog = CognitionStore(engine)
    evidence = await cog.append_evidence(content="她喜欢在深夜写东西", source="c3b")
    created = await reflection.add_reflection(
        kind="pattern",
        text_content="她喜欢在深夜写东西",
        evidence=[f"evidence:{evidence}"],
        provisional=True,
    )
    client = TestClient(create_ipc_app(_ctx(engine, reflection)))

    listed = _call(client, "reflection.candidates", {})
    # 应答类型必须是命令名：壳的 send() 拿 expect 对着它比，回事件名会被判"类型不匹配"。
    assert listed["type"] == "reflection.candidates", listed
    candidates = listed["payload"]["candidates"]
    assert [c["reflection_id"] for c in candidates] == [created["reflection_id"]]

    promoted = _call(
        client,
        "reflection.promote",
        {"reflection_id": created["reflection_id"]},
    )
    assert promoted["type"] == "reflection.promote", promoted
    assert promoted["payload"]["promoted"]["reflection_id"] == created["reflection_id"]
    assert [r["reflection_id"] for r in promoted["payload"]["reflections"]] == [
        created["reflection_id"]
    ]

    unknown = _call(client, "reflection.promote", {"reflection_id": "no-such-row"})
    assert unknown["type"] == "error", unknown


async def test_ipc_answers_unavailable_without_a_reflection_store(engine) -> None:
    client = TestClient(create_ipc_app(_ctx(engine, None)))
    for command in ("reflection.candidates", "reflection.promote"):
        answer = _call(client, command, {"reflection_id": "x"})
        assert answer["type"] == "error" or answer.get("error"), answer
