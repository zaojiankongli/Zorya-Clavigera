"""Companion-owned projects: consent gate, revoke semantics, restart resume.

The design review's owner/参与者 semantics, made falsifiable: without consent no
project of hers can exist; revoking stops her pen, not the record; and a restart
restores the work with its evidence.  The companion actor on a *shared* project
keeps the older rules (evidence-backed completion only) -- those live in
test_shared_project_lifecycle and are not re-tested here.
"""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from starlette.testclient import TestClient

from sora.application.activity import ActivityStore
from sora.cognition.lifecycle import forget_assertion
from sora.cognition.store import CognitionStore
from sora.ipc import CoreContext, create_ipc_app
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "companion-project.db")
    applied = await apply_migrations(engine)
    assert "0031_companion_project_owner" in applied
    yield engine
    await dispose_engine(engine)


@pytest.mark.asyncio
async def test_companion_projects_are_gated_until_the_user_grants_consent(
    engine,
) -> None:
    activity = ActivityStore(engine)
    state = await activity.companion_consent_state()
    assert state == {"consented": False, "last_action": None, "updated_at": None}
    with pytest.raises(ValueError, match="consent"):
        await activity.create_story(title="未经同意", owner="companion")

    await activity.record_companion_consent("grant")
    project = await activity.create_story(
        title="她的起名练习",
        owner="companion",
        source_evidence_id="evidence:create",
    )
    assert project["owner"] == "companion"
    assert project["participant_roles"]["companion"] == "所有者"

    with pytest.raises(ValueError, match="invalid companion consent action"):
        await activity.record_companion_consent("permit")


@pytest.mark.asyncio
async def test_revoking_consent_stops_companion_writes_but_not_the_users(
    engine,
) -> None:
    activity = ActivityStore(engine)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的短故事", owner="companion")
    project_id = project["project_id"]

    await activity.record_companion_consent("revoke")
    with pytest.raises(ValueError, match="active user consent"):
        await activity.append_contribution(
            project_id=project_id,
            author="companion",
            content="撤销后还想续写",
        )
    with pytest.raises(ValueError, match="active user consent"):
        await activity.set_next_step(
            project_id,
            text_content="她规划的下一步",
            actor="companion",
        )

    kept = await activity.append_contribution(
        project_id=project_id,
        author="user",
        content="用户仍然可以留言",
    )
    assert kept is not None and kept["current_version"] == 1
    readable = await activity.get_project(project_id)
    assert readable is not None and readable["status"] == "active"

    listed = await activity.list_projects(owner="companion")
    assert [item["project_id"] for item in listed] == [project_id]
    assert all(item["owner"] == "shared" for item in await activity.list_projects(owner="shared"))


@pytest.mark.asyncio
async def test_companion_project_resumes_after_restart_with_owner_and_next_step(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "resume.db"
    engine = await create_engine(db_path)
    await apply_migrations(engine)
    activity = ActivityStore(engine)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="跨重启的短故事", owner="companion")
    await activity.append_contribution(
        project_id=project["project_id"],
        author="companion",
        content="第一章：她给故事起了名字",
        status="completed",
        source_evidence_id="evidence:tool-result",
    )
    await activity.set_next_step(
        project["project_id"],
        text_content="写第二章开头",
        status="ready",
        source_evidence_id="evidence:next",
    )
    await dispose_engine(engine)

    engine = await create_engine(db_path)
    try:
        await apply_migrations(engine)
        restored = await ActivityStore(engine).get_project(project["project_id"])
        assert restored is not None
        assert restored["owner"] == "companion"
        assert restored["artifacts"][0]["source_evidence_id"] == "evidence:tool-result"
        assert restored["artifacts"][0]["actor"] == "companion"
        assert restored["next_step"] is not None
        assert restored["next_step"]["status"] == "ready"
    finally:
        await dispose_engine(engine)


