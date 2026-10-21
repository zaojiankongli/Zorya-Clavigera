from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.presence.temporal import TemporalRitualStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    applied = await apply_migrations(eng)
    assert "0012_temporal_ritual" in applied
    yield eng
    await dispose_engine(eng)


async def test_landmarks(engine) -> None:
    t = TemporalRitualStore(engine)
    lm = await t.record_landmark(label="第一次聊到猫", kind="milestone")
    assert lm["label"]
    items = await t.list_landmarks()
    assert any(x["landmark_id"] == lm["landmark_id"] for x in items)


async def test_ritual_confirm_and_missed(engine) -> None:
    t = TemporalRitualStore(engine)
    r = await t.create_ritual(title="晚安")
    # A moment past the port's DUE_GRACE: "past" means past the grace, not
    # past the second (the clock port says so, beside the clock).
    from datetime import UTC, datetime, timedelta

    from sora.ports.clock import DUE_GRACE

    past = (datetime.now(UTC) - DUE_GRACE - timedelta(days=1)).isoformat()
    oid = await t.schedule_occurrence(r["ritual_id"], scheduled_for=past)
    missed = await t.reconcile_missed()
    assert any(m["occurrence_id"] == oid for m in missed)
    # no relationship penalty store exists — just ensure missed marked
    # future-ish occurrence can be confirmed
    oid2 = await t.schedule_occurrence(r["ritual_id"])
    res = await t.confirm_occurrence(oid2, note="晚安")
    assert res["state"] == "completed"


async def test_a_commitment_inside_the_grace_is_due_not_missed(engine) -> None:
    """Late is not the same as over: you still have a day to keep it.

    The clock port declares one answer to "how late is late" (DUE_GRACE), and
    the sweep and the prompt both use it -- so a moment two hours old is
    still DUE, not missed.
    """
    from datetime import UTC, datetime, timedelta

    t = TemporalRitualStore(engine)
    r = await t.create_ritual(title="晚安")
    two_hours_ago = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    oid = await t.schedule_occurrence(r["ritual_id"], scheduled_for=two_hours_ago)
    missed = await t.reconcile_missed()
    assert not any(m["occurrence_id"] == oid for m in missed), (
        "inside the grace it is still due -- calling it missed would be nagging"
    )


async def test_offline_interval(engine) -> None:
    t = TemporalRitualStore(engine)
    iid = await t.record_offline_interval(started_at="2026-09-17T10:00:00+00:00")
    assert iid
