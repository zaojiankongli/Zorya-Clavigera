from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

CLAIM_THRESHOLD = 0.6

# Skill-derived capabilities live in their own namespace so a learned skill can
# never shadow (or be shadowed by) a built-in capability name: the two fact
# sources stay separately addressable, which is the whole point of keeping
# ``SkillFileStore`` (operation knowledge) and this ledger (competence) apart.
SKILL_CAPABILITY_PREFIX = "skill:"


def skill_capability_name(skill_id: str) -> str:
    """The capability *name* a learned skill is registered under."""
    return f"{SKILL_CAPABILITY_PREFIX}{skill_id}"


# §12 activity outcome -> trial outcome. Declared in full and looked up by name,
# for the same reason ``activity_kinds.ARTIFACT_KIND_FOR_ACTIVITY`` is: a default
# is how the original "always note" bug looked. An outcome with no declared
# trial reading must refuse loudly rather than quietly count as a failure --
# "I cannot tell what this means for her competence" and "she failed" are
# different claims, and only one of them is honest here.
#
# ``blocked`` maps to nothing on purpose. A blocked attempt says the *world*
# stopped the work (budget/privacy/authorisation/preemption), which is not
# evidence about her ability, and §7's competence is a claim about ability.
# Counting an external constraint as a failure is how a companion learns to
# under-rate herself for reasons that were never hers.
TRIAL_OUTCOME_FOR_ACTIVITY: dict[str, str] = {
    "artifact_created": "success",
    "no_meaningful_progress": "fail",
}


class UnmappableOutcomeError(ValueError):
    """An activity outcome with no declared competence reading."""


def trial_outcome_for(activity_outcome: str) -> str:
    """The trial outcome an activity result counts as.

    Raises :class:`UnmappableOutcomeError` for outcomes that are deliberately
    not evidence about her ability (``blocked``) or belong to classes no
    consumer can decide yet (``knowledge_candidate``/``question_opened``/
    ``goal_progress``/``goal_completed``).
    """
    try:
        return TRIAL_OUTCOME_FOR_ACTIVITY[activity_outcome]
    except KeyError:
        raise UnmappableOutcomeError(
            f"activity outcome is not evidence of ability: {activity_outcome}"
        ) from None


#: Recorded when a capability has no declared parameters at all.
#:
#: This is deliberately **not** ``""``. ``fingerprint_parameters`` hashes a real
#: (if empty) schema to ``""``, so overloading ``""`` to also mean "nothing was
#: ever declared" makes the two indistinguishable and puts a freshly learned
#: skill in the *revocation* bucket: `capability_drift(recorded="")` is True, so
#: the first `revalidate_schema` against any real tool schema would suspend a
#: skill that was never verified against anything. A word keeps the two states
#: separable in the column, in `capability_drift`, and in a grep.
NO_PARAMETERS_FINGERPRINT = "no-declared-parameters"

#: How many consecutive failures suspend a capability (spec §10 "连续失败").
#:
#: Three, not one: a single failure is the most likely outcome of trying
#: something for the first time, and suspending on it would revoke skills that
#: were merely new. Three is also few enough to act well before an unbounded
#: run of failures. A ``partial`` trial breaks the streak (see
#: :meth:`SkillGrowthStore.consecutive_failures`).
FAILURE_STREAK_LIMIT = 3