@pytest.mark.asyncio
async def test_forgetting_the_source_still_invalidates_a_companion_owned_project(
    engine,
) -> None:
    activity = ActivityStore(engine)
    cognition = CognitionStore(engine)
    await activity.record_companion_consent("grant")
    evidence_id = await cognition.append_evidence(
        content="她的项目来源",
        source="companion_project_test",
    )
    assertion = await cognition.upsert_assertion(
        subject="user",
        predicate="likes",
        object="被项目引用的事实",
        source_evidence_id=evidence_id,
    )
    assert assertion is not None
    project = await activity.create_story(
        title="来源失效的项目",
        owner="companion",
        source_evidence_id=evidence_id,
    )
    await activity.append_contribution(
        project_id=project["project_id"],
        author="companion",
        content="带同一来源的产物",
        source_evidence_id=evidence_id,
    )

    assert await forget_assertion(engine, assertion.id, "companion_project_test")

    restored = await activity.get_project(project["project_id"])
    assert restored is not None
    assert restored["status"] == "invalidated"
    assert restored["artifacts"] == []


@pytest.mark.asyncio
async def test_the_consent_ledger_resolves_same_tick_decisions_by_insertion_order(
    engine,
) -> None:
    activity = ActivityStore(engine)
    same_tick = "2026-09-28T12:00:00+00:00"
    async with engine.begin() as conn:
        for action in ("revoke", "grant"):
            await conn.execute(
                text(
                    "INSERT INTO companion_project_consents "
                    "(consent_id, action, source_evidence_id, created_at) "
                    "VALUES (:id, :action, NULL, :ts)"
                ),
                {"id": str(uuid4()), "action": action, "ts": same_tick},
            )
    # revoke first, grant second, identical timestamps: the grant must win because
    # it was inserted last, not because any clock said so.
    state = await activity.companion_consent_state()
    assert state == {"consented": True, "last_action": "grant", "updated_at": same_tick}

    await activity.record_companion_consent("revoke")
    assert (await activity.companion_consent_state())["consented"] is False


@pytest.mark.asyncio
async def test_ipc_consent_round_trip_and_owner_filter(tmp_path: Path) -> None:
    engine = await create_engine(tmp_path / "ipc.db")
    await apply_migrations(engine)

    async def health() -> bool:
        return True

    ctx = CoreContext(
        token="test-token-secret",
        data_dir=str(tmp_path),
        health_fn=health,
        activity=ActivityStore(engine),
    )
    client = TestClient(create_ipc_app(ctx))
    try:
        with client.websocket_connect("/ws") as ws:
            def send(message_type: str, payload: dict) -> dict:
                request_id = str(uuid4())
                ws.send_json(
                    {
                        "v": 1,
                        "id": request_id,
                        "revision": 0,
                        "type": "auth" if message_type == "auth" else message_type,
                        "payload": payload,
                    }
                )
                return ws.receive_json()

            authed = send("auth", {"token": "test-token-secret"})
            assert authed["type"] != "error", authed

            denied = send(
                "project.create",
                {"title": "未授权", "owner": "companion"},
            )
            assert denied["type"] == "error" and "consent" in denied["payload"]["code"] + str(
                denied["payload"]
            ), denied

            granted = send(
                "project.companion.consent",
                {"action": "grant", "source_evidence_id": "evidence:consent"},
            )
            assert granted["type"] == "project.consent", granted
            assert granted["payload"]["consented"] is True

            # Reading the state must not append a ledger row: a query that
            # decided something would make "why is the pen open" unanswerable.
            before = granted["payload"]["updated_at"]
            readback = send("project.companion.consent", {})
            assert readback["type"] == "project.consent", readback
            assert readback["payload"]["consented"] is True
            assert readback["payload"]["updated_at"] == before

            created = send(
                "project.create",
                {"title": "她的项目", "owner": "companion"},
            )
            assert created["type"] == "project.state", created
            assert created["payload"]["project"]["owner"] == "companion"

            shared = send(
                "project.create",
                {"title": "共同故事", "owner": "shared"},
            )
            assert shared["type"] == "project.state", shared

            listed = send("project.list", {"owner": "companion"})
            assert listed["type"] == "project.state", listed
            assert [p["owner"] for p in listed["payload"]["projects"]] == ["companion"]
            both = send("project.list", {})
            assert len(both["payload"]["projects"]) == 2
            bad_owner = send("project.list", {"owner": "nobody"})
            assert bad_owner["type"] == "error", bad_owner
            assert bad_owner["payload"]["code"] == "invalid_request", bad_owner
    finally:
        await dispose_engine(engine)
