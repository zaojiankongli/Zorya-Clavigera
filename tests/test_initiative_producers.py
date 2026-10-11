"""B3: proactive candidate producers.

Every candidate must carry the ``source_evidence_id`` of the row it came from
(so A1's propagation retires it with its source), one source must not
re-propose every tick, and the whole pass is pure local reads plus
``InitiativeStore.propose`` -- no model port exists on this path, which is the
structural form of the zero-Provider guarantee. Ritual candidates are
deliberately absent (no source column on the ritual tables); see the slice
spec's Limitations rather than a test asserting an absence.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.activity import ActivityStore
from sora.application.life import InitiativeStore
from sora.application.life_loop import (
    INTENTION_DUE_KIND,
    NEXT_STEP_STALLED_KIND,
    run_life_producers,
)
from sora.cognition.lifecycle import forget_assertion
from sora.cognition.prospective import ProspectiveStore
from sora.cognition.store import CognitionStore
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 9, 29, 10, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def env(tmp_path: Path):
    engine = await create_engine(tmp_path / "producers.db")
    await apply_migrations(engine)
    initiatives = InitiativeStore(engine)
    intentions = ProspectiveStore(engine)
    activity = ActivityStore(engine)
    cognition = CognitionStore(engine)
    yield engine, initiatives, intentions, activity, cognition
    await dispose_engine(engine)


async def _anchor(engine, cognition, *, content: str) -> str:
    return await cognition.append_evidence(content=content, source="producer_test")


@pytest.mark.asyncio
async def test_a_due_commitment_becomes_one_sourced_candidate(env) -> None:
    engine, initiatives, intentions, activity, cognition = env
    evidence = await _anchor(engine, cognition, content="用户说周五要交报告")
    await intentions.remember(
        cue="周五",
        action="提醒我交报告",
        due_at=(NOW - timedelta(minutes=30)).isoformat(),
        source_evidence_id=evidence,
    )

    report = await run_life_producers(now=NOW, initiatives=initiatives, intentions=intentions)

    assert report.proposed == 1 and INTENTION_DUE_KIND in report.kinds
    proposed = await initiatives.list_proposed()
    assert len(proposed) == 1
    assert proposed[0]["source_evidence_id"] == evidence
    assert proposed[0]["payload"]["intention_id"]
    assert proposed[0]["payload"]["action"] == "提醒我交报告"


@pytest.mark.asyncio
async def test_only_due_in_window_commitments_propose(env) -> None:
    engine, initiatives, intentions, activity, cognition = env
    early = await _anchor(engine, cognition, content="还没到期的约定")
    late = await _anchor(engine, cognition, content="早已过期的约定")
    nodate = await _anchor(engine, cognition, content="没有期限的约定")
    await intentions.remember(
        cue="下周",
        action="还没到期",
        due_at=(NOW + timedelta(days=2)).isoformat(),
        source_evidence_id=early,
    )
    await intentions.remember(
        cue="上周",
        action="早就该做",
        due_at=(NOW - timedelta(days=3)).isoformat(),
        source_evidence_id=late,
    )
    await intentions.remember(cue="某天", action="没有期限", source_evidence_id=nodate)

    report = await run_life_producers(now=NOW, initiatives=initiatives, intentions=intentions)

    assert report.proposed == 0, "not-yet-due, beyond-grace and dateless all stay quiet"
    assert await initiatives.list_proposed() == []


@pytest.mark.asyncio
async def test_a_rerun_defers_to_the_existing_candidate(env) -> None:
    engine, initiatives, intentions, activity, cognition = env
    evidence = await _anchor(engine, cognition, content="用户说周五要交报告")
    await intentions.remember(
        cue="周五",
        action="提醒我交报告",
        due_at=(NOW - timedelta(minutes=30)).isoformat(),
        source_evidence_id=evidence,
    )
    await run_life_producers(now=NOW, initiatives=initiatives, intentions=intentions)

    rerun = await run_life_producers(now=NOW, initiatives=initiatives, intentions=intentions)

    assert rerun.proposed == 0
    assert rerun.skipped_existing == 1
    assert len(await initiatives.list_proposed()) == 1


@pytest.mark.asyncio
async def test_a_commitment_without_evidence_is_not_an_autonomous_candidate(env) -> None:
    engine, initiatives, intentions, activity, cognition = env
    await intentions.remember(
        cue="周五",
        action="没有来源的约定",
        due_at=(NOW - timedelta(minutes=30)).isoformat(),
    )

    report = await run_life_producers(now=NOW, initiatives=initiatives, intentions=intentions)

    assert report.proposed == 0 and report.skipped_no_source == 1
    assert await initiatives.list_proposed() == []


@pytest.mark.asyncio
async def test_a_stalled_next_step_becomes_one_sourced_candidate(env) -> None:
    engine, initiatives, intentions, activity, cognition = env
    evidence = await _anchor(engine, cognition, content="项目约定了下一步")
    # companion-owned: this kind feeds the autonomy executor, which only
    # advances companion projects (companion-life-slice §3); user/shared
    # stalls get the care_offer channel instead. Companion projects require
    # the consent ledger's grant first.
    await activity.record_companion_consent("grant", source_evidence_id=evidence)
    project = await activity.create_story(
        title="长篇翻译", source_evidence_id=evidence, owner="companion"
    )
    old_stamp = (NOW - timedelta(days=5)).isoformat()
    await activity.set_next_step(
        project["project_id"],
        text_content="写第二章",
        status="ready",
        source_evidence_id=evidence,
    )
    async with engine.begin() as conn:
        from sqlalchemy import text

        await conn.execute(
            text("UPDATE project_next_steps SET updated_at = :ts"),
            {"ts": old_stamp},
        )

    report = await run_life_producers(
        now=NOW,
        initiatives=initiatives,
        activity=activity,
    )

    assert report.proposed == 1 and NEXT_STEP_STALLED_KIND in report.kinds
    proposed = await initiatives.list_proposed()
    assert proposed[0]["source_evidence_id"] == evidence
    assert proposed[0]["payload"]["project_id"] == project["project_id"]


@pytest.mark.asyncio
async def test_a_fresh_next_step_and_a_sourceless_one_stay_quiet(env) -> None:
    engine, initiatives, intentions, activity, cognition = env
    project = await activity.create_story(title="新项目")
    await activity.set_next_step(project["project_id"], text_content="刚立的下一步")

    report = await run_life_producers(
        now=NOW,
        initiatives=initiatives,
        activity=activity,
    )

    # Fresh step is inside the idle window; it also carries no source, and the
    # shared project created without evidence has an empty-lineage step.
    assert report.proposed == 0
    assert await initiatives.list_proposed() == []


@pytest.mark.asyncio
async def test_forgetting_the_source_retires_both_candidate_and_intention(env) -> None:
    engine, initiatives, intentions, activity, cognition = env
    evidence = await _anchor(engine, cognition, content="用户说周五要交报告")
    assertion = await cognition.upsert_assertion(
        subject="user",
        predicate="likes",
        object="交报告",
        source_evidence_id=evidence,
    )
    assert assertion is not None
    await intentions.remember(
        cue="周五",
        action="提醒我交报告",
        due_at=(NOW - timedelta(minutes=30)).isoformat(),
        source_evidence_id=evidence,
    )
    await run_life_producers(now=NOW, initiatives=initiatives, intentions=intentions)
    assert len(await initiatives.list_proposed()) == 1

    assert await forget_assertion(engine, assertion.id, "producer_test") is True

    assert await initiatives.list_proposed() == []
    async with engine.connect() as conn:
        from sqlalchemy import text

        row = (
            await conn.execute(
                text(
                    "SELECT status FROM prospective_intentions "
                    "WHERE source_evidence_id = :e"
                ),
                {"e": evidence},
            )
        ).first()
    assert row is not None and row[0] == "forgotten"


@pytest.mark.asyncio
async def test_the_report_carries_what_it_proposed_for_the_push(env) -> None:
    """B5 推送的原料：报告携带本趟新提议的候选 dict（与 propose 返回同形）。

    心跳据此广播 `initiative.surface`，不必为拿"新到了什么"而二次读库与刚写的
    写入赛跑。零候选时 `candidates` 为空元组——没有可说的就不广播。
    """

    engine, initiatives, intentions, activity, cognition = env
    empty = await run_life_producers(now=NOW, initiatives=initiatives, intentions=intentions)
    assert empty.candidates == ()

    evidence = await _anchor(engine, cognition, content="用户说周五要交报告")
    await intentions.remember(
        cue="周五",
        action="提醒我交报告",
        due_at=(NOW - timedelta(minutes=30)).isoformat(),
        source_evidence_id=evidence,
    )
    report = await run_life_producers(now=NOW, initiatives=initiatives, intentions=intentions)

    assert len(report.candidates) == report.proposed >= 1
    for candidate in report.candidates:
        assert candidate["candidate_id"]
        assert candidate["state"] == "proposed"
        assert candidate["source_evidence_id"], "推送的候选必须带来源，A1 才接得住"
    assert any(c["kind"] == INTENTION_DUE_KIND for c in report.candidates)

