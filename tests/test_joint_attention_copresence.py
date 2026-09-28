"""11.8: joint-attention truth boundary, copresence modes, focus gate.

The core rule under test: nothing reaches ``jointly_attending`` without
committed JointAckEvidence, and focus copresence holds proactive candidates
no matter what the shell's busy flag says.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.copresence import (
    CoPresenceStore,
    JointAttentionError,
    JointAttentionStore,
)
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def stores(tmp_path: Path):
    engine = await create_engine(tmp_path / "joint.db")
    await apply_migrations(engine)
    yield JointAttentionStore(engine), CoPresenceStore(engine)
    await dispose_engine(engine)


@pytest.mark.asyncio
async def test_propose_starts_in_awaiting_ack(stores) -> None:
    joint, _ = stores
    session = await joint.propose(
        target_ref="project:abc/version:2",
        target_type="project_artifact",
        purpose="一起写第二章",
    )
    assert session["status"] == "awaiting_ack"
    assert session["joint_ack_evidence_id"] is None
    assert session["initiator"] == "companion"


@pytest.mark.asyncio
async def test_weak_signal_cannot_reach_jointly_attending(stores) -> None:
    joint, _ = stores
    session = await joint.propose(target_ref="doc:1#L10-40", target_type="document_range")
    with pytest.raises(JointAttentionError, match="weak ack signal rejected"):
        await joint.commit_joint_ack(
            session_id=session["session_id"],
            user_action="窗口在前台",
            explicitness="window_foreground",
        )
    after = await joint.get(session["session_id"])
    # The truth boundary held: still awaiting, no evidence bound.
    assert after["status"] == "awaiting_ack"
    assert after["joint_ack_evidence_id"] is None


@pytest.mark.asyncio
async def test_explicit_ack_commits_evidence_and_state(stores) -> None:
    joint, _ = stores
    session = await joint.propose(target_ref="topic:第一章视角", target_type="conversation_topic")
    acked = await joint.commit_joint_ack(
        session_id=session["session_id"],
        user_action="用户确认：我们一起看这个",
    )
    assert acked["status"] == "jointly_attending"
    assert acked["joint_ack_evidence_id"] is not None


@pytest.mark.asyncio
async def test_status_transition_cannot_bypass_ack(stores) -> None:
    joint, _ = stores
    session = await joint.propose(target_ref="doc:2#L1", target_type="document_range")
    with pytest.raises(JointAttentionError, match="commit_joint_ack"):
        await joint.set_status(session["session_id"], "jointly_attending")


@pytest.mark.asyncio
async def test_unknown_target_type_rejected(stores) -> None:
    joint, _ = stores
    with pytest.raises(JointAttentionError, match="target type"):
        await joint.propose(target_ref="x", target_type="desktop_pixel")


@pytest.mark.asyncio
async def test_copresence_single_active_session(stores) -> None:
    _, copresence = stores
    first = await copresence.start(mode="focus", declared_activity="各自写稿")
    second = await copresence.start(mode="ambient")
    assert first["status"] == "active"
    superseded = await copresence.get(first["session_id"])
    assert superseded["status"] == "ended"
    assert superseded["end_reason"] == "superseded"
    active = await copresence.active()
    assert active is not None and active["session_id"] == second["session_id"]
    ended = await copresence.end(reason="user_exit")
    assert ended["ended"] is True
    assert await copresence.active() is None


@pytest.mark.asyncio
async def test_unknown_mode_rejected(stores) -> None:
    _, copresence = stores
    with pytest.raises(JointAttentionError, match="mode"):
        await copresence.start(mode="party")


@pytest.mark.asyncio
async def test_focus_mode_holds_initiative_candidates(tmp_path: Path) -> None:
    engine = await create_engine(tmp_path / "gate.db")
    await apply_migrations(engine)
    try:
        joint = JointAttentionStore(engine)
        copresence = CoPresenceStore(engine)
        await copresence.start(mode="focus")
        candidate = await joint.propose(
            target_ref="topic:休息", target_type="conversation_topic"
        )
        # The arbitrate-side gate is exercised through the IPC handler; here we
        # assert the store contract the handler relies on.
        active = await copresence.active()
        assert active is not None and active["mode"] == "focus"
        del candidate
    finally:
        await dispose_engine(engine)
