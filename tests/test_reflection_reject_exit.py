"""C3-c：待确认观察的「驳回」出口及其账本语义。

评审面此前只有「确认」一条路（`c3-step-outcome-review-20261004.md` S4 第 1 条）：
不想要的观察会永远留在待确认清单里。本片钉住驳回的四个边界：

- 驳回把行移进第四个封闭态 ``rejected``，模型读面（``list_active``）与评审面
  （``list_provisional``）都按 ``status='active'`` 过滤，所以一次状态变化同时离开
  两个面；行本身留下，作为"这个人拒绝过什么"的账本。
- 重放不能复活：候选 id 是按产物确定性派生的主键，被驳回的行仍占着那个键，
  恢复扫描重报同一成功时 ``INSERT ... DO NOTHING`` 落空。断言走生产路径
  （观察者重报同一快照），不直接戳 store 方法。
- 驳回只对评审面上的行有意义：权威行的退出走 11.9 的身份回退，未知 id 报
  "没发生"，二次驳回是同一个 no-op（与 promote 对称）。
- 容量归档只数活行，被驳回的行不占 ``reflections`` 策略的上限，也不会被改写成
  ``archived``（否则恢复入口会把它当成"容量归档、可恢复"的东西）。

IPC 走真实 WS：上一个因此漏掉的缺陷是枚举与分支齐全而 ``ctx`` 没赋值，命令不可达。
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
from sora.cognition.reflection import ReflectionStore, RetentionStore
from sora.cognition.step_outcome import make_step_success_observer
from sora.cognition.store import CognitionStore
from sora.ipc import CoreContext, create_ipc_app
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine

TOKEN = "c3-c-token"
NOW = datetime(2026, 10, 5, 12, 0, tzinfo=UTC)

pytestmark = pytest.mark.asyncio

_CANDIDATE_TEXTS = ("第0条观察", "第1条观察", "第2条观察")


class StubExecutor(LocalCurationExecutor):
    kind = "memory_curation"

    async def run(self, *, command, project):  # type: ignore[no-untyped-def]
        return "她把散着的三段笔记整理成了一个可看的版本。"


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "c3c.db")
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
    activity = ActivityStore(engine)
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id="c3c",
        budget=ActivityBudgetStore(engine, clock=clock),
        budget_limits=BudgetLimits(request_count=50, input_tokens=90_000, output_tokens=20_000),
        coordinator=StepCoordinator(),
    )
    service.set_success_observer(make_step_success_observer(engine, reflection))
    return activity, service


# --- 两个读面一起离开 ---------------------------------------------------------


async def test_reject_moves_the_candidate_out_of_every_read_surface(engine) -> None:
    reflection = ReflectionStore(engine)
    cog = CognitionStore(engine)
    evidence = await cog.append_evidence(content="她每周去一次图书馆", source="c3c")
    created = await reflection.add_reflection(
        kind="pattern",
        text_content="她好像每周去一次图书馆",
        evidence=[f"evidence:{evidence}"],
        provisional=True,
    )

    rejected = await reflection.reject(reflection_id=created["reflection_id"])
    assert rejected == {"reflection_id": created["reflection_id"], "status": "rejected"}
    assert await reflection.list_provisional() == []
    # 权威读面在两种口径下都看不到它：默认口径不含 provisional，
    # 连"连候选一起给"的口径也按 status='active' 过滤。
    assert await reflection.list_active() == []
    assert await reflection.list_active(include_provisional=True) == []
    assert await _status(engine, created["reflection_id"]) == "rejected"


async def test_rejected_observation_is_not_resurrected_by_a_replay(engine, clock) -> None:
    """恢复扫描重报同一个成功时，被驳回的候选不得重新出现在评审面。

    候选 id 由产物 id 确定性派生；行还在（status='rejected'），主键冲突落空。
    """

    reflection = ReflectionStore(engine)
    activity, service = await _wired_service(engine, clock, reflection)
    project = await activity.create_story(title="她的片段集", owner="shared")
    service.register_executor(StubExecutor())
    snapshot = await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind="memory_curation",
            actor="user",
            trigger="manual",
            idempotency_key="replay-after-reject",
            expected_project_revision=int(project["revision"]),
        )
    )
    assert snapshot.phase == "succeeded"

    candidates = await reflection.list_provisional()
    assert len(candidates) == 1
    rid = candidates[0]["reflection_id"]
    assert await reflection.reject(reflection_id=rid) is not None

    await make_step_success_observer(engine, reflection)(snapshot)  # 同一成功重报

    assert await reflection.list_provisional() == []
    assert await _status(engine, rid) == "rejected"


async def test_reject_is_a_no_op_outside_the_review_surface(engine) -> None:
    reflection = ReflectionStore(engine)
    cog = CognitionStore(engine)
    evidence = await cog.append_evidence(content="她喜欢深夜写东西", source="c3c")
    ref = [f"evidence:{evidence}"]
    authoritative = await reflection.add_reflection(
        kind="pattern",
        text_content="她喜欢深夜写东西",
        evidence=ref,
        provisional=False,
    )
    aid = authoritative["reflection_id"]
    # 权威行的退出是 11.9 的回退，不是评审面的驳回。
    assert await reflection.reject(reflection_id=aid) is None
    assert await _status(engine, aid) == "active"

    # 未知 id 与二次驳回都是"没发生"，与 promote 的 no-op 语义对称。
    assert await reflection.reject(reflection_id="no-such-row") is None
    candidate = await reflection.add_reflection(
        kind="pattern",
        text_content="另一条",
        evidence=ref,
        provisional=True,
    )
    cid = candidate["reflection_id"]
    assert await reflection.reject(reflection_id=cid) is not None
    assert await reflection.reject(reflection_id=cid) is None
    assert await _status(engine, cid) == "rejected"


async def test_capacity_archival_never_touches_a_rejected_row(engine) -> None:
    reflection = ReflectionStore(engine)
    cog = CognitionStore(engine)
    evidence = await cog.append_evidence(content="三条来源", source="c3c")
    ref = [f"evidence:{evidence}"]
    made = [
        await reflection.add_reflection(
            kind="pattern", text_content=t, evidence=ref, provisional=True
        )
        for t in _CANDIDATE_TEXTS
    ]
    rejected_id = made[0]["reflection_id"]
    assert await reflection.reject(reflection_id=rejected_id) is not None

    retention = RetentionStore(engine)
    await retention.ensure_defaults()
    async with engine.begin() as conn:
        # 带上"当前是默认值 200"的条件再改，改完把门读回来断言：
        # 条件不匹配时生效的是默认上限，整份读数就都是假的（本仓踩过的坑）。
        lowered = await conn.execute(
            text(
                "UPDATE retention_policies SET max_rows = 1 "
                "WHERE name = 'reflections' AND max_rows = 200"
            )
        )
        assert int(lowered.rowcount or 0) == 1
        ceiling = (
            await conn.execute(
                text("SELECT max_rows FROM retention_policies WHERE name = 'reflections'")
            )
        ).scalar_one()
    assert int(ceiling) == 1

    actions = {a["policy"]: a for a in await retention.apply_retention()}
    assert actions["reflections"]["count"] == 1

    statuses = {m["reflection_id"]: await _status(engine, m["reflection_id"]) for m in made}
    assert statuses[rejected_id] == "rejected"  # 不被归档改写，也回不到活行
    assert sorted(statuses.values()).count("archived") == 1
    assert sorted(statuses.values()).count("active") == 1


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


async def test_reject_is_reachable_over_ipc(engine) -> None:
    reflection = ReflectionStore(engine)
    cog = CognitionStore(engine)
    evidence = await cog.append_evidence(content="她喜欢在深夜写东西", source="c3c")
    created = await reflection.add_reflection(
        kind="pattern",
        text_content="她喜欢在深夜写东西",
        evidence=[f"evidence:{evidence}"],
        provisional=True,
    )
    client = TestClient(create_ipc_app(_ctx(engine, reflection)))

    rejected = _call(client, "reflection.reject", {"reflection_id": created["reflection_id"]})
    assert rejected["type"] == "reflection.reject", rejected
    assert rejected["payload"]["rejected"] == {
        "reflection_id": created["reflection_id"],
        "status": "rejected",
    }
    # 应答里的权威清单不再含被驳回的行。
    assert rejected["payload"]["reflections"] == []

    queue = _call(client, "reflection.candidates", {})
    assert queue["payload"]["candidates"] == []

    unknown = _call(client, "reflection.reject", {"reflection_id": "no-such-row"})
    assert unknown["type"] == "error", unknown


async def test_ipc_answers_unavailable_without_a_reflection_store(engine) -> None:
    client = TestClient(create_ipc_app(_ctx(engine, None)))
    reply = _call(client, "reflection.reject", {"reflection_id": "x"})
    assert reply["type"] == "error"
    assert "unavailable" in str(reply["payload"])
