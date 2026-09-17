from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.conversation import (
    ConversationStore,
    MessageStatus,
    RunStatus,
    ToolOpState,
)
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def store(tmp_path: Path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    cs = ConversationStore(engine)
    await cs.ensure_schema()
    yield cs
    await dispose_engine(engine)


async def test_restart_recovery_known_boundaries(store: ConversationStore) -> None:
    cid = await store.create_conversation()
    await store.insert_message(
        conversation_id=cid,
        role="assistant",
        content="half",
        status=MessageStatus.STREAMING.value,
    )
    rid = await store.create_run(conversation_id=cid, provider_profile="offline-v1")
    await store.set_run_status(rid, RunStatus.STREAMING.value)
    await store.claim_tool_operation(
        operation_id="op-running",
        run_id=rid,
        name="save_note",
        args_hash="h",
        idempotency_key=None,
        initial_state=ToolOpState.RUNNING.value,
    )
    await store.claim_tool_operation(
        operation_id="op-proposed",
        run_id=rid,
        name="open_link",
        args_hash="h2",
        idempotency_key=None,
        initial_state=ToolOpState.PROPOSED.value,
    )

    stats = await store.recover_incomplete_after_restart()
    assert stats["messages"] >= 1
    assert stats["runs"] >= 1
    assert stats["tools"] >= 2

    hist = await store.history(cid)
    assert all(m.status != MessageStatus.STREAMING.value for m in hist)
    assert hist[0].status == MessageStatus.CANCELLED.value
    run = await store.get_run(rid)
    assert run and run.status == RunStatus.CANCELLED.value
    from sqlalchemy import text

    async with store._engine.connect() as conn:
        states = {
            row[0] for row in (await conn.execute(text("SELECT state FROM tool_operations"))).all()
        }
    assert ToolOpState.UNKNOWN.value in states
    assert ToolOpState.RUNNING.value not in states
    assert ToolOpState.PROPOSED.value not in states
    # recovery is idempotent
    stats2 = await store.recover_incomplete_after_restart()
    assert stats2 == {"messages": 0, "runs": 0, "tools": 0}


async def test_complete_run_not_touched_by_recovery(store: ConversationStore) -> None:
    cid = await store.create_conversation()
    await store.insert_message(
        conversation_id=cid, role="assistant", content="ok", status=MessageStatus.COMPLETE.value
    )
    rid = await store.create_run(conversation_id=cid, provider_profile="offline-v1")
    await store.set_run_status(rid, RunStatus.COMPLETE.value, ended=True)
    await store.recover_incomplete_after_restart()
    run = await store.get_run(rid)
    assert run and run.status == RunStatus.COMPLETE.value


def test_active_profile_defaults_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SORA_MODEL_PROFILE", raising=False)
    from sora.ports.model_profiles import active_profile_id, list_profiles

    assert active_profile_id() == "offline-v1"
    profiles = list_profiles()
    active = [p for p in profiles if p["active"]]
    assert active and active[0]["id"] == "offline-v1"
