"""`skill.explain` -- the reason she cannot claim a skill (spec §12, §13).

§13's first failure mode is 模型知道 API 就宣称有能力. The defence is an answer a
person can check, so the interesting assertions are not "can_claim is False" --
that flag already existed -- but "each *different* reason is reported as itself".

A single boolean collapses four distinct situations into one word:
unknown / never enabled / never measured / measured and too low / suspended
after failures. Those have different remedies (register it, enable it, go
practise, stop trying this approach, re-enable and re-earn), so reporting them
as one thing is how "I have the steps but nothing proves I can do them" reads
identically to "I cannot do that".
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.capability.skills import (
    CLAIM_THRESHOLD,
    FAILURE_STREAK_LIMIT,
    SkillGrowthStore,
)
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "explain.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def _explain(engine: AsyncEngine, skill_id: str) -> dict:
    return await SkillGrowthStore(engine).explain_skill_limit(skill_id)


def _wire_client(engine: AsyncEngine):
    """A real IPC app over the real WS, with only `skills` wired.

    CoreContext declares ~60 collaborators; `skill.explain` reads exactly one of
    them, so this wires that one and leaves the rest at their `None` defaults
    rather than fabricating a whole Core for a read-only command.
    """
    from starlette.testclient import TestClient

    from sora.ipc import CoreContext, create_ipc_app

    ctx = CoreContext(
        token="explain-token",
        data_dir=engine.url.database and str(Path(str(engine.url.database)).parent),
        health_fn=lambda: {"status": "ok"},
        skills=SkillGrowthStore(engine),
    )
    return ctx, TestClient(create_ipc_app(ctx))


async def test_an_unknown_skill_is_answered_not_rejected(engine: AsyncEngine) -> None:
    """"没有登记过" is the most useful answer, and it is not an input error.

    Rejecting it would force every caller to handle two shapes for one question.
    """
    out = await _explain(engine, "never-heard-of-it")
    assert out["known"] is False
    assert out["can_claim"] is False
    assert out["reason"] == "unknown_skill"
    assert out["capability_id"] is None
    assert out["threshold"] == CLAIM_THRESHOLD
    # The shape must not change with the answer, or callers branch on keys.
    assert set(out) == set(await _explain(engine, "also-unknown"))


async def test_each_blocking_state_reports_itself(engine: AsyncEngine) -> None:
    """Four ways to be unable must not read as one.

    This is the test that would fail if someone "simplified" the explanation
    back to a boolean or to a two-branch reason.
    """
    ledger = SkillGrowthStore(engine)

    # Learned but never enabled.
    reg = await ledger.upsert_skill_capability(skill_id="tea")
    cid = reg["capability_id"]
    not_enabled = await ledger.explain_skill_limit("tea")
    assert not_enabled["reason"] == "not_enabled"
    assert not_enabled["known"] is True
    assert not_enabled["status"] == "disabled"

    # Enabled, but not one trial against it.
    await ledger.set_skill_enabled("tea", enabled=True)
    never = await ledger.explain_skill_limit("tea")
    assert never["reason"] == "never_measured"
    assert never["measured"] is False
    assert never["confidence"] is None

    # Now measured -- and the distinction that matters: `measured` is not
    # "confidence > 0". A real 0.05 is measured, and its remedy ("this approach
    # is not working") is the opposite of "go practise".
    await ledger.record_trial(capability_id=cid, outcome="fail")
    low = await ledger.explain_skill_limit("tea")
    assert low["measured"] is True, "a measured low score is still measured"
    assert low["confidence"] is not None and low["confidence"] < CLAIM_THRESHOLD
    assert low["reason"] == "below_threshold"

    # A failure streak turns the skill off, and the reason says so specifically
    # rather than reusing `not_enabled`: the remedy is not "enable it".
    for _ in range(FAILURE_STREAK_LIMIT):
        await ledger.record_trial(capability_id=cid, outcome="fail")
    suspended = await ledger.explain_skill_limit("tea")
    assert suspended["reason"] == "suspended_after_failures"
    assert suspended["status"] != "enabled"

    # And the four reasons really are four.
    assert len(
        {not_enabled["reason"], never["reason"], low["reason"], suspended["reason"]}
    ) == 4


async def test_the_explanation_never_contradicts_the_gate_it_explains(
    engine: AsyncEngine,
) -> None:
    """`can_claim` here must equal `claim_can_do`, always.

    An explanation that computes its own verdict is free to disagree with the
    thing it is explaining, which would be worse than no explanation.
    """
    ledger = SkillGrowthStore(engine)
    reg = await ledger.upsert_skill_capability(skill_id="tea")
    cid = reg["capability_id"]

    async def agreed() -> bool:
        explained = await ledger.explain_skill_limit("tea")
        return explained["can_claim"] == await ledger.claim_can_do(cid)

    assert await agreed(), "disabled"
    await ledger.set_skill_enabled("tea", enabled=True)
    assert await agreed(), "enabled but unmeasured"
    await ledger.record_trial(capability_id=cid, outcome="fail")
    assert await agreed(), "below threshold"
    await ledger.record_trial(capability_id=cid, outcome="success")
    await ledger.record_trial(capability_id=cid, outcome="success")
    assert await agreed(), "above threshold"
    assert (await ledger.explain_skill_limit("tea"))["reason"] == "ok"
    await ledger.set_skill_enabled("tea", enabled=False)
    assert await agreed(), "switched off after earning it"


async def test_body_change_withdrawal_is_explained_as_measured_false(
    engine: AsyncEngine,
) -> None:
    """After steps change, the old evidence is gone -- say "never measured".

    Round 8 withdraws trials and competence when a skill's steps change, so the
    explanation must fall back to `never_measured`, not keep quoting the revoked
    score. A stale confidence here would be the exact lie this API exists to
    prevent.
    """
    from sora.capability.skill_files import SkillFileStore, _skill_write_tool

    ledger = SkillGrowthStore(engine)
    data_dir = Path(str(engine.url.database)).parent
    store = SkillFileStore(data_dir / "sk")
    runtime = {"skill_store": store, "skills": ledger, "data_dir": data_dir}
    first = await _skill_write_tool(
        {"skill_id": "tea", "name": "泡茶", "content": "步骤A"}, **runtime
    )
    cid = first["capability"]["capability_id"]
    await ledger.set_skill_enabled("tea", enabled=True)
    for _ in range(3):
        await ledger.record_activity_outcome(capability_id=cid, activity_outcome="artifact_created")
    assert (await ledger.explain_skill_limit("tea"))["reason"] == "ok"

    await _skill_write_tool(
        {"skill_id": "tea", "name": "泡茶", "content": "步骤B 完全不同"}, **runtime
    )
    after = await ledger.explain_skill_limit("tea")
    assert after["can_claim"] is False
    assert after["confidence"] is None, "the revoked score must not be quoted"
    assert after["measured"] is False


def test_skill_explain_is_reachable_over_the_wire(engine: AsyncEngine) -> None:
    """The unit tests above prove the ledger; this proves a caller can reach it.

    AGENTS.md: 新能力必须进 IPC/运行时，不能只存在于测试. A function that only
    tests can call is not a delivered capability -- the same gap that left
    `skill.list` unconsumed for eight rounds.
    """
    # Built by the helper so the app and the ledger share one engine; the
    # command reads exactly one collaborator, `skills`.
    ctx, client = _wire_client(engine)
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {"v": 1, "revision": 0, "type": "auth", "payload": {"token": "explain-token"}}
        )
        assert ws.receive_json()["type"] == "hello.ack"
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "skill.explain",
                "payload": {"skill_id": "tea"},
            }
        )
        reply = ws.receive_json()
        assert reply["type"] == "skill.limit", "the event must be declared, not invented"
        assert reply["payload"]["reason"] == "unknown_skill"
        assert reply["payload"]["can_claim"] is False

        # A malformed id is an input error, and it must not look like an answer.
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "skill.explain",
                "payload": {"skill_id": "../escape"},
            }
        )
        err = ws.receive_json()
        assert err["type"] == "error"
        assert "invalid" in str(err["payload"]).lower()

        ws.send_json({"v": 1, "revision": 0, "type": "skill.explain", "payload": {}})
        assert ws.receive_json()["type"] == "error"
