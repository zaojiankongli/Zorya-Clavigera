"""§10 disagreements：分歧与决策分家，「不替用户决定」有了落点。

探察读数（2026-10-14 循环第 7 刀前）：§10 字段块九项里 decisions 与
unresolved_questions 都有表（project_decisions 0026 / project_questions
0007+0026），唯独 disagreements 零实现——「需要用户选择时进入 waiting，
不替用户决定」没有承载物，分歧只能被压进 open_question 或者干脆丢失。

两个机制：
1. 分歧与决策分家——decision 是已做出的选择，disagreement 是仍站着的
   立场；settle 后分歧行保留（status='settled' 仍可见），因为立场本身
   是项目历史的一部分（dataclass docstring 陈述的设计意图）。
2. settle 用单条带 `AND status = 'open'` 守卫的 UPDATE——与 goal 写路径
   的双层守卫不同，这里拒绝本身就是 `False` 返回值，IPC 层在展示 state
   事件前把 False 转成 error（§13 owner-gate 教训的镜像：没有会被吞掉
   的 entry 异常）。
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text
from starlette.testclient import TestClient

from sora.application.activity import ActivityStore
from sora.application.shared_project import DISAGREEMENT_STATUSES
from sora.ipc import CoreContext, create_ipc_app
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "disagreements.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def activity(engine):
    return ActivityStore(engine)


@pytest_asyncio.fixture
async def project_id(activity: ActivityStore) -> str:
    project = await activity.create_story(title="路线之争", shared_goal="定下主线")
    return project["project_id"]


def test_the_status_vocabulary_is_section_10s_three_states() -> None:
    # 分歧只有三种下场：站着（open）、收敛（settled）、被遗忘（invalidated）。
    # 没有 "proposed" 半死态——分歧要么站着要么不站。
    assert DISAGREEMENT_STATUSES == {"open", "settled", "invalidated"}


@pytest.mark.asyncio
async def test_a_disagreement_is_recorded_and_shows_up_in_the_project(
    activity: ActivityStore, project_id: str
) -> None:
    created = await activity.add_disagreement(
        project_id,
        topic="主线走悬疑还是日常",
        position="日常更贴合用户的阅读习惯",
        actor="companion",
    )
    assert created["status"] == "open"
    assert created["actor"] == "companion"

    project = await activity.get_project(project_id)
    assert project is not None
    disagreements = project["disagreements"]
    assert len(disagreements) == 1
    assert disagreements[0]["topic"] == "主线走悬疑还是日常"
    assert disagreements[0]["position"] == "日常更贴合用户的阅读习惯"
    assert disagreements[0]["status"] == "open"


@pytest.mark.asyncio
async def test_topic_and_position_are_both_required(
    activity: ActivityStore, project_id: str
) -> None:
    with pytest.raises(ValueError, match="topic and position are required"):
        await activity.add_disagreement(project_id, topic="  ", position="立场")
    with pytest.raises(ValueError, match="topic and position are required"):
        await activity.add_disagreement(project_id, topic="主题", position="")
    async with activity._engine.connect() as conn:  # noqa: SLF001 - 存储测试直查行数
        count = (
            await conn.execute(
                text("SELECT COUNT(*) FROM project_disagreements WHERE project_id = :id"),
                {"id": project_id},
            )
        ).scalar_one()
    assert count == 0


@pytest.mark.asyncio
async def test_invalid_actor_is_refused(
    activity: ActivityStore, project_id: str
) -> None:
    with pytest.raises(ValueError, match="invalid project actor"):
        await activity.add_disagreement(
            project_id, topic="主线", position="走悬疑", actor="ghost"
        )


@pytest.mark.asyncio
async def test_missing_project_is_refused(activity: ActivityStore) -> None:
    with pytest.raises(ValueError, match="project not found"):
        await activity.add_disagreement(
            "no-such-project", topic="主线", position="走悬疑"
        )


@pytest.mark.asyncio
async def test_multiple_disagreements_coexist(
    activity: ActivityStore, project_id: str
) -> None:
    await activity.add_disagreement(project_id, topic="主线", position="悬疑")
    await activity.add_disagreement(project_id, topic="篇幅", position="短篇")
    project = await activity.get_project(project_id)
    assert project is not None
    topics = {item["topic"] for item in project["disagreements"]}
    # 同一秒创建的两行 created_at 相同，并列顺序不由 SQLite 保证——只断言集合。
    assert topics == {"主线", "篇幅"}


@pytest.mark.asyncio
async def test_settling_keeps_the_row_visible_as_history(
    activity: ActivityStore, project_id: str
) -> None:
    created = await activity.add_disagreement(project_id, topic="主线", position="悬疑")
    settled = await activity.settle_disagreement(
        project_id, created["disagreement_id"], actor="user"
    )
    assert settled is True

    project = await activity.get_project(project_id)
    assert project is not None
    disagreements = project["disagreements"]
    # settle 不是删除：立场是项目历史的一部分，只是不再是站着的分歧。
    assert len(disagreements) == 1
    assert disagreements[0]["status"] == "settled"


@pytest.mark.asyncio
async def test_settling_twice_or_missing_answers_false(
    activity: ActivityStore, project_id: str
) -> None:
    created = await activity.add_disagreement(project_id, topic="主线", position="悬疑")
    assert await activity.settle_disagreement(project_id, created["disagreement_id"])
    # 第二次：status 已是 settled，守卫子句拒绝——双 settle 不会二次改 revision。
    assert not await activity.settle_disagreement(project_id, created["disagreement_id"])
    assert not await activity.settle_disagreement(project_id, "no-such-id")
    assert not await activity.settle_disagreement("no-such-project", created["disagreement_id"])


@pytest.mark.asyncio
async def test_an_invalidated_disagreement_leaves_the_read_face(
    activity: ActivityStore, project_id: str
) -> None:
    created = await activity.add_disagreement(project_id, topic="主线", position="悬疑")
    async with activity._engine.begin() as conn:  # noqa: SLF001 - forget 边界直改状态
        await conn.execute(
            text(
                "UPDATE project_disagreements SET status = 'invalidated' "
                "WHERE disagreement_id = :id"
            ),
            {"id": created["disagreement_id"]},
        )
    project = await activity.get_project(project_id)
    assert project is not None
    assert project["disagreements"] == []


@pytest.mark.asyncio
async def test_the_table_and_index_exist_on_a_fresh_migration(engine) -> None:
    async with engine.connect() as conn:
        columns = {
            row[1]
            for row in (
                await conn.execute(text("PRAGMA table_info(project_disagreements)"))
            ).all()
        }
        index = (
            await conn.execute(
                text(
                    "SELECT name FROM sqlite_master WHERE type = 'index' "
                    "AND name = 'idx_project_disagreements_project'"
                )
            )
        ).first()
    assert columns == {
        "disagreement_id",
        "project_id",
        "topic",
        "position",
        "actor",
        "status",
        "source_evidence_id",
        "state_revision",
        "created_at",
    }
    assert index is not None


@pytest_asyncio.fixture
async def ws_ctx(tmp_path: Path):
    engine = await create_engine(tmp_path / "ws.db")
    await apply_migrations(engine)

    async def health() -> bool:
        return True

    yield CoreContext(
        token="test-token-secret",
        data_dir=str(tmp_path),
        health_fn=health,
        activity=ActivityStore(engine),
    )
    await dispose_engine(engine)


def test_the_shell_records_and_settles_over_ws(ws_ctx: CoreContext) -> None:
    client = TestClient(create_ipc_app(ws_ctx))
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "auth",
                "payload": {"token": "test-token-secret"},
            }
        )
        assert ws.receive_json()["type"] == "hello.ack"

        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "project.create",
                "payload": {"title": "WS 分歧项目", "shared_goal": "定主线"},
            }
        )
        project_id = ws.receive_json()["payload"]["project"]["project_id"]

        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "project.disagree.add",
                "payload": {
                    "project_id": project_id,
                    "topic": "主线",
                    "position": "悬疑",
                },
            }
        )
        added = ws.receive_json()
        assert added["type"] == "project.state"
        disagreements = added["payload"]["project"]["disagreements"]
        assert len(disagreements) == 1
        disagreement_id = disagreements[0]["id"]

        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "project.disagree.settle",
                "payload": {
                    "project_id": project_id,
                    "disagreement_id": disagreement_id,
                },
            }
        )
        settled = ws.receive_json()
        assert settled["type"] == "project.state"
        assert settled["payload"]["project"]["disagreements"][0]["status"] == "settled"

        # 二次 settle：False 在展示 state 之前被转成 error（不是假成功）。
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "project.disagree.settle",
                "payload": {
                    "project_id": project_id,
                    "disagreement_id": disagreement_id,
                },
            }
        )
        refused = ws.receive_json()
        assert refused["type"] == "error"
        assert refused["payload"]["code"] == "project_error"


def test_settle_carries_the_double_settle_guard() -> None:
    import inspect

    source = inspect.getsource(ActivityStore.settle_disagreement)
    # 单层守卫是设计选择而非偷懒：拒绝即 False，IPC 先转 error 再谈展示
    # （§13 owner-gate 的教训是「拒绝必须在 entry 以异常发生」的前提是
    # 有人在 entry 之后还无条件展示状态——这条路没有）。
    assert "AND status = 'open'" in source
