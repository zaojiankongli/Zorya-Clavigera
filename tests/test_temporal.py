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
    # past occurrence
    from datetime import UTC, datetime, timedelta

    past = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    oid = await t.schedule_occurrence(r["ritual_id"], scheduled_for=past)
    missed = await t.reconcile_missed()
    assert any(m["occurrence_id"] == oid for m in missed)
    # no relationship penalty store exists — just ensure missed marked
    # future-ish occurrence can be confirmed
    oid2 = await t.schedule_occurrence(r["ritual_id"])
    res = await t.confirm_occurrence(oid2, note="晚安")
    assert res["state"] == "completed"


async def test_offline_interval(engine) -> None:
    t = TemporalRitualStore(engine)
    iid = await t.record_offline_interval(started_at="2026-09-17T10:00:00+00:00")
    assert iid
