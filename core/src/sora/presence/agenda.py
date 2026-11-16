"""AgendaStore: the plan view over commitments she already holds (goals-life §7).

Design: docs/compose/spec/agenda-reminder-20261013.md. §7 says it outright:
"Agenda is not a second authority for Goal, only a plan view" -- so this
module creates no table of its own. It projects two things that already
carry lineage:

  * ``prospective_intentions`` (open rows) -- the commitments a turn recorded,
    each with ``due_at`` and (when extracted from evidence) a source.
  * ``project_next_steps`` of active projects -- next steps with their own
    ``source_evidence_id``.

A projection rather than a new table for three reasons: a new table would
need its own row in ``cognition/sources.py`` SOURCE_PROPAGATION_RULES or
forgetting the evidence would leave the agenda row behind (A1's boundary
punched from a new direction); the rows to read already exist; and the
intention query already had window semantics.

``expire_overdue`` closes a real gap rather than adding a feature: an
intention whose due time passed the grace window stays ``open`` until the
user says something, because the only expiry path ran inside ``propose()``.
Past the window it can never be reminded again -- ``propose()`` marks every
overdue row expired at once, so the commitment disappears without anyone
having seen it. The grace is ``life_loop.DEFAULT_DUE_GRACE`` (one day):
one constant, so "how late is late" has one answer.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.ports.clock import DUE_GRACE, Clock, SystemClock

# The store has no interruptibility column, and inventing a value would be
# a fiction about her state (same discipline as FaceSpec window metadata in
# context-compaction §1.5). Every projected row is therefore interruptible
# and says so by constant, not by claim about the data.
INTERRUPTIBLE = "interruptible"

# How an item's timing is expressed: intentions carry a real due time,
# next steps only record when they were last updated (an idle measure).
TIMING_DUE = "due"
TIMING_IDLE = "idle"

# Bound on the projected rows: the same ceiling the life-loop producers use,
# so a large backlog cannot turn one card read into an unbounded scan.
#
# The bound stays. What changed is that the payload now ADMITS it: `count` is
# the true total (a separate COUNT, not the length of the clipped list) and
# `shown` is how many were actually returned. Before, a 60-commitment backlog
# reported `count: 50` -- a plan view that under-reports its own contents is
# lying by omission, and the shell had no field to notice it with.
_VIEW_LIMIT = 50


def _utc_now() -> datetime:
    return datetime.now(UTC)


class AgendaStore:
    """Read-only plan view plus the overdue-close path (§7)."""

    def __init__(self, engine: AsyncEngine, *, clock: Clock | None = None) -> None:
        self._engine = engine
        self._clock = clock or SystemClock()

    def _now(self) -> datetime:
        return self._clock.now()

    async def view(self, *, now: datetime | None = None) -> dict[str, Any]:
        """Project open commitments; never writes.

        Returns ``items`` (at most ``_VIEW_LIMIT`` per kind), ``count`` (the
        TRUE total of both kinds, independent of the cap), ``shown`` (how many
        were actually returned), and ``now``. ``count > shown`` is the
        truncation signal: the card is shorter than the plan, and the shell
        can say "还有 N 条" instead of reading the cap as the whole plan.

        Both halves require their own ``source_evidence_id``: an item without
        lineage cannot be retired when its evidence is forgotten (A1), and
        showing it would advertise a loop the system cannot close.
        """
        now = now or self._now()
        now_iso = now.isoformat()
        async with self._engine.connect() as conn:
            # Every OPEN row is projected, overdue ones included. Filtering
            # ``due_at >= now`` here would be the old hole wearing a new hat:
            # a commitment past its window would vanish from the card before
            # the sweep could close it, so the sweep would report closing
            # nothing and the user would never learn it was missed. The sweep
            # is what decides an overdue row is gone; until then it is still
            # an open commitment and belongs on the plan.
            #
            # ``ORDER BY ... , <id>`` closes the sort: without a tiebreak,
            # undated intentions (``due_at IS NULL`` sorts them last as a
            # group) come back in SQLite's scan order, so WHICH rows the LIMIT
            # drops depends on storage order. That is the "refresh the page and
            # she changed her mind" shape activity_autonomy already fixed for
            # candidates; the same (last_sort_key, id) discipline applies here.
            intentions = (
                await conn.execute(
                    text(
                        """
                        SELECT intention_id, cue, action, due_at, source_evidence_id,
                               created_at, followed_up_at
                        FROM prospective_intentions
                        WHERE status = 'open' AND source_evidence_id IS NOT NULL
                        ORDER BY due_at IS NULL, due_at, intention_id
                        LIMIT :lim
                        """
                    ),
                    {"lim": _VIEW_LIMIT},
                )
            ).mappings().all()
            intention_total = (
                await conn.execute(
                    text(
                        """
                        SELECT COUNT(*) FROM prospective_intentions
                        WHERE status = 'open' AND source_evidence_id IS NOT NULL
                        """
                    )
                )
            ).scalar_one()
            steps = (
                await conn.execute(
                    text(
                        """
                        SELECT ns.next_step_id, ns.project_id, p.title, ns.text,
                               ns.source_evidence_id, ns.updated_at, p.owner
                        FROM project_next_steps AS ns
                        JOIN shared_projects AS p ON p.project_id = ns.project_id
                        WHERE p.status = 'active'
                          AND ns.status IN ('proposed', 'ready', 'waiting')
                          AND ns.source_evidence_id IS NOT NULL
                        ORDER BY ns.updated_at, ns.next_step_id
                        LIMIT :lim
                        """
                    ),
                    {"lim": _VIEW_LIMIT},
                )
            ).mappings().all()
            step_total = (
                await conn.execute(
                    text(
                        """
                        SELECT COUNT(*) FROM project_next_steps AS ns
                        JOIN shared_projects AS p ON p.project_id = ns.project_id
                        WHERE p.status = 'active'
                          AND ns.status IN ('proposed', 'ready', 'waiting')
                          AND ns.source_evidence_id IS NOT NULL
                        """
                    )
                )
            ).scalar_one()
        items: list[dict[str, Any]] = []
        for row in intentions:
            items.append(
                {
                    "kind": "intention",
                    "id": str(row["intention_id"]),
                    "title": str(row["cue"]),
                    "action": str(row["action"]),
                    "due_at": row["due_at"],
                    "updated_at": None,
                    # The age of an undated promise is what makes "later" mean
                    # something: asking about a plan recorded an hour ago is
                    # not a recollection (P-128).
                    "created_at": row["created_at"],
                    "followed_up_at": row["followed_up_at"],
                    "source_evidence_id": str(row["source_evidence_id"]),
                    "interruptibility": INTERRUPTIBLE,
                    "timing": TIMING_DUE,
                }
            )
        for row in steps:
            items.append(
                {
                    "kind": "next_step",
                    "id": str(row["next_step_id"]),
                    "title": str(row["text"] or ""),
                    "action": None,
                    "due_at": None,
                    "updated_at": str(row["updated_at"]),
                    "source_evidence_id": str(row["source_evidence_id"]),
                    "interruptibility": INTERRUPTIBLE,
                    "timing": TIMING_IDLE,
                    "project_id": str(row["project_id"]),
                    "project_title": str(row["title"] or ""),
                    "owner": str(row["owner"] or ""),
                }
            )
        # Undated intentions sort last among their own kind; the two kinds
        # stay grouped so the card reads as "commitments, then next steps"
        # rather than an interleaving that hides which is which.
        items.sort(key=lambda item: (0 if item["kind"] == "intention" else 1,))
        # `count` is the TRUE total, `shown` is what was actually returned.
        # Reporting len(items) as `count` made a 60-commitment backlog look
        # like exactly 50 -- and the shell, holding only `count`, had no way
        # to notice the cap. Two numbers say what one could not: the difference
        # between them is the part the card is not showing.
        total = int(intention_total) + int(step_total)
        return {
            "items": items,
            "count": total,
            "shown": len(items),
            "now": now_iso,
        }

    async def expire_overdue(self, *, now: datetime | None = None) -> list[str]:
        """Close intentions whose due time passed the grace window.

        Returns the closed ids so a caller can account for the miss instead
        of letting it vanish silently. Idempotent: the second call finds no
        row still matching ``status='open'``.

        The grace is ``ports.clock.DUE_GRACE`` rather than a local constant:
        one definition of "how late is late", so the reminder producer and
        this sweep can never disagree about the same commitment. It lives in
        ports (below this layer) precisely so both sides can import it --
        a domain module importing upward for it would break the layering gate.
        """
        now = now or self._now()
        cutoff = (now - DUE_GRACE).isoformat()
        async with self._engine.begin() as conn:
            # Read the ids first: rowcount alone cannot tell the caller
            # WHICH commitments were missed, and the caller's whole job is
            # to report them.
            doomed = (
                await conn.execute(
                    text(
                        """
                        SELECT intention_id FROM prospective_intentions
                        WHERE status = 'open' AND due_at IS NOT NULL
                          AND due_at < :cutoff
                        """
                    ),
                    {"cutoff": cutoff},
                )
            ).all()
            if not doomed:
                return []
            await conn.execute(
                text(
                    """
                    UPDATE prospective_intentions
                    SET status = 'expired', updated_at = :ts
                    WHERE status = 'open' AND due_at IS NOT NULL
                      AND due_at < :cutoff
                    """
                ),
                {"ts": now.isoformat(), "cutoff": cutoff},
            )
        return [str(row[0]) for row in doomed]
