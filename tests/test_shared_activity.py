"""11.8: SharedActivityState — one shared progress row, not two trackers.

Spec section 5: contributions record who / which revision / confirmed-by-
other; starting requires an evidenced jointly_attending joint-attention
session; pausing keeps waiting_on so the handoff point survives a restart.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.copresence import (
    JointAttentionStore,
    SharedActivityError,
    SharedActivityStore,
)
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def stores(tmp_path: Path):
    engine = await create_engine(tmp_path / "shared.db")
    await apply_migrations(engine)
    joint = JointAttentionStore(engine)
    activity = SharedActivityStore(engine)
    session = await joint.propose(
        target_ref="project:p1/version:3", target_type="project_artifact"
    )
    acked = await joint.commit_joint_ack(
        session_id=session["session_id"], user_action="用户确认一起写"
    )
    yield joint, activity, acked
    await dispose_engine(engine)


@pytest.mark.asyncio
async def test_start_requires_evidenced_joint_attention(stores) -> None:
    joint, activity, acked = stores
    # A proposed-only session must be rejected.
    proposal = await joint.propose(target_ref="topic:x", target_type="conversation_topic")
    with pytest.raises(SharedActivityError, match="jointly_attending"):
        await activity.start(
            joint_attention_id=proposal["session_id"],
            participant_roles={"user": "作者", "companion": "编辑"},
        )
    # The evidenced one starts fine.
    activity_row = await activity.start(
        joint_attention_id=acked["session_id"],
        participant_roles={"user": "作者", "companion": "编辑"},
    )
    assert activity_row["status"] == "active"
    assert activity_row["shared_progress"] == 0
    assert activity_row["participant_roles"]["user"] == "作者"


@pytest.mark.asyncio
async def test_contributions_update_one_shared_row(stores) -> None:
    _, activity, acked = stores
    row = await activity.start(
        joint_attention_id=acked["session_id"],
        participant_roles={"user": "作者", "companion": "编辑"},
    )
    await activity.contribute(
        activity_id=row["activity_id"],
        actor="user",
        step="写完第二章开头",
        artifact_revision="v4",
    )
    await activity.contribute(
        activity_id=row["activity_id"],
        actor="companion",
        step="提出视角建议",
        artifact_revision="v5",
        confirmed_by_other=True,
    )
    final = await activity.get(row["activity_id"])
    # One shared state, both sides' latest steps, monotonic progress.
    assert final["user_step"] == "写完第二章开头"
    assert final["companion_step"] == "提出视角建议"
    assert final["shared_progress"] == 2
    assert final["artifact_revision"] == "v5"
    log = await activity.contributions(row["activity_id"])
    assert len(log) == 2
    actors = {entry["actor"] for entry in log}
    assert actors == {"user", "companion"}


@pytest.mark.asyncio
async def test_pause_keeps_waiting_on_and_blocks_contributions(stores) -> None:
    _, activity, acked = stores
    row = await activity.start(
        joint_attention_id=acked["session_id"],
        participant_roles={"user": "作者", "companion": "编辑"},
    )
    await activity.contribute(
        activity_id=row["activity_id"], actor="user", step="第一章完成"
    )
    paused = await activity.set_status(
        row["activity_id"], "paused", waiting_on="等用户选视角"
    )
    # Restart boundary: waiting_on survives; contributions are blocked.
    assert paused["status"] == "paused"
    assert paused["waiting_on"] == "等用户选视角"
    assert paused["user_step"] == "第一章完成"
    with pytest.raises(SharedActivityError, match="not active"):
        await activity.contribute(
            activity_id=row["activity_id"], actor="companion", step="偷跑"
        )


@pytest.mark.asyncio
async def test_status_transitions_fail_closed(stores) -> None:
    _, activity, acked = stores
    row = await activity.start(
        joint_attention_id=acked["session_id"],
        participant_roles={"user": "u", "companion": "c"},
    )
    with pytest.raises(SharedActivityError, match="unknown shared-activity state"):
        await activity.set_status(row["activity_id"], "weird")
    with pytest.raises(SharedActivityError, match="cannot resume an activity that is active"):
        await activity.set_status(row["activity_id"], "active")
    with pytest.raises(SharedActivityError, match="unknown actor"):
        await activity.contribute(
            activity_id=row["activity_id"], actor="narrator", step="x"
        )
    with pytest.raises(SharedActivityError, match="step required"):
        await activity.contribute(activity_id=row["activity_id"], actor="user", step="  ")


@pytest.mark.asyncio
async def test_turn_policy_and_roles_validated(stores) -> None:
    _, activity, acked = stores
    with pytest.raises(SharedActivityError, match="turn policy"):
        await activity.start(
            joint_attention_id=acked["session_id"],
            participant_roles={"user": "u", "companion": "c"},
            turn_policy="chaos",
        )
    with pytest.raises(SharedActivityError, match="participant_roles"):
        await activity.start(
            joint_attention_id=acked["session_id"],
            participant_roles={"user": "u"},
        )


@pytest.mark.asyncio
async def test_missing_joint_session_rejected(tmp_path: Path) -> None:
    engine = await create_engine(tmp_path / "missing.db")
    await apply_migrations(engine)
    try:
        activity = SharedActivityStore(engine)
        with pytest.raises(SharedActivityError, match="not found"):
            await activity.start(
                joint_attention_id="nope",
                participant_roles={"user": "u", "companion": "c"},
            )
    finally:
        await dispose_engine(engine)
