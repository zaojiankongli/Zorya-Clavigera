"""`get_competence` -- the evidence behind the verdict (spec §7, §12).

`explain_skill_limit` answers "may she claim it, and why not". This answers "what
does the evidence say", which is what a surface needs to render a profile rather
than a sentence. The tests below are shaped by one finding: **the spec's §7
`CompetenceProfile` lists ten fields and this store can represent seven.**
Reading the real schema --

    capabilities        (capability_id, name, version, status, risk, ...)
    skill_trials        (trial_id, capability_id, outcome, note, created_at)
    competence_profiles (capability_id, confidence, last_calibrated_at)

-- the counts are derivable from trial history. `environment_profile` and
`calibration_error` have no column anywhere, so they are reported by name in
`unavailable_fields` and the tests assert they are *not* returned as plausible
zeros: a `calibration_error` of `0.0` would read as "measured, and perfectly
calibrated". `known_limits` used to be in that group and is not any more: the
limits a skill carries are exactly the states the claim gate refuses for, so it
is derived from the same fields the verdict uses.

**Which §7 fields are represented, and how many, is asserted -- not written in
prose.** `test_the_spec_field_split_is_exactly_eight_of_ten` reads §7's field
list out of the spec document and compares it against a real payload, because a
count in a docstring drifts the moment either side changes.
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

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "competence.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def _competence(engine: AsyncEngine, skill_id: str, **kw) -> dict:
    return await SkillGrowthStore(engine).get_competence(skill_id, **kw)


async def test_an_unknown_skill_reports_no_records_without_raising(
    engine: AsyncEngine,
) -> None:
    """Unknown is an answer, and its shape matches the known case.

    Same rule the explanation follows: a caller must not branch on keys just
    because the skill is missing.
    """
    out = await _competence(engine, "never-heard-of-it")
    assert out["known"] is False
    assert out["capability_id"] is None
    assert out["trial_count"] == 0
    assert out["confidence"] is None
    assert out["measured"] is False, "no records is not a measurement of zero"
    # Shape parity with the known case is asserted in the next test.


async def test_counts_are_derived_from_trial_history(engine: AsyncEngine) -> None:
    """Every count comes from `skill_trials`, so it cannot drift from the evidence."""
    ledger = SkillGrowthStore(engine)
    cid = (await ledger.upsert_skill_capability(skill_id="tea"))["capability_id"]

    empty = await _competence(engine, "tea")
    assert empty["known"] is True
    assert empty["trial_count"] == 0
    # `SUM` over zero rows is NULL in SQL, so an unguarded implementation returns
    # None here and every downstream `+=` raises. This is the assertion that
    # catches that.
    for field in ("success_count", "failure_count", "partial_success_count"):
        assert empty[field] == 0, f"{field} must be 0, not None, with no trials"
        assert isinstance(empty[field], int)

    await ledger.record_trial(capability_id=cid, outcome="success")
    await ledger.record_trial(capability_id=cid, outcome="success")
    await ledger.record_trial(capability_id=cid, outcome="fail")
    await ledger.record_trial(capability_id=cid, outcome="partial")

    out = await _competence(engine, "tea")
    assert out["trial_count"] == 4
    assert out["success_count"] == 2
    assert out["failure_count"] == 1
    assert out["partial_success_count"] == 1
    # The counts partition the trials exactly; a missing outcome class in the SQL
    # would show up as a sum smaller than the total.
    assert (
        out["success_count"] + out["failure_count"] + out["partial_success_count"]
        == out["trial_count"]
    )
    assert out["last_verified_at"] is not None


async def test_the_unrepresentable_fields_are_named_not_zeroed(
    engine: AsyncEngine,
) -> None:
    """The core finding: say "not representable", never fake a plausible value.

    This test fails if someone later "completes" the spec's §7 shape by filling
    `calibration_error` with `0.0` (claims perfect calibration). `known_limits`
    is no longer in this list: round 58 found it IS derivable -- the limits a
    skill carries are the states the claim gate refuses for -- so it became real
    data (see `test_known_limits_are_derived_from_the_claim_gate`). Inventing
    `calibration_error` would still be an invention: nothing in the ledger
    computes it.
    """
    ledger = SkillGrowthStore(engine)
    await ledger.upsert_skill_capability(skill_id="tea")

    out = await _competence(engine, "tea")
    assert out["unavailable_fields"] == [
        "environment_profile",
        "calibration_error",
    ]
    # Named in the list, and absent as data.
    assert out["environment_profile"] is None
    assert "calibration_error" not in out, "must not invent a calibration error"
    # known_limits is now DATA, and an unpractised skill carries exactly the
    # limits its state implies -- never an empty list pretending to be clean.
    assert "known_limits" in out, "known_limits is derived data and must be present"
    assert out["known_limits"] == ["not_enabled", "never_measured"], out["known_limits"]

    # The shape must not vary with the answer, and an unknown skill's limit is
    # that it does not exist.
    unknown = await _competence(engine, "never-heard-of-it")
    assert unknown["unavailable_fields"] == out["unavailable_fields"]
    assert unknown["known_limits"] == ["unknown_skill"]
    assert set(unknown) == set(out), (
        "the unknown-skill answer must have the same keys as the known one;"
        f" only in unknown: {set(unknown) - set(out)};"
        f" only in known: {set(out) - set(unknown)}"
    )


async def test_known_limits_are_derived_from_the_claim_gate(
    engine: AsyncEngine,
) -> None:
    """`known_limits` must agree with what the claim gate refuses for.

    The list is computed from the same fields `explain_skill_limit` branches on,
    in the same order -- a derived limit that disagreed with the verdict would be
    a second implementation of the gate. Each state here is driven through the
    real store, then the limit set is asserted against what the explanation says.

    An empty list is a MEASUREMENT, not a default: status enabled + measured +
    above threshold means no limit currently applies. Asserted last, because
    "no limits found" is exactly the reading an absent filter would produce.
    """
    ledger = SkillGrowthStore(engine)
    cid = (await ledger.upsert_skill_capability(skill_id="limits"))["capability_id"]

    # Learned but never enabled.
    out = await _competence(engine, "limits")
    assert out["known_limits"] == ["not_enabled", "never_measured"], out["known_limits"]

    # Enabled, never tried.
    await ledger.set_skill_enabled("limits", enabled=True)
    out = await _competence(engine, "limits")
    assert out["known_limits"] == ["never_measured"], out["known_limits"]

    # Tried and too weak.
    await ledger.record_trial(capability_id=cid, outcome="fail")
    out = await _competence(engine, "limits")
    assert out["known_limits"] == ["below_threshold"], out["known_limits"]

    # Driven below the suspension line: the suspension is its own limit.
    for _ in range(FAILURE_STREAK_LIMIT - 1):
        await ledger.record_trial(capability_id=cid, outcome="fail")
    await ledger.suspend_on_failure_streak(cid)
    out = await _competence(engine, "limits")
    assert "suspended_after_failures" in out["known_limits"], out["known_limits"]
    # And the explanation's reason agrees -- one gate, two views.
    explanation = await ledger.explain_skill_limit("limits")
    assert explanation["reason"] == "suspended_after_failures"

    # Finally: enough real successes to clear everything. Empty means clean.
    for _ in range(6):
        await ledger.record_trial(capability_id=cid, outcome="success")
    await ledger.set_skill_enabled("limits", enabled=True)
    out = await _competence(engine, "limits")
    assert out["known_limits"] == [], (
        f"a claimable skill must carry no limits, got {out['known_limits']}"
    )
    assert await ledger.claim_can_do(cid) is True


async def test_the_environment_is_echoed_but_never_filters(engine: AsyncEngine) -> None:
    """There is one environment in the schema, so claiming a per-environment
    reading would be a lie whichever way it went.

    The argument is echoed back as *requested* so a caller can see what it asked
    for, while `environment_profile` stays None because nothing stores one.
    """
    ledger = SkillGrowthStore(engine)
    cid = (await ledger.upsert_skill_capability(skill_id="tea"))["capability_id"]
    await ledger.record_trial(capability_id=cid, outcome="success")

    a = await _competence(engine, "tea", environment="windows-desktop")
    b = await _competence(engine, "tea", environment="some-other-machine")
    assert a["requested_environment"] == "windows-desktop"
    assert b["requested_environment"] == "some-other-machine"
    assert a["environment_profile"] is None
    # The numbers must not change with the environment, because no column can
    # make them change -- if they ever do, something started filtering by a field
    # that does not exist.
    for field in ("trial_count", "success_count", "confidence"):
        assert a[field] == b[field], f"{field} changed with the environment"
    # And with no environment given, the key still exists: a surface reads one shape.
    c = await _competence(engine, "tea")
    assert c["requested_environment"] is None
    assert set(c) == set(a)


async def test_competence_agrees_with_the_claim_gate(engine: AsyncEngine) -> None:
    """The data and the verdict must not be able to disagree.

    `get_competence` deliberately does not return `can_claim` -- it would be a
    second implementation of the gate. This test pins the agreement instead: the
    numbers it reports are consistent with what `claim_can_do` decides.
    """
    ledger = SkillGrowthStore(engine)
    cid = (await ledger.upsert_skill_capability(skill_id="tea"))["capability_id"]
    await ledger.set_skill_enabled("tea", enabled=True)

    never = await _competence(engine, "tea")
    assert never["confidence"] is None
    assert await ledger.claim_can_do(cid) is False
    assert never["threshold"] == CLAIM_THRESHOLD

    # Enough successes to clear the threshold, driven through the real path.
    for _ in range(5):
        await ledger.record_trial(capability_id=cid, outcome="success")
    good = await _competence(engine, "tea")
    assert good["confidence"] is not None
    assert good["confidence"] >= CLAIM_THRESHOLD
    assert good["success_count"] == 5
    assert await ledger.claim_can_do(cid) is True
    assert good["measured"] is True


async def test_an_activity_backed_trial_is_marked_in_its_note(
    engine: AsyncEngine,
) -> None:
    """The one place evidence kind survives today: the `note` prefix.

    Spec §8: 工具返回 200 不一定代表业务完成 -- a success needs evidence. Two
    trials that both count as "success" are NOT the same evidence:

        record_trial(outcome="success")                    # self-reported
        record_activity_outcome(activity_outcome="artifact_created")  # a file
                                                           # really exists

    `record_activity_outcome` writes `note = "activity:<outcome>"` when no note
    was given. That prefix is the ONLY way a caller can later tell which
    successes were backed by an artifact and which were just asserted -- and it
    was undocumented and untested, so nothing stopped it being dropped.

    `get_competence` deliberately does not expose notes (it reports counts), so
    this reads `skill_trials` directly: the contract under test is what the
    store WROTE, which is what any future evidence-aware surface would read.
    """
    from sqlalchemy import text as sa_text

    ledger = SkillGrowthStore(engine)
    cid = (await ledger.upsert_skill_capability(skill_id="evidence"))["capability_id"]

    await ledger.record_trial(capability_id=cid, outcome="success", note="自报的")
    await ledger.record_activity_outcome(
        capability_id=cid, activity_outcome="artifact_created"
    )

    # Order-independent on purpose. An earlier version of this test asserted
    # notes[0]/notes[1] against `ORDER BY created_at, trial_id` -- but
    # `_utc_now()` is `datetime.now(UTC).isoformat()` and the Windows system
    # clock advances in ~15.6 ms ticks, so two consecutive record_trial calls
    # collide on `created_at` about 60% of the time (measured: 36 of 60 pairs
    # identical; only 16 distinct stamps in 30 consecutive calls). The tiebreak
    # was then the random trial_id, so the order was a coin flip and the test
    # failed intermittently in the full suite. That is the same mistake this
    # session already fixed once, in a different shape.
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                sa_text("SELECT note FROM skill_trials WHERE capability_id = :c"),
                {"c": cid},
            )
        ).all()
    notes = sorted(r[0] for r in rows)
    assert notes == sorted(["自报的", "activity:artifact_created"]), (
        "an explicit note must be kept verbatim AND the evidence marker recorded,"
        f" so the kind of success stays recoverable; got {notes!r}"
    )

    # The marker is a convention, not a coincidence: an explicit note wins over
    # the prefix, which is what makes the two calls non-interchangeable. Asserted
    # as a set again -- a third row whose stamp may collide with the others.
    await ledger.record_activity_outcome(
        capability_id=cid, activity_outcome="artifact_created", note="手写的"
    )
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                sa_text("SELECT note FROM skill_trials WHERE capability_id = :c"),
                {"c": cid},
            )
        ).all()
    notes = sorted(r[0] for r in rows)
    assert notes == sorted(["自报的", "activity:artifact_created", "手写的"]), (
        "the explicit note must be recorded verbatim instead of the activity"
        f" prefix; got {notes!r}"
    )
    # And no prefix leaked into a row that was given an explicit note: exactly one
    # row carries the marker, even though there are two activity-backed calls.
    assert notes.count("activity:artifact_created") == 1, notes


def _wire_client(engine: AsyncEngine):
    """A real IPC app over the real WS, with only `skills` wired.

    CoreContext declares ~60 collaborators and `skill.competence` reads exactly
    one, so this wires that one and leaves the rest at their `None` defaults
    rather than fabricating a whole Core for a read-only command.
    """
    from starlette.testclient import TestClient

    from sora.ipc import CoreContext, create_ipc_app

    ctx = CoreContext(
        token="competence-token",
        data_dir=str(Path(str(engine.url.database)).parent),
        health_fn=lambda: {"status": "ok"},
        skills=SkillGrowthStore(engine),
    )
    return ctx, TestClient(create_ipc_app(ctx))


def test_skill_competence_is_reachable_over_the_wire(engine: AsyncEngine) -> None:
    """The ledger tests above are not a delivered capability until IPC reaches it.

    AGENTS.md: 新能力必须进 IPC/运行时，不能只存在于测试. This is also where the
    *event type* is checked: a handler that replies with an undeclared type is a
    protocol violation the TS union cannot see.
    """
    ctx, client = _wire_client(engine)
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {"v": 1, "revision": 0, "type": "auth", "payload": {"token": "competence-token"}}
        )
        assert ws.receive_json()["type"] == "hello.ack"

        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "skill.competence",
                "payload": {"skill_id": "tea"},
            }
        )
        reply = ws.receive_json()
        assert reply["type"] == "skill.competence.state", (
            "the event must be declared in EventType, not invented here"
        )
        payload = reply["payload"]
        assert payload["known"] is False
        assert payload["trial_count"] == 0
        # The unrepresentable fields must survive the wire as *named* absences;
        # a UI reads this to decide what to grey out. `known_limits` is no longer
        # among them (round 58): it is derived data now, and for an unknown skill
        # it says so instead of being absent.
        assert payload["unavailable_fields"] == [
            "environment_profile",
            "calibration_error",
        ]
        assert payload["known_limits"] == ["unknown_skill"]

        for bad in ({"skill_id": "../escape"}, {}):
            ws.send_json(
                {"v": 1, "revision": 0, "type": "skill.competence", "payload": bad}
            )
            assert ws.receive_json()["type"] == "error", f"{bad} must be an input error"



async def test_the_spec_field_split_is_exactly_eight_of_ten(
    engine: AsyncEngine,
) -> None:
    """The §7 field split is read from the spec, not restated from memory.

    `get_competence`'s docstring says "eight of §7's ten fields carry real data;
    ``environment_profile`` is a key that is always None, ``calibration_error`` is
    not returned at all". A sentence like that drifts in either direction: adding
    a field to §7, or to the payload, silently makes it false.

    So this parses §7's field list out of the spec document and compares it
    against a real payload. It also pins *which* two are missing -- if someone
    later "fixes" ``calibration_error`` by returning ``0.0``, the split changes
    and this fails, which is the point.
    """
    spec = REPO_ROOT / "docs" / "spec" / "capability-skill-growth-v1.md"
    assert spec.is_file(), f"the spec moved: {spec}"

    # §7 is a fenced ```text block directly under the "## 7. CompetenceProfile"
    # heading, one field per line.
    text = spec.read_text(encoding="utf-8")
    heading = text.index("## 7. CompetenceProfile")
    fence_open = text.index("```text", heading) + len("```text")
    fence_close = text.index("```", fence_open)
    declared = [
        line.strip()
        for line in text[fence_open:fence_close].splitlines()
        if line.strip()
    ]
    assert len(declared) == 10, f"§7 no longer lists ten fields: {declared}"

    ledger = SkillGrowthStore(engine)
    await ledger.upsert_skill_capability(skill_id="split")
    payload = await _competence(engine, "split")

    # "Represented" means the key exists AND is not in the unavailable list.
    represented = [
        field
        for field in declared
        if field in payload and field not in payload["unavailable_fields"]
    ]
    missing = [field for field in declared if field not in represented]

    assert represented == [
        "skill_id",
        "trial_count",
        "success_count",
        "failure_count",
        "partial_success_count",
        "known_limits",
        "last_verified_at",
        "status",
    ], f"the represented set changed: {represented}"
    assert missing == ["environment_profile", "calibration_error"], (
        f"the missing set changed: {missing} -- if this is intentional, the"
        " docstring and this assertion both need updating together"
    )
    # The count in the docstring is 8 of 10; derived, not restated.
    assert len(represented) == 8
    assert len(declared) == 10

    # And the declaration matches: exactly the missing fields are unavailable.
    assert sorted(payload["unavailable_fields"]) == sorted(missing)