def fingerprint_parameters(parameters: Any) -> str:
    """A stable content hash of a tool's declared ``parameters`` schema.

    Canonical JSON (sorted keys) rather than raw text, so re-indenting or
    re-ordering keys in the source is not mistaken for a contract change --
    the point is to detect a *different contract*, not a different file.

    An absent/empty schema is a real shape and hashes to
    :data:`NO_PARAMETERS_FINGERPRINT` rather than ``""``, so "she declared
    nothing" stays distinct from "a schema was recorded and it differed".
    """
    if not parameters:
        return NO_PARAMETERS_FINGERPRINT
    canonical = json.dumps(parameters, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def fingerprint_skill_body(*, content: str, name: str = "", description: str = "") -> str:
    """A stable hash of a skill's *steps*, for §10's "新步骤覆盖旧能力" rule.

    Separate from :func:`fingerprint_parameters` on purpose: that one hashes a
    **tool's** declared contract, this one hashes **her own** procedure. They
    detect different events (a tool changing under her vs. her rewriting how she
    does something) and must not share a column, or a tool upgrade and a re-learn
    would be indistinguishable in the drift read.

    Whitespace at the edges is normalised because ``write`` strips it before
    persisting; a trailing newline is not a change of procedure. Interior
    formatting is left alone -- it is part of the steps' text.
    """
    canonical = "\n".join(
        (str(name).strip(), str(description).strip(), str(content).strip())
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def capability_drift(*, recorded: str | None, current: str | None) -> bool:
    """Whether a capability's recorded schema differs from the live one (§10).

    Drift semantics, deliberately narrow:

    - A capability with **no recorded fingerprint** has **not** drifted. Two
      spellings reach this state and both must be exempt: ``None`` (a row from
      before this column existed) and :data:`NO_PARAMETERS_FINGERPRINT` (a
      capability that declared no parameters). Claiming otherwise would suspend
      every pre-existing capability on first read, and would suspend every
      learned skill on first check -- a mass revocation dressed up as a safety
      check. Detection becomes live once a real schema is recorded.
    - Identical fingerprints: no drift.
    - Anything else, *including* a live schema that went absent: drift. A
      capability whose declared contract disappeared is exactly the "tool
      schema change" §10 asks to suspend on, not a reason to keep claiming.
    """
    if recorded is None or recorded == NO_PARAMETERS_FINGERPRINT:
        # Never verified against anything: there is nothing to have drifted
        # from. The alternative -- treating "never recorded" as a schema that
        # differs from today's -- suspends on the first check, which is the
        # mass revocation this branch exists to prevent.
        return False
    return recorded != (current or NO_PARAMETERS_FINGERPRINT)




def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class SkillGrowthStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def register_capability(
        self, *, name: str, version: str = "1", risk: str = "low", enabled: bool = False
    ) -> dict[str, Any]:
        cid = str(uuid.uuid4())
        status = "enabled" if enabled else "disabled"
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO capabilities
                        (capability_id, name, version, status, risk, created_at)
                    VALUES (:id, :n, :v, :s, :r, :ts)
                    """
                ),
                {
                    "id": cid,
                    "n": name,
                    "v": version,
                    "s": status,
                    "r": risk,
                    "ts": _utc_now(),
                },
            )
        return {
            "capability_id": cid,
            "name": name,
            "version": version,
            "status": status,
            "risk": risk,
        }

    async def set_status(self, capability_id: str, status: str) -> None:
        if status not in {"disabled", "enabled", "deprecated"}:
            raise ValueError("invalid status")
        async with self._engine.begin() as conn:
            await conn.execute(
                text("UPDATE capabilities SET status = :s WHERE capability_id = :id"),
                {"s": status, "id": capability_id},
            )

    async def retire_skill_capability(self, skill_id: str) -> dict[str, Any]:
        """Remove a learned skill's ledger rows; returns what was removed (§12 retire_skill).

        Deleting the file alone would leave the capability behind, and
        ``list_capabilities`` would keep reporting a skill whose body is gone --
        a row asserting an ability with no operational knowledge behind it.
        A capability that cannot be exercised must not stay listed as one.

        Trials and the competence profile go with it. Keeping them would let a
        later re-learn of the *same id* inherit the old confidence: she would
        re-save a skill and instantly appear to have re-earned a verdict she
        never re-demonstrated. Re-learning starts from zero evidence, which is
        what "retire" has to mean to be worth anything.

        Idempotent: retiring an unknown skill removes nothing and says so.
        """
        name = skill_capability_name(skill_id)
        async with self._engine.begin() as conn:
            ids = [
                str(r[0])
                for r in (
                    await conn.execute(
                        text("SELECT capability_id FROM capabilities WHERE name = :n"),
                        {"n": name},
                    )
                ).all()
            ]
            if not ids:
                return {"skill_id": skill_id, "name": name, "removed": 0, "found": False}
            for cid in ids:
                await conn.execute(
                    text("DELETE FROM skill_trials WHERE capability_id = :id"), {"id": cid}
                )
                await conn.execute(
                    text("DELETE FROM competence_profiles WHERE capability_id = :id"), {"id": cid}
                )
            await conn.execute(text("DELETE FROM capabilities WHERE name = :n"), {"n": name})
        return {"skill_id": skill_id, "name": name, "removed": len(ids), "found": True}

    async def set_status_by_name(self, name: str, status: str) -> int:
        """Retarget every row sharing ``name``; returns how many were touched.

        Name-level (not id-level) on purpose: :meth:`capability_enabled` reads
        "any row for this name is enabled", so drift/revocation decisions -- and
        the tool-visibility gate that consumes them -- are expressed at the same
        granularity the gate reads. Touching zero rows is a legitimate answer
        (nothing registered under that name) and must stay visible to callers.
        """
        if status not in {"disabled", "enabled", "deprecated"}:
            raise ValueError("invalid status")
        async with self._engine.begin() as conn:
            result = await conn.execute(
                text("UPDATE capabilities SET status = :s WHERE name = :n"),
                {"s": status, "n": name},
            )
        return int(result.rowcount or 0)

    async def upsert_skill_capability(
        self,
        *,
        skill_id: str,
        risk: str = "medium",
        parameters: Any = None,
        body_fingerprint: str | None = None,
    ) -> dict[str, Any]:
        """Bridge one learned skill into the competence ledger (idempotent).

        ``SkillFileStore`` answers "how does she do this"; this ledger answers
        "may she claim she can". Without this bridge a skill written through
        ``skill_write`` was invisible to :meth:`claim_can_do` forever -- the two
        fact sources never met (c4-skill-growth §1.3 kept them unmerged; this
        keeps the tables separate while joining the *facts*).

        Re-writing a skill must not accumulate rows: the file is the single
        source of truth for the skill's existence, so the row is keyed by the
        derived name and **re-pointed** instead of re-inserted. Duplicate rows
        would not be caught by ``capability_enabled`` (it counts "any enabled"),
        but they would inflate ``list_capabilities`` and make a later
        ``set_status_by_name`` look like it changed several distinct abilities.

        Registered ``disabled`` on purpose: knowing the steps is not evidence of
        being able to do them, so claiming stays behind :data:`CLAIM_THRESHOLD`
        and a real :meth:`record_trial`. Admitting a skill is not admitting
        competence.

        ``body_fingerprint`` is the **steps' own** hash, and it is what makes
        §10's "不能静默用新步骤覆盖旧能力" true. Without it, re-saving the same
        ``skill_id`` with different steps kept the old confidence and the old
        ``enabled`` status: she could claim an ability at 0.95 earned by steps
        she no longer had, because nothing compared the new body to the old one.
        When it changes, the accumulated evidence is **withdrawn** (see below) --
        the steps that earned it are gone, so the evidence no longer applies.

        Omitting it (``None``) means "the caller cannot tell me the body
        changed" and preserves the old behaviour, so this stays backward
        compatible for callers that only track existence.
        """
        name = skill_capability_name(skill_id)
        fingerprint = fingerprint_parameters(parameters)
        now = _utc_now()
        async with self._engine.begin() as conn:
            existing = (
                await conn.execute(
                    text(
                        "SELECT capability_id, body_fingerprint FROM capabilities "
                        "WHERE name = :n ORDER BY created_at, capability_id LIMIT 1"
                    ),
                    {"n": name},
                )
            ).first()
            if existing is not None:
                cid = str(existing[0])
                recorded_body = existing[1]
                # §10: the steps an accumulated verdict was earned against.
                # `None` on either side means "cannot compare" (pre-migration
                # row, or a caller that does not track the body) and is NOT a
                # change -- the same reading `capability_drift` gives a NULL
                # fingerprint, for the same reason: a mass withdrawal dressed up
                # as a safety check is worse than no check.
                body_changed = (
                    body_fingerprint is not None
                    and recorded_body is not None
                    and str(recorded_body) != body_fingerprint
                )
                if body_changed:
                    # Withdraw the evidence, not the skill. The row is kept (the
                    # skill still exists and is still readable) but it goes back
                    # to `disabled` with its trials and confidence gone: those
                    # were earned by steps that no longer exist, so carrying them
                    # forward would let her claim the *new* steps on the *old*
                    # proof. This is the one place re-saving is allowed to touch
                    # status, and it only ever tightens.
                    await conn.execute(
                        text("DELETE FROM skill_trials WHERE capability_id = :id"),
                        {"id": cid},
                    )
                    await conn.execute(
                        text("DELETE FROM competence_profiles WHERE capability_id = :id"),
                        {"id": cid},
                    )
                    await conn.execute(
                        text(
                            "UPDATE capabilities SET risk = :r, "
                            "parameters_fingerprint = :f, body_fingerprint = :b, "
                            "status = 'disabled' WHERE capability_id = :id"
                        ),
                        {"r": risk, "f": fingerprint, "b": body_fingerprint, "id": cid},
                    )
                    return {
                        "capability_id": cid,
                        "name": name,
                        "version": "1",
                        "status": "disabled",
                        "risk": risk,
                        "created": False,
                        "body_changed": True,
                        "evidence_withdrawn": True,
                    }
                # Risk is refreshed from the caller (a skill can be re-saved
                # with a different declared risk); status/version are left
                # alone so re-saving never silently repairs or revokes a
                # competence decision made elsewhere. The fingerprint IS
                # refreshed: it records "the contract this skill was last seen
                # against", so a changed declaration must move it or the drift
                # read would compare today's schema to a stale hash and stay
                # silent -- the exact failure the column exists to catch.
                await conn.execute(
                    text(
                        "UPDATE capabilities SET risk = :r, "
                        "parameters_fingerprint = :f, "
                        "body_fingerprint = COALESCE(:b, body_fingerprint) "
                        "WHERE capability_id = :id"
                    ),
                    {"r": risk, "f": fingerprint, "b": body_fingerprint, "id": cid},
                )
                return {
                    "capability_id": cid,
                    "name": name,
                    "version": "1",
                    "status": None,
                    "risk": risk,
                    "created": False,
                    "body_changed": False,
                    "evidence_withdrawn": False,
                }
            cid = str(uuid.uuid4())
            await conn.execute(
                text(
                    """
                    INSERT INTO capabilities
                        (capability_id, name, version, status, risk, created_at,
                         parameters_fingerprint, body_fingerprint)
                    VALUES (:id, :n, '1', 'disabled', :r, :ts, :f, :b)
                    """
                ),
                {
                    "id": cid,
                    "n": name,
                    "r": risk,
                    "ts": now,
                    "f": fingerprint,
                    "b": body_fingerprint,
                },
            )
        return {
            "capability_id": cid,
            "name": name,
            "version": "1",
            "status": "disabled",
            "risk": risk,
            "created": True,
            "body_changed": False,
            "evidence_withdrawn": False,
        }

    async def capability_for_skill(self, skill_id: str) -> dict[str, Any] | None:
        """The ledger row for one learned skill, or None when it has none.

        Used by read surfaces to tell "she learned this" apart from "she may
        claim it"; the two are different answers and must not be collapsed.
        """
        name = skill_capability_name(skill_id)
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT c.capability_id, c.name, c.version, c.status, c.risk, "
                        "p.confidence "
                        "FROM capabilities c "
                        "LEFT JOIN competence_profiles p "
                        "ON p.capability_id = c.capability_id "
                        "WHERE c.name = :n "
                        "ORDER BY c.created_at, c.capability_id LIMIT 1"
                    ),
                    {"n": name},
                )
            ).first()
        if row is None:
            return None
        confidence = None if row[5] is None else float(row[5])
        return {
            "capability_id": row[0],
            "name": row[1],
            "version": row[2],
            "status": row[3],
            "risk": row[4],
            "confidence": confidence,
            "can_claim": (
                row[3] == "enabled" and confidence is not None and confidence >= CLAIM_THRESHOLD
            ),
        }

    async def consecutive_failures(self, capability_id: str) -> int:
        """How many of the most recent trials failed in a row (§10).

        Walks ``skill_trials`` newest-first and stops at the first non-failure.
        ``partial`` deliberately **breaks** a failure run: a partial success is
        evidence she can sometimes do it, which is a different situation from
        repeated outright failure, and a trigger that ignored it would revoke a
        skill the moment she started making progress.

        Ordered by ``created_at``, then by **insertion order**: ``rowid`` DESC.
        Two trials recorded in the same instant must still be ordered by which
        came first, or the count changes between two identical reads.

        ``trial_id`` was the first tiebreak and it is wrong. ``trial_id`` is a
        random UUID, so when ``created_at`` ties (measured: ``_utc_now()``
        returns the *same* value for back-to-back calls) ordering by it is
        ordering by random string. Verified directly: three trials sharing one
        timestamp, inserted ``aaa, bbb, ccc``, come back ``ccc, bbb, aaa`` --
        which happens to look right for that input and is unrelated to the real
        sequence for any other. ``test_consecutive_failures_suspend_an_enabled_
        capability`` failed on this in a full run and passed alone, which is what
        a wrong-but-stable order looks like from outside.

        ``rowid`` is correct here because ``skill_trials`` is a normal rowid
        table (``trial_id TEXT PRIMARY KEY`` is not ``WITHOUT ROWID``), and
        rowids are assigned monotonically on insert. It is used as a tiebreak
        only -- ``created_at`` still leads, so the order stays right if rowids
        are ever reused after a delete.
        """
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT outcome FROM skill_trials WHERE capability_id = :id "
                        "ORDER BY created_at DESC, rowid DESC"
                    ),
                    {"id": capability_id},
                )
            ).all()
        streak = 0
        for (outcome,) in rows:
            if str(outcome) != "fail":
                break
            streak += 1
        return streak

    async def suspend_on_failure_streak(self, capability_id: str) -> dict[str, Any]:
        """Suspend a capability after :data:`FAILURE_STREAK_LIMIT` failures in a row (§10).

        §10 lists "连续失败" among the changes that move a Skill to
        degraded/suspended. Competence already fell with each failure, but
        *falling* is not *suspended*: confidence decays asymptotically toward 0
        and never crosses a line on its own, and a skill the user enabled could
        go on being claimed through an unbounded run of failures as long as the
        average held up. This is the explicit revocation the spec asks for.

        Deliberately **only** called after a recorded failure, and it never
        re-enables anything: recovery is the user's call (:meth:`set_skill_enabled`)
        plus fresh evidence, not something a later success silently reverses.
        Returns a reading either way, so "checked, still fine" stays
        distinguishable from "never checked".
        """
        streak = await self.consecutive_failures(capability_id)
        if streak < FAILURE_STREAK_LIMIT:
            return {
                "capability_id": capability_id,
                "consecutive_failures": streak,
                "suspended": False,
            }
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text("SELECT name FROM capabilities WHERE capability_id = :id"),
                    {"id": capability_id},
                )
            ).first()
            if row is None:
                return {
                    "capability_id": capability_id,
                    "consecutive_failures": streak,
                    "suspended": False,
                    "known": False,
                }
            name = str(row[0])
            result = await conn.execute(
                text("UPDATE capabilities SET status = 'disabled' WHERE name = :n"),
                {"n": name},
            )
        return {
            "capability_id": capability_id,
            "name": name,
            # Every version sharing the name goes, matching how the visibility
            # gate and set_status_by_name already read "this ability".
            "suspended": True,
            "consecutive_failures": streak,
            "updated": int(result.rowcount or 0),
        }

    async def record_trial(
        self, *, capability_id: str, outcome: str, note: str = ""
    ) -> dict[str, Any]:
        if outcome not in {"success", "fail", "partial"}:
            raise ValueError("invalid outcome")
        now = _utc_now()
        tid = str(uuid.uuid4())
        delta = 0.15 if outcome == "success" else -0.2 if outcome == "fail" else 0.02
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO skill_trials
                        (trial_id, capability_id, outcome, note, created_at)
                    VALUES (:t, :c, :o, :n, :ts)
                    """
                ),
                {"t": tid, "c": capability_id, "o": outcome, "n": note, "ts": now},
            )
            row = (
                await conn.execute(
                    text("SELECT confidence FROM competence_profiles WHERE capability_id = :id"),
                    {"id": capability_id},
                )
            ).first()
            conf = (
                max(0.0, min(1.0, float(row[0]) + delta))
                if row
                else max(0.0, min(1.0, 0.5 + delta))
            )
            if row is None:
                await conn.execute(
                    text(
                        """
                        INSERT INTO competence_profiles
                            (capability_id, confidence, last_calibrated_at)
                        VALUES (:id, :c, :ts)
                        """
                    ),
                    {"id": capability_id, "c": conf, "ts": now},
                )
            else:
                await conn.execute(
                    text(
                        "UPDATE competence_profiles SET confidence = :c, "
                        "last_calibrated_at = :ts WHERE capability_id = :id"
                    ),
                    {"c": conf, "ts": now, "id": capability_id},
                )
        reading: dict[str, Any] = {
            "trial_id": tid,
            "capability_id": capability_id,
            "outcome": outcome,
            "confidence": conf,
            # Always present, for every outcome, so a caller never has to know
            # which outcomes carry them. A success or partial can only break a
            # streak, so it reports the streak as it now stands (0 by
            # construction) and `suspended: False` -- the same shape, different
            # values. Returning these keys conditionally made `reading["suspended"]`
            # a KeyError on a partial, which is how a caller discovers the
            # contract was never a contract.
            "consecutive_failures": 0,
            "suspended": False,
        }
        if outcome == "fail":
            # §10's "连续失败" trigger. Evaluated only after a failure: a success
            # or partial can only break a streak, never start one, so there is
            # nothing to check. The suspension is reported on the trial that
            # caused it -- a revocation the caller cannot see is how a skill
            # goes silent with no explanation.
            streak = await self.suspend_on_failure_streak(capability_id)
            reading["consecutive_failures"] = streak["consecutive_failures"]
            reading["suspended"] = streak["suspended"]
        return reading

    async def revalidate_schema(self, *, capability_id: str, parameters: Any) -> dict[str, Any]:
        """Suspend a capability whose tool contract moved under it (§10).

        Compares the recorded fingerprint against the live declaration and, on
        drift, moves the row to ``disabled`` -- the spec's degraded/suspended
        state, expressed with the status vocabulary this table already has
        rather than by inventing a second one. ``capability_enabled`` then
        fails closed, so any tool gated on this capability disappears from the
        model's schema in the same turn: the suspension is real, not a note.

        Returns a reading either way. Silence would make "checked and fine"
        indistinguishable from "never checked", which is the failure mode the
        fingerprint column exists to end.
        """
        current = fingerprint_parameters(parameters)
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT name, status, parameters_fingerprint "
                        "FROM capabilities WHERE capability_id = :id"
                    ),
                    {"id": capability_id},
                )
            ).first()
            if row is None:
                return {
                    "capability_id": capability_id,
                    "drifted": False,
                    "known": False,
                    "status": None,
                }
            name, status, recorded = str(row[0]), str(row[1]), row[2]
            drifted = capability_drift(
                recorded=None if recorded is None else str(recorded), current=current
            )
            if drifted and status != "disabled":
                await conn.execute(
                    text("UPDATE capabilities SET status = 'disabled' WHERE capability_id = :id"),
                    {"id": capability_id},
                )
                status = "disabled"
        return {
            "capability_id": capability_id,
            "name": name,
            "drifted": drifted,
            "known": True,
            "status": status,
            "recorded_fingerprint": None if recorded is None else str(recorded),
            "current_fingerprint": current,
        }

    async def competence(self, capability_id: str) -> float | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT confidence FROM competence_profiles WHERE capability_id = :id"),
                    {"id": capability_id},
                )
            ).first()
        return float(row[0]) if row else None

    async def record_activity_outcome(
        self, *, capability_id: str, activity_outcome: str, note: str = ""
    ) -> dict[str, Any]:
        """Score one real activity result against a capability's competence.

        This is the write that makes §7 real: ``record_trial`` existed but had
        no production caller, so confidence never moved and every "she can do
        this" statement stayed a hardcoded false. The caller names the
        capability explicitly -- ``activity_kind`` (reading/story/...) and
        ``skill_id`` are orthogonal closed sets with no wire between them, so
        inventing a mapping here would assert a relationship the domain does
        not have.

        Unmappable outcomes raise (:class:`UnmappableOutcomeError`) instead of
        scoring: a ``blocked`` attempt is the world refusing, not her failing.
        """
        trial = trial_outcome_for(activity_outcome)
        recorded = await self.record_trial(
            capability_id=capability_id,
            outcome=trial,
            note=note or f"activity:{activity_outcome}",
        )
        recorded["activity_outcome"] = activity_outcome
        return recorded

    async def set_skill_enabled(self, skill_id: str, *, enabled: bool) -> dict[str, Any]:
        """Let the user admit or withdraw one learned skill (§6 step 7, §15).

        §6 says a skill reaches ``enabled`` when it "满足能力门槛**且用户启用**".
        The ledger only ever implemented the first half: ``upsert_skill_capability``
        registers every learned skill ``disabled`` (correct -- knowing the steps
        is not evidence of doing them), but nothing in production ever turned one
        on. So ``claim_can_do`` was permanently False for every learned skill and
        the whole lifecycle stalled at "draft".

        This is the user-enablement half, and it is deliberately **only** that
        half: turning a skill on does *not* make her able to claim it. The claim
        verdict is still ``status == "enabled" AND confidence >= CLAIM_THRESHOLD``
        (:meth:`claim_can_do`), so enabling a skill she has never practised
        yields ``status=enabled, can_claim=False`` -- an honest "I have this
        procedure, but I have not shown I can do it".

        That split is the point of the two columns: collapsing them would let
        the user's click alone manufacture a competence claim, which §7 forbids
        ("不能因模型知道步骤就说自己会"). The returned reading says which half is
        still missing, so a surface can explain the gap rather than show a dead
        toggle.
        """
        name = skill_capability_name(skill_id)
        status = "enabled" if enabled else "disabled"
        updated = await self.set_status_by_name(name, status)
        row = await self.capability_for_skill(skill_id)
        conf = await self.competence(str(row["capability_id"])) if row else None
        return {
            "skill_id": skill_id,
            "name": name,
            "enabled": enabled,
            "updated": updated,
            # A no-op must stay visible: enabling something never registered is
            # not a success, and saying "ok" would make a dead control invisible.
            "applied": updated > 0,
            "confidence": conf,
            # Stated explicitly so the surface never has to re-derive the rule.
            "can_claim": enabled and conf is not None and conf >= CLAIM_THRESHOLD,
            "needs_practice": enabled and (conf is None or conf < CLAIM_THRESHOLD),
        }

    async def claim_can_do(self, capability_id: str) -> bool:
        """Never claim ability without verified trials."""
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT status FROM capabilities WHERE capability_id = :id"),
                    {"id": capability_id},
                )
            ).first()
        if row is None or row[0] != "enabled":
            return False
        conf = await self.competence(capability_id)
        return conf is not None and conf >= CLAIM_THRESHOLD

    async def capability_enabled(self, name: str) -> bool:
        """Is the capability registered under ``name`` currently enabled?

        Fail-closed by design (spec capability-skill-growth-v1 §3: capabilities
        come from the registry, never from the model's self-report): an
        unregistered or non-enabled name is ``False``. This is the visibility
        gate for tools bound to a capability -- distinct from
        :meth:`claim_can_do`, which additionally demands verified competence
        before she may *claim* the ability in words.

        Versioned rows share a name (re-registration inserts a new row), so
        the semantics are "any registered row for this name is enabled" --
        deterministic regardless of row order or version count.
        """
        async with self._engine.connect() as conn:
            count = (
                await conn.execute(
                    text(
                        "SELECT COUNT(*) FROM capabilities "
                        "WHERE name = :n AND status = 'enabled'"
                    ),
                    {"n": name},
                )
            ).scalar_one()
        return int(count) > 0

    async def list_capabilities(self) -> list[dict[str, Any]]:
        """Every registered capability, with its claim verdict.

        ``confidence``/``can_claim`` are included because the ledger's whole
        point is that "she learned it" and "she may claim it" are different
        answers (spec §7). A list that reported only ``status`` would show a
        learned skill as merely ``disabled`` and hide *why* -- an operator
        could not tell "no trials yet" from "trials went badly", and neither
        from "never verified".

        One query, not N+1: ``competence_profiles`` is LEFT JOINed, and the
        verdict is computed from the same columns the per-capability methods
        read (``claim_can_do`` additionally demands ``status='enabled'``).
        """
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT c.capability_id, c.name, c.version, c.status, c.risk, "
                        "p.confidence "
                        "FROM capabilities c "
                        "LEFT JOIN competence_profiles p "
                        "ON p.capability_id = c.capability_id "
                        "ORDER BY c.created_at, c.capability_id"
                    )
                )
            ).all()
        out: list[dict[str, Any]] = []
        for r in rows:
            confidence = None if r[5] is None else float(r[5])
            out.append(
                {
                    "capability_id": r[0],
                    "name": r[1],
                    "version": r[2],
                    "status": r[3],
                    "risk": r[4],
                    "confidence": confidence,
                    # Mirrors claim_can_do exactly: enabled AND measured past
                    # the threshold. Unmeasured is not a claim.
                    "can_claim": (
                        r[3] == "enabled"
                        and confidence is not None
                        and confidence >= CLAIM_THRESHOLD
                    ),
                }
            )
        return out

    async def explain_skill_limit(self, skill_id: str) -> dict[str, Any]:
        """Why she may not claim this skill -- the reason, not a boolean (spec §12).

        §13 lists the failure mode this exists against, first:

        > 模型知道 API 就宣称有能力。

        A bare ``can_claim: false`` cannot be told apart from "no such skill",
        "never tried", "tried and failed", or "the user switched it off" -- so
        the honest answer ("I have the steps but nothing proves I can do them")
        is indistinguishable from a wrong one ("I can't do that"). This returns
        the *reason* so she can say which.

        The verdict is composed from the same two gates the claim path uses
        (:meth:`claim_can_do`: ``status == 'enabled'`` and
        ``confidence >= CLAIM_THRESHOLD``); it re-derives neither, because an
        explanation that computes its own answer is free to disagree with the
        gate it is explaining.

        ``measured`` distinguishes "never measured" (``None``) from "measured and
        low" (``0.0``) -- the same distinction the rest of the ledger keeps, and
        the one that decides whether the remedy is "go practise" or "this is not
        working".
        """
        record = await self.capability_for_skill(skill_id)
        if record is None:
            return {
                "skill_id": skill_id,
                "known": False,
                "can_claim": False,
                "reason": "unknown_skill",
                "detail": "这个技能没有登记过，所以她不能声称会做。",
                "status": None,
                "confidence": None,
                "measured": False,
                "threshold": CLAIM_THRESHOLD,
                "capability_id": None,
            }

        capability_id = str(record["capability_id"])
        status = str(record["status"])
        confidence = await self.competence(capability_id)
        # The gate's own answer, not a re-implementation of it.
        can_claim = await self.claim_can_do(capability_id)

        if can_claim:
            reason = "ok"
            detail = "有已验证的把握，可以声称会做。"
        elif status != "enabled":
            # Covers both "never enabled" and "suspended after failures": the
            # remedy differs (user enables vs. she must re-earn), so the detail
            # names the streak when there is one.
            streak = await self.consecutive_failures(capability_id)
            if streak >= FAILURE_STREAK_LIMIT:
                reason = "suspended_after_failures"
                detail = f"连续失败 {streak} 次已被停用，需要用户重新启用后再证明。"
            else:
                reason = "not_enabled"
                detail = "技能还没被启用，所以她不能声称会做。"
        elif confidence is None:
            reason = "never_measured"
            detail = "步骤学会了，但一次都没试过，所以没有把握可声称。"
        else:
            reason = "below_threshold"
            detail = (
                f"把握 {confidence:.2f} 低于门槛 {CLAIM_THRESHOLD}，"
                "需要更多成功记录。"
            )

        return {
            "skill_id": skill_id,
            "known": True,
            "can_claim": can_claim,
            "reason": reason,
            "detail": detail,
            "status": status,
            "confidence": confidence,
            # NOT `confidence is not None and confidence > 0`: a measured zero is
            # measured. This is what separates "go practise" from "stop trying
            # this approach".
            "measured": confidence is not None,
            "threshold": CLAIM_THRESHOLD,
            "capability_id": capability_id,
        }

    async def get_competence(
        self, skill_id: str, environment: str | None = None
    ) -> dict[str, Any]:
        """The competence *data* behind the verdict (spec capability-skill-growth-v1 §7, §12).

        ``explain_skill_limit`` answers "may she claim it, and why not"; this answers
        "what does the evidence actually say", which is what a UI needs to render a
        profile instead of a sentence. The two are deliberately separate: this one
        reports numbers and **never composes prose**, so a surface cannot be tempted
        to re-derive the claim verdict from the numbers and disagree with the gate.
        For the same reason it does not return ``can_claim`` -- that would be a
        second implementation of the gate; the numbers it does report are pinned
        against the gate in `tests/test_skill_competence.py` instead. Both branches
        return the same keys, so a caller never branches on the answer.

        **The spec's §7 ``CompetenceProfile`` lists ten fields; eight of them carry
        real data here** (``skill_id``, ``trial_count``, ``success_count``,
        ``failure_count``, ``partial_success_count``, ``known_limits``,
        ``last_verified_at``, ``status``), plus ``confidence`` which §7 does not
        name. ``environment_profile`` is present as a key but is always ``None``;
        ``calibration_error`` is not returned at all. Both are listed in
        ``unavailable_fields`` so a surface greys them out instead of reading a
        default as a measurement. Reading the real schema:
        ``capabilities`` has ``status``/``version``, ``skill_trials`` records one row
        per trial with an ``outcome``, and ``competence_profiles`` holds only
        ``confidence`` and ``last_calibrated_at``. So the counts below are *derived
        from trial history*, not stored counters -- honest, because the trials are
        the evidence. ``known_limits`` is derived too (round 58): the limits a skill
        carries are the states the claim gate refuses for, so they are computed from
        the same fields the verdict uses. Two fields still have no source at all and
        are reported in ``unavailable_fields`` rather than returned as zeros or
        ignored:

        - ``environment_profile``: the schema is single-environment; there is no
          column to key a competence reading by environment, so the ``environment``
          argument is echoed back as *requested* and never used to filter.
        - ``calibration_error``: predates a probability-vs-outcome comparison that
          nothing in the ledger computes. ``0.0`` would claim perfect calibration.

        Returning ``0`` for a `calibration_error` that was never measured would
        make "not represented" look like "measured and clean" -- the same confusion
        ``measured`` exists to prevent for ``confidence``.
        """
        record = await self.capability_for_skill(skill_id)
        if record is None:
            return {
                "skill_id": skill_id,
                "known": False,
                "capability_id": None,
                "status": None,
                "version": None,
                "confidence": None,
                "measured": False,
                "threshold": CLAIM_THRESHOLD,
                "trial_count": 0,
                "success_count": 0,
                "failure_count": 0,
                "partial_success_count": 0,
                "consecutive_failures": 0,
                "last_verified_at": None,
                "requested_environment": environment,
                "environment_profile": None,
                # Named, not zeroed: nothing was measured because nothing is known.
                "unavailable_fields": [
                    "environment_profile",
                    "calibration_error",
                ],
                # `known_limits` IS derivable even here: an unknown skill's limit
                # is that it does not exist. A list, not a None, so both branches
                # return the same shape.
                "known_limits": ["unknown_skill"],
            }

        capability_id = str(record["capability_id"])
        async with self._engine.connect() as conn:
            counts = (
                await conn.execute(
                    text(
                        "SELECT "
                        "COUNT(*), "
                        "SUM(CASE WHEN outcome = 'success' THEN 1 ELSE 0 END), "
                        "SUM(CASE WHEN outcome = 'fail' THEN 1 ELSE 0 END), "
                        "SUM(CASE WHEN outcome = 'partial' THEN 1 ELSE 0 END) "
                        "FROM skill_trials WHERE capability_id = :id"
                    ),
                    {"id": capability_id},
                )
            ).first()
            profile = (
                await conn.execute(
                    text(
                        "SELECT confidence, last_calibrated_at FROM competence_profiles "
                        "WHERE capability_id = :id"
                    ),
                    {"id": capability_id},
                )
            ).first()
        # `SUM` over zero rows is NULL, not 0 -- `COUNT(*)` is the only one that is
        # already an int. Coercing with `or 0` keeps "no trials" from surfacing as
        # None in a numeric field a caller will sum.
        total = int(counts[0] or 0) if counts else 0
        confidence = None if profile is None else float(profile[0])
        streak = await self.consecutive_failures(capability_id)
        return {
            "skill_id": skill_id,
            "known": True,
            "capability_id": capability_id,
            "status": str(record["status"]),
            "version": record.get("version"),
            "confidence": confidence,
            # Same rule as everywhere else in the ledger: a measured zero is
            # measured.
            "measured": confidence is not None,
            "threshold": CLAIM_THRESHOLD,
            "trial_count": total,
            "success_count": int(counts[1] or 0) if counts else 0,
            "failure_count": int(counts[2] or 0) if counts else 0,
            "partial_success_count": int(counts[3] or 0) if counts else 0,
            "consecutive_failures": streak,
            "last_verified_at": None if profile is None else profile[1],
            "requested_environment": environment,
            "environment_profile": None,
            # `known_limits` is DERIVED, not stored: the limits a skill carries
            # are exactly the states the claim gate refuses for, so the set is
            # computed from the same fields the verdict uses. Empty means "no
            # limit currently applies" -- which is a measurement (status enabled,
            # measured, above threshold), distinct from the unknown case above
            # where the whole skill is missing.
            #
            # `environment_profile` and `calibration_error` stay unavailable:
            # they still have no column and nothing computes them, and reporting
            # a derived-but-real list beside them keeps the distinction visible.
            "known_limits": self._known_limits(
                status=str(record["status"]),
                confidence=confidence,
                streak=streak,
                trial_count=total,
            ),
            "unavailable_fields": [
                "environment_profile",
                "calibration_error",
            ],
        }

    @staticmethod
    def _known_limits(
        *, status: str, confidence: float | None, streak: int, trial_count: int
    ) -> list[str]:
        """The limit identifiers that currently apply, in a stable order.

        Mirrors the branches of :meth:`explain_skill_limit` exactly -- an
        explanation that computed its own limits could disagree with the gate it
        explains, so this reuses the same conditions in the same order. Kept as
        a pure function so the mapping is testable without a store.
        """
        limits: list[str] = []
        if status != "enabled":
            if streak >= FAILURE_STREAK_LIMIT:
                limits.append("suspended_after_failures")
            else:
                limits.append("not_enabled")
        if confidence is None:
            if trial_count == 0:
                limits.append("never_measured")
            else:
                # Trials exist but no profile row: the profile was withdrawn
                # (steps changed), which is its own situation -- the evidence is
                # gone rather than absent.
                limits.append("evidence_withdrawn")
        elif confidence < CLAIM_THRESHOLD:
            limits.append("below_threshold")
        return limits
