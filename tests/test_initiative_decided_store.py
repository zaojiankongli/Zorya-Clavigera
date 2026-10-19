"""A decided proposal must stay visible: the decision needs a trace (P-27, Core half).

``list_proposed`` only returns state='proposed', so the moment the user answered a
proposal the row LEFT the surface -- the store kept the decision, but the panel showed
nothing afterwards. That is the same defect class as a goal that vanishes when it is
finished (P-23): an action that happens without any trace of itself.

The shell half is pinned statically in tests/test_initiative_decided_visible.py.
"""

from __future__ import annotations

import json

import pytest

from sora.application.life import InitiativeStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest.fixture
async def store(tmp_path):
    engine = await create_engine(tmp_path / "initiatives.db")
    await apply_migrations(engine)
    st = InitiativeStore(engine)
    yield st
    await dispose_engine(engine)


async def test_a_decided_proposal_is_still_listed(store) -> None:
    """Accepting it must not make it disappear from the record the surface reads."""
    await store.propose(
        kind="care_offer",
        reason="你今天还没喝水",
        payload=json.dumps({"topic": "water"}),
        source_evidence_id=None,
    )
    proposed = await store.list_proposed()
    assert len(proposed) == 1, "precondition: one proposal is waiting"

    decided = await store.decide(proposed[0]["candidate_id"], accept=True)
    assert decided["state"] == "accepted"

    assert await store.list_proposed() == [], "it is no longer waiting"
    history = await store.list_decided()
    assert len(history) == 1, "but it is still there to show"
    assert history[0]["candidate_id"] == proposed[0]["candidate_id"]
    assert history[0]["state"] == "accepted"
    assert history[0]["reason"] == "你今天还没喝水", "the text stays readable"


async def test_a_rejected_proposal_is_listed_too(store) -> None:
    await store.propose(
        kind="care_offer",
        reason="该休息了",
        payload=json.dumps({"topic": "rest"}),
        source_evidence_id=None,
    )
    proposed = await store.list_proposed()
    await store.decide(proposed[0]["candidate_id"], accept=False)
    history = await store.list_decided()
    assert len(history) == 1
    assert history[0]["state"] == "rejected"
