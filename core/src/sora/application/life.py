from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.ports.clock import Clock, SystemClock


def _utc_now() -> str:
    """Fallback stamp for module-level helpers; store instances read the clock."""
    return datetime.now(UTC).isoformat()


#: The closed set of reasons a surfacing verdict may carry. It is CODE, not a
#: comment, so the shell's Chinese sentence table (initiativeReasonText in
#: shell/src/composables/useCompanion.ts) can be cross-checked against it
#: instead of drifting away from it -- the same discipline CORE_ERROR_TEXT
#: follows for IPC codes.
INITIATIVE_REASONS: frozenset[str] = frozenset(
    {
        "allowed",
        "expired",
        "busy",
        "pending_tools",
        "quiet_hours",
        "daily_budget",
        "cooldown",
        "state",
    }
)


@dataclass(frozen=True, slots=True)
class InitiativeGateDecision:
    """Typed verdict for surfacing one proactive candidate (11.5).

    Reason vocabulary is a closed set; `allowed` is true only for "allowed".
    """

    candidate_id: str
    allowed: bool
    reason: str

    def __post_init__(self) -> None:
        if self.reason not in INITIATIVE_REASONS:
            raise ValueError(f"unknown initiative gate reason: {self.reason}")


@dataclass(frozen=True, slots=True)
class InitiativeArbiter:
    """Static, typed surfacing rules for proactive candidates.

    Pure decision logic: every input is explicit, so tests and the runtime can
    inject clocks and states without sleeping. Quiet hours use the LOCAL wall
    clock of the machine the companion lives on, evaluated against the `now`
    the caller passes.
    """

    cooldown_minutes: int = 30
    daily_budget: int = 3
    quiet_start_hour: int = 23
    quiet_end_hour: int = 7

    def decide(
        self,
        *,
        candidate_id: str,
        now: datetime,
        surfaced_at: str | None,
        surface_count: int,
        surfaced_today: int,
        busy: bool,
        pending_tools: int,
        expired: bool,
    ) -> InitiativeGateDecision:
        if expired:
            return InitiativeGateDecision(candidate_id, False, "expired")
        if busy:
            return InitiativeGateDecision(candidate_id, False, "busy")
        if pending_tools > 0:
            return InitiativeGateDecision(candidate_id, False, "pending_tools")
        # Quiet hours are a LOCAL wall-clock concept: the companion lives on
        # this machine, so evaluate the caller's (possibly UTC) timestamp in
        # the machine's timezone instead of trusting the passed hour.
        local_hour = now.astimezone().hour
        if self.quiet_start_hour > self.quiet_end_hour:
            in_quiet = (
                local_hour >= self.quiet_start_hour
                or local_hour < self.quiet_end_hour
            )
        else:
            in_quiet = self.quiet_start_hour <= local_hour < self.quiet_end_hour
        if in_quiet:
            return InitiativeGateDecision(candidate_id, False, "quiet_hours")
        if surfaced_today >= self.daily_budget:
            return InitiativeGateDecision(candidate_id, False, "daily_budget")
        if surfaced_at is not None:
            try:
                last = datetime.fromisoformat(surfaced_at)
                if now - last < timedelta(minutes=self.cooldown_minutes):
                    return InitiativeGateDecision(candidate_id, False, "cooldown")
            except ValueError:
                return InitiativeGateDecision(candidate_id, False, "cooldown")
        _ = surface_count  # kept for future per-candidate caps; budget is global
        return InitiativeGateDecision(candidate_id, True, "allowed")


# §4's state machine, written out rather than implied:
#   candidate -> accepted -> active -> blocked / paused / completed /
#   failed / abandoned
GOAL_STATUSES = frozenset(
    {
        "candidate",
        "accepted",
        "active",
        "blocked",
        "paused",
        "completed",
        "failed",
        "abandoned",
    }
)

# The status the step-completion path writes, kept separate from §4's
# vocabulary because `advance_goal` marks a goal done when its last step
# finishes and that column is also read by older clients expecting "done".
GOAL_DONE_STATUS = "done"

# §4: 「失败和放弃有原因，不能为了叙事假装完成」. Entering one of these
# without a reason is refused at the WRITE, so the discipline does not depend
# on a reader noticing a blank field later.
REASON_REQUIRED_STATUSES = frozenset({"failed", "abandoned"})

# §4's diagram ends at completed / failed / abandoned: no edge leads out.
# ``blocked`` and ``paused`` are deliberately NOT here -- pausing and resuming
# is §17 criterion 3, so a pause that could never be left would be a trap, not
# a state. ``done`` joins them because ``advance_goal`` writes it and older
# clients read it (same reason it is allowed by ``set_goal_status`` at all).
#
# ``set_goal_status`` is the write path that needed this: ``create_goal``
# always writes ``active``, ``advance_goal`` grew its own guard, and this one
# had none -- a probe walked a ``failed`` goal (reason and all) to
# ``completed`` in a single UPDATE, and the reason was erased by the same
# statement. The row then claimed only success, which is exactly the sentence
# §4 forbids, reachable through the very entry point the shell uses.
TERMINAL_GOAL_STATUSES = frozenset(
    {"completed", "failed", "abandoned", GOAL_DONE_STATUS}
)


# §3's type vocabulary, reduced to what §16 asks for (「五层**中的**
# Project/Activity/Action」): ActionGoal is a goal_steps row rather than a
# goal. ``habit`` and ``curiosity`` (0011's values) were rewritten by
# migration 0045; keeping them out of this set is what stops a stale
# client from re-entering them.
#
# The ladder IS the tree rule: §3 lists the types as a strict hierarchy
# (Value 长期方向 → Development 中期成长 → Project 可完成成果 → Activity
# 当前任务), so a child goal's type must sit strictly BELOW its parent's.
# That single comparison replaces a depth counter, a cycle check and a
# per-type depth table: value can only be a root (nothing ranks above it),
# a chain can be at most four rows long, and a cycle would require an
# upward edge at insert time, which the check refuses.
GOAL_TYPE_LADDER: tuple[str, ...] = ("value", "development", "project", "activity")
GOAL_TYPES = frozenset(GOAL_TYPE_LADDER)

# §3's ownership vocabulary. The column exists because of the sentence
# under the field block -- 「用户目标、她的目标和共同目标不能混成一个待办
# 列表」 -- so a closed set at the WRITE is the whole point: a free-text
# owner could be spelled three ways and the lists would silently merge
# again. ``companion`` is the default because every writer so far has been
# her own goal path.
GOAL_OWNERS: tuple[str, ...] = ("companion", "user", "shared")


class GoalLifeStore:
    """goals + goal_steps, with §4's terminal states actually reachable.

    ``GOAL_STATUSES`` is §4's machine verbatim. The narrower
    ``{active, paused, done}`` that used to be accepted is not a design
    choice: it was simply the subset the code happened to implement, and the
    gap was invisible until a caller tried to record a failure and got
    ``invalid status`` back.
    """

    def __init__(self, engine: AsyncEngine, *, clock: Clock | None = None) -> None:
        self._engine = engine
        self._clock = clock or SystemClock()

    def _now_iso(self) -> str:
        return self._clock.now().isoformat()

    async def _check_goal_shape(
        self, *, kind: str, owner: str, parent_id: str | None
    ) -> tuple[str, str]:
        """Kind/owner vocabulary and §3's tree edge, for every create-shaped write.

        ``create_goal`` and ``propose_goal`` are two entries into the same
        table. Keeping a private copy of these rules per entry is how one
        entry would quietly lose one, so both call this. The ladder
        comparison lives here (the structural pin moved with it).
        """

        normalized_kind = kind.strip().casefold()
        if normalized_kind not in GOAL_TYPES:
            # §3's names, refused rather than defaulted (the same shape as
            # ``set_goal_status``). 0011's ``habit``/``curiosity`` were a dead
            # enum; letting them back in through a write would reintroduce a
            # vocabulary nothing reads.
            raise ValueError(
                f"invalid goal type: {kind!r} (expected one of {sorted(GOAL_TYPES)})"
            )
        normalized_owner = owner.strip().casefold()
        if normalized_owner not in GOAL_OWNERS:
            # §3: three owners, refused rather than bucketed. An unknown
            # one would park the goal where no ``owner`` filter looks, and
            # three separated lists are then one list with a typo in it.
            raise ValueError(
                f"invalid goal owner: {owner!r} (expected one of {list(GOAL_OWNERS)})"
            )
        if parent_id is not None:
            parent = await self.get_goal(parent_id)
            if parent is None:
                # A parent that does not exist would silently promote the row
                # to a root, and "this goal hangs under X" would be a claim
                # nobody could check.
                raise ValueError(f"parent goal not found: {parent_id!r}")
            child_rank = GOAL_TYPE_LADDER.index(normalized_kind)
            parent_rank = GOAL_TYPE_LADDER.index(str(parent["kind"]))
            if child_rank <= parent_rank:
                # §3's ladder only descends. Refusing here is what keeps
                # value a root, caps a chain at four rows and makes cycles
                # unrepresentable -- no separate depth or cycle check exists
                # because this one comparison covers all three.
                raise ValueError(
                    f"kind {normalized_kind!r} cannot hang under parent kind "
                    f"{parent['kind']!r}: §3's ladder only descends"
                )
        return normalized_kind, normalized_owner

    async def _insert_goal_row(
        self,
        *,
        title: str,
        kind: str,
        owner: str,
        status: str,
        success_criteria: str | None,
        parent_id: str | None,
        steps: list[str] | None,
    ) -> str:
        """The single INSERT for goals; ``kind``/``owner`` arrive normalized."""

        gid = str(uuid.uuid4())
        now = self._now_iso()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO goals
                        (goal_id, title, kind, owner, status, priority,
                         created_at, updated_at, parent_id, success_criteria)
                    VALUES (:id, :t, :k, :o, :st, 0.5, :ts, :ts, :p, :sc)
                    """
                ),
                {
                    "id": gid,
                    "t": title.strip() or "未命名目标",
                    "k": kind,
                    "o": owner,
                    "st": status,
                    "ts": now,
                    "p": parent_id,
                    "sc": success_criteria,
                },
            )
            for s in steps or []:
                await conn.execute(
                    text(
                        """
                        INSERT INTO goal_steps (step_id, goal_id, text, status, created_at)
                        VALUES (:sid, :gid, :t, 'pending', :ts)
                        """
                    ),
                    {"sid": str(uuid.uuid4()), "gid": gid, "t": s, "ts": now},
                )
        return gid

    async def create_goal(
        self,
        *,
        title: str,
        kind: str = "project",
        owner: str = "companion",
        steps: list[str] | None = None,
        parent_id: str | None = None,
    ) -> dict[str, Any]:
        """The fast path: straight to ``active``, with no success criterion.

        Kept as §16's direct creation (「一个 personal project 和一个
        shared project」 were never gated). §4's acceptance conditions
        belong to the candidate edge -- see :meth:`propose_goal` and
        :meth:`accept_goal` -- and this path predates that machine, so
        it stays: ``success_criteria`` is NULL by construction here, and
        honest about why (never asked), rather than guessed.
        """

        normalized_kind, normalized_owner = await self._check_goal_shape(
            kind=kind, owner=owner, parent_id=parent_id
        )
        gid = await self._insert_goal_row(
            title=title,
            kind=normalized_kind,
            owner=normalized_owner,
            status="active",
            success_criteria=None,
            parent_id=parent_id,
            steps=steps,
        )
        return await self.get_goal(gid)  # type: ignore[return-value]

    async def propose_goal(
        self,
        *,
        title: str,
        success_criteria: str,
        kind: str = "project",
        owner: str = "companion",
        steps: list[str] | None = None,
        parent_id: str | None = None,
    ) -> dict[str, Any]:
        """§4's candidate entry: a proposal, not yet a commitment.

        The FIRST writer for status ``candidate`` -- until now §4's
        machine began at ``active`` because nothing could enter it, and
        candidate/accepted sat in the closed vocabulary with no path in
        (recorded as a gap since the outcome-states slice).

        ``success_criteria`` is required at birth. §4 lists four
        conditions for entering accepted; 「成功条件可理解」 is the one
        that can be checked mechanically, and refusing an empty criterion
        HERE is what keeps a vague candidate from being stranded -- there
        is no criteria-edit path, and a candidate born without one could
        never be accepted. Shape rules (kind/owner/tree) are the same as
        ``create_goal``'s, via the shared helper.
        """

        cleaned = (success_criteria or "").strip()
        if not cleaned:
            raise ValueError(
                "a candidate needs an understandable success criterion: "
                "§4 requires 成功条件可理解 before acceptance"
            )
        normalized_kind, normalized_owner = await self._check_goal_shape(
            kind=kind, owner=owner, parent_id=parent_id
        )
        gid = await self._insert_goal_row(
            title=title,
            kind=normalized_kind,
            owner=normalized_owner,
            status="candidate",
            success_criteria=cleaned,
            parent_id=parent_id,
            steps=steps,
        )
        return await self.get_goal(gid)  # type: ignore[return-value]

    async def accept_goal(self, goal_id: str) -> dict[str, Any] | None:
        """candidate -> accepted, the gate §4 lists four conditions for.

        Only the second condition (成功条件可理解) is machine-checkable in
        the first version -- allowed scope, resources, and conflict with
        safety/boundaries/higher goals are judgment the Decision module
        does not have yet. Checking the one that IS checkable, at the
        exact edge §4 places it, is not pretending the other three
        exist: the refusal message names only what was actually enforced.

        On top of §4's gate sits §13's red line: 她不能自行接受用户的高
        风险目标. There is no risk model to grade goals by, so the
        conservative reading is the enforced one -- only companion's own
        candidates cross this gate; user and shared proposals wait for
        the person they belong to. The refusal says exactly that, and
        does not pretend a risk tier was consulted.

        ``accepted -> active`` needs no method of its own: that edge is
        already legal through :meth:`set_goal_status` (neither status is
        terminal), so the full machine -- propose, accept, then set
        active -- is reachable without a second promote.

        The candidate guard is two-layer, same lesson as the terminal
        guard: an entry check that reads, AND the status written back
        only while the row still says ``candidate``. The owner guard is
        two-layer for the same reason: no path updates ``owner`` today
        (0047 writes it once at INSERT/backfill), but the write-side
        lesson of this file is that "no path today" is exactly when the
        second layer earns its keep.
        """

        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT status, success_criteria, owner "
                        "FROM goals WHERE goal_id = :g"
                    ),
                    {"g": goal_id},
                )
            ).first()
            if row is None:
                return None
            if str(row[0]) != "candidate":
                # Status first: "not a candidate" is the more basic fact
                # about the row, whatever its owner.
                raise ValueError(
                    f"goal is {row[0]}, not candidate; §4's edge into "
                    "accepted starts at candidate"
                )
            if str(row[2]) != "companion":
                raise ValueError(
                    f"§13 她不能自行接受用户的高风险目标 — accepting a "
                    f"{row[2]} goal is not hers to accept; only "
                    "companion's own candidates cross this gate"
                )
            if not str(row[1] or "").strip():
                raise ValueError(
                    "§4: 成功条件可理解 — an accepted goal needs a success "
                    "criterion anyone can check"
                )
            await conn.execute(
                text(
                    "UPDATE goals SET status = 'accepted', updated_at = :ts "
                    "WHERE goal_id = :g AND status = 'candidate' "
                    "AND owner = 'companion'"
                ),
                {"ts": self._now_iso(), "g": goal_id},
            )
        return await self.get_goal(goal_id)  # type: ignore[return-value]

    async def get_goal(self, goal_id: str) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT goal_id, title, kind, status, priority,
                               created_at, updated_at, reason, parent_id,
                               owner, success_criteria
                        FROM goals WHERE goal_id = :id
                        """
                    ),
                    {"id": goal_id},
                )
            ).first()
            if row is None:
                return None
            steps = (
                await conn.execute(
                    text(
                        "SELECT step_id, text, status FROM goal_steps "
                        "WHERE goal_id = :id ORDER BY created_at ASC"
                    ),
                    {"id": goal_id},
                )
            ).all()
        return {
            "goal_id": row[0],
            "title": row[1],
            "kind": row[2],
            "status": row[3],
            "priority": float(row[4]),
            "created_at": row[5],
            "updated_at": row[6],
            # Why a goal failed or was abandoned, when it was recorded that
            # way. None for a goal still moving: absence of a reason is not a
            # claim, it is just nothing to report yet.
            "reason": row[7],
            # §3's tree link. None means root -- a goal created before 0046
            # or a deliberate top-level one; the two are the same fact.
            "parent_id": row[8],
            # §3's owner: which list this goal belongs to. Rows that
            # predate 0047 were backfilled to ``companion``; None would
            # mean a row that somehow escaped both the migration and the
            # write path, and the filter simply would not list it.
            "owner": row[9],
            # §4's acceptance gate (成功条件可理解). NULL for the fast
            # path (create_goal never asked) and for rows older than
            # 0048 -- absence is "no criterion recorded", not a claim
            # that none is needed.
            "success_criteria": row[10],
            "steps": [{"step_id": s[0], "text": s[1], "status": s[2]} for s in steps],
            # P-176: how far the plan has come, as two numbers a card can show.
            # Derived from the rows above, so it cannot disagree with them. A goal
            # with no plan reports 0/0 -- "no plan" is not "finished".
            "steps_total": len(steps),
            "steps_done": sum(1 for s in steps if str(s[2]) == "done"),
        }

    async def list_goals(
        self,
        *,
        status: str | None = "active",
        kind: str | None = None,
        owner: str | None = None,
    ) -> list[dict[str, Any]]:
        """Goals, optionally filtered by type or owner.

        ``kind`` arrived in 0011 and was never branched on; this filter is what
        makes it a live vocabulary. ``owner`` is §3's separation made callable:
        「用户目标、她的目标和共同目标不能混成一个待办列表」 -- the rule is
        only kept if a reader can ask for ONE list at a time. A value outside
        either vocabulary is a client error, not an empty result: an unknown
        type or owner would otherwise look like "she has no goals of that
        kind", which is a claim.
        """
        if kind is not None and kind not in GOAL_TYPES:
            raise ValueError(
                f"invalid goal type: {kind!r} (expected one of {sorted(GOAL_TYPES)})"
            )
        if owner is not None and owner not in GOAL_OWNERS:
            raise ValueError(
                f"invalid goal owner: {owner!r} (expected one of {list(GOAL_OWNERS)})"
            )
        q = (
            "SELECT goal_id, title, kind, status, priority, updated_at, reason, "
            "parent_id, owner, success_criteria "
            "FROM goals"
        )
        params: dict[str, Any] = {}
        clauses: list[str] = []
        if status:
            clauses.append("status = :st")
            params["st"] = status
        if kind is not None:
            clauses.append("kind = :kd")
            params["kd"] = kind
        if owner is not None:
            clauses.append("owner = :ow")
            params["ow"] = owner
        if clauses:
            q += " WHERE " + " AND ".join(clauses)
        q += " ORDER BY priority DESC, updated_at DESC LIMIT 20"
        async with self._engine.connect() as conn:
            rows = (await conn.execute(text(q), params)).all()
            counts: dict[str, tuple[int, int]] = {}
            if rows:
                ids = [str(r[0]) for r in rows]
                marks = ", ".join(":g" + str(i) for i in range(len(ids)))
                grouped = (
                    await conn.execute(
                        text(
                            "SELECT goal_id, COUNT(*), "
                            "SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END) "
                            "FROM goal_steps WHERE goal_id IN (" + marks + ") "
                            "GROUP BY goal_id"
                        ),
                        {"g" + str(i): gid for i, gid in enumerate(ids)},
                    )
                ).all()
                counts = {
                    str(row[0]): (int(row[1]), int(row[2] or 0)) for row in grouped
                }
        return [
            {
                "goal_id": r[0],
                "title": r[1],
                "kind": r[2],
                "status": r[3],
                "priority": float(r[4]),
                "updated_at": r[5],
                "reason": r[6],
                "parent_id": r[7],
                "owner": r[8],
                "success_criteria": r[9],
                # P-176: the same two numbers get_goal reports, so the card can show
                # "第 2/5 步" without a second read per goal.
                "steps_total": counts.get(str(r[0]), (0, 0))[0],
                "steps_done": counts.get(str(r[0]), (0, 0))[1],
            }
            for r in rows
        ]

    async def explain_active_goal(
        self, goal_id: str | None = None
    ) -> dict[str, Any] | None:
        """§14's ``explain_active_goal()``: what she is on, and where it sits.

        The question the shell actually asks is 「她现在在忙什么，为什么是
        这个」, and since the tree landed the answer has three parts: the goal
        itself, the ancestor chain that justifies it (root value → … → this
        task), and the next concrete step. All three are compositions of rows
        that already exist -- no new state, no model call.

        Selection: an explicit ``goal_id`` explains that goal whatever its
        status (a question about a finished goal is a normal thing to ask,
        same contract as ``advance_goal``). Without one, the top active goal
        under list_goals' own ordering (priority DESC, updated_at DESC) --
        the same row ``run_goal_wait_producer`` treats as primary, so the
        explanation never describes a different goal than the life loop is
        waiting on. ``active_goal_count`` is returned alongside so a reader
        can see when 「the active goal」 was a choice among several rather
        than a singleton claim.

        ``lineage`` is root-first (value at [0], immediate parent last): the
        explanation reads as 「因为那个方向 → 这个阶段 → 这件事」. The walk
        is bounded by the ladder length and refuses to revisit a row --
        insert-time rules make cycles unrepresentable, but a hand-edited
        row could still create one and a read face must not hang on it.

        None means exactly what it says: no such goal, or no active goal to
        explain. Quiet discipline, same as the wait producer.
        """
        if goal_id is not None:
            goal = await self.get_goal(goal_id)
            if goal is None:
                return None
        else:
            active = await self.list_goals(status="active")
            if not active:
                return None
            goal = await self.get_goal(active[0]["goal_id"])
            if goal is None:  # pragma: no cover - row vanished between reads
                return None
        lineage: list[dict[str, Any]] = []
        seen: set[str] = {str(goal["goal_id"])}
        cursor = goal.get("parent_id")
        while cursor is not None and cursor not in seen and len(lineage) < len(
            GOAL_TYPE_LADDER
        ):
            seen.add(cursor)
            parent = await self.get_goal(cursor)
            if parent is None:
                break
            lineage.append(
                {
                    "goal_id": parent["goal_id"],
                    "title": parent["title"],
                    "kind": parent["kind"],
                }
            )
            cursor = parent.get("parent_id")
        lineage.reverse()
        pending = [s for s in goal["steps"] if s.get("status") == "pending"]
        return {
            "goal": goal,
            "lineage": lineage,
            "next_step": pending[0] if pending else None,
            "active_goal_count": len(await self.list_goals(status="active")),
        }

    async def advance_goal(self, goal_id: str) -> dict[str, Any] | None:
        """Push a goal one step forward, and only while it is still moving.

        §4: 「失败和放弃有原因，不能为了叙事假装完成」. Two rules enforce the
        half of that sentence which is checkable here:

        - **A goal that already left ``active`` is never written again.** The
          guard lives in the SQL of BOTH updates below, not in a Python branch:
          one of the two originally carried ``AND status = 'active'`` and the
          other did not, and the unguarded one turned a ``failed`` goal --
          reason and all -- into ``done``, so the row claimed both "finished"
          and "could not do it". Duplicating the rule per call site is how
          that happens; putting it in the WHERE clause means a future third
          write path inherits it too.
        - **A goal that never had any step cannot complete.** The step count is
          a proxy for "how much plan is left", not "how much was achieved";
          a goal created with ``steps=None`` would otherwise finish on its
          first advance without anything having happened.

        A terminal goal is returned as-is rather than raising: this method
        answers "what is the truth about this goal now", and a question about
        a finished goal is a normal thing to ask.
        """
        async with self._engine.begin() as conn:
            # Read the goal's own state FIRST. A terminal goal must not have
            # its steps consumed either: marking a failed goal's steps done
            # would quietly rewrite its history even though the status guard
            # below already protects the status column.
            current = (
                await conn.execute(
                    text("SELECT status FROM goals WHERE goal_id = :g"),
                    {"g": goal_id},
                )
            ).first()
            if current is None:
                return None
            if str(current[0]) != "active":
                return await self.get_goal(goal_id)
            pend = (
                await conn.execute(
                    text(
                        "SELECT step_id FROM goal_steps WHERE goal_id = :g "
                        "AND status = 'pending' ORDER BY created_at ASC LIMIT 1"
                    ),
                    {"g": goal_id},
                )
            ).first()
            ever_had = (
                await conn.execute(
                    text("SELECT COUNT(*) FROM goal_steps WHERE goal_id = :g"),
                    {"g": goal_id},
                )
            ).scalar_one()
            if pend is None:
                # Nothing left to push. Done ONLY if there was a plan and it
                # ran out; a goal that never had steps stays active.
                if int(ever_had) > 0:
                    await conn.execute(
                        text(
                            "UPDATE goals SET status = 'done', updated_at = :ts "
                            "WHERE goal_id = :g AND status = 'active'"
                        ),
                        {"g": goal_id, "ts": self._now_iso()},
                    )
            else:
                await conn.execute(
                    text("UPDATE goal_steps SET status = 'done' WHERE step_id = :s"),
                    {"s": pend[0]},
                )
                left = (
                    await conn.execute(
                        text(
                            "SELECT COUNT(*) FROM goal_steps WHERE goal_id = :g "
                            "AND status = 'pending'"
                        ),
                        {"g": goal_id},
                    )
                ).scalar_one()
                if int(left) == 0:
                    await conn.execute(
                        text(
                            "UPDATE goals SET status = 'done', updated_at = :ts "
                            "WHERE goal_id = :g AND status = 'active'"
                        ),
                        {"ts": self._now_iso(), "g": goal_id},
                    )
                else:
                    await conn.execute(
                        text("UPDATE goals SET updated_at = :ts WHERE goal_id = :g"),
                        {"ts": self._now_iso(), "g": goal_id},
                    )
        return await self.get_goal(goal_id)

    async def set_goal_status(
        self, goal_id: str, status: str, *, reason: str | None = None
    ) -> dict[str, Any] | None:
        """Move a goal to any state §4 declares, recording why when it matters.

        ``failed`` and ``abandoned`` require a non-empty ``reason``: §4 says a
        goal may not be pretended complete for the sake of the narrative, and
        the only place that can actually be enforced is here, on the write. A
        goal that fails is then a goal with a name attached, which is also what
        §17 criterion 5 asks of a step -- a failure that recorded no reason was
        indistinguishable from work still in progress.

        ``blocked`` does not require one: being blocked can be recorded before
        its cause is known, and forcing a guess here would be its own kind of
        fabrication. It may still carry one.

        A goal that already reached :data:`TERMINAL_GOAL_STATUSES` is frozen:
        §4's diagram has no edge leaving a terminal state, so ``failed`` may
        not become ``completed`` (the reason would be erased by the same
        statement, leaving a row that claims only success) and ``completed``
        may not be revived to ``active``. Refused at the write, inside the
        same transaction that would have done it -- and again in the UPDATE's
        own WHERE, because a guard that exists only in one branch is how the
        advance path lost its guard in the first place.
        """
        normalized = status.strip().casefold()
        if normalized not in GOAL_STATUSES and normalized != GOAL_DONE_STATUS:
            raise ValueError(
                f"invalid goal status: {status!r} (expected one of "
                f"{sorted(GOAL_STATUSES)})"
            )
        cleaned = (reason or "").strip() or None
        if normalized in REASON_REQUIRED_STATUSES and not cleaned:
            raise ValueError(f"{normalized} requires a reason")
        terminal_sql = ",".join(f"'{s}'" for s in sorted(TERMINAL_GOAL_STATUSES))
        async with self._engine.begin() as conn:
            current = (
                await conn.execute(
                    text("SELECT status FROM goals WHERE goal_id = :g"),
                    {"g": goal_id},
                )
            ).first()
            if current is None:
                return None
            if str(current[0]) in TERMINAL_GOAL_STATUSES:
                raise ValueError(
                    f"goal is already {current[0]}; §4 has no edge out of a "
                    "terminal state"
                )
            await conn.execute(
                text(
                    "UPDATE goals SET status = :s, updated_at = :ts, reason = :r "
                    f"WHERE goal_id = :g AND status NOT IN ({terminal_sql})"
                ),
                {"s": normalized, "ts": self._now_iso(), "r": cleaned, "g": goal_id},
            )
        return await self.get_goal(goal_id)


class InitiativeStore:
    def __init__(self, engine: AsyncEngine, *, clock: Clock | None = None) -> None:
        self._engine = engine
        self._clock = clock or SystemClock()

    def _now_iso(self) -> str:
        return self._clock.now().isoformat()

    async def candidate_payloads(self, kind: str) -> list[dict[str, Any]]:
        """Payloads of this kind's candidates that are not cancelled (dedupe face).

        Producers read this instead of re-deriving "did I already propose one":
        any live candidate -- proposed, surfaced, accepted or rejected -- keeps
        its source from being re-proposed every tick. Cancelled rows are the
        A1 forget boundary; their sources are gone, so re-proposal is correct.
        """
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT payload FROM initiative_candidates "
                        "WHERE kind = :kind AND state != 'cancelled'"
                    ),
                    {"kind": kind},
                )
            ).scalars().all()
        payloads: list[dict[str, Any]] = []
        for raw in rows:
            try:
                parsed = json.loads(raw) if raw else {}
            except (TypeError, ValueError):
                continue
            if isinstance(parsed, dict):
                payloads.append(parsed)
        return payloads

    async def kind_of(self, candidate_id: str) -> str | None:
        """The candidate's kind, or None when it never existed.

        Read by the feedback paths (needs-signal-slice §2): a decision on a
        care offer moves her signals, and knowing which decision just happened
        is the only way to tell a care outcome from any other candidate. The
        state is NOT selected: the caller has already written it, so a filter
        here would silently turn a decided-but-wrong row into "no feedback".
        """
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT kind FROM initiative_candidates WHERE candidate_id = :id"),
                    {"id": candidate_id},
                )
            ).first()
        return str(row[0]) if row is not None else None

    async def propose(
        self,
        *,
        kind: str,
        reason: str,
        payload: dict[str, Any] | None = None,
        source_evidence_id: str | None = None,
        now: datetime | None = None,
        expires_in: timedelta = timedelta(minutes=30),
    ) -> dict[str, Any]:
        cid = str(uuid.uuid4())
        moment = now or self._clock.now()
        created = moment.isoformat()
        expires = (moment + expires_in).isoformat()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO initiative_candidates
                        (candidate_id, kind, reason, payload, state, expires_at,
                         source_evidence_id, created_at)
                    VALUES (:id, :k, :r, :p, 'proposed', :exp, :source, :ts)
                    """
                ),
                {
                    "id": cid,
                    "k": kind,
                    "r": reason,
                    "p": json.dumps(payload or {}, ensure_ascii=False),
                    "exp": expires,
                    "source": source_evidence_id,
                    "ts": created,
                },
            )
        return {
            "candidate_id": cid,
            "kind": kind,
            "reason": reason,
            "state": "proposed",
            "expires_at": expires,
            "created_at": created,
            "source_evidence_id": source_evidence_id,
        }

    async def decide(self, candidate_id: str, *, accept: bool) -> dict[str, Any]:
        state = "accepted" if accept else "rejected"
        async with self._engine.begin() as conn:
            await conn.execute(
                text("UPDATE initiative_candidates SET state = :s WHERE candidate_id = :id"),
                {"s": state, "id": candidate_id},
            )
        return {"candidate_id": candidate_id, "state": state}

    async def list_decided(self, limit: int = 10) -> list[dict[str, Any]]:
        """The candidates the user already answered (accepted / rejected).

        ``list_proposed`` only returns state='proposed', so a decided candidate
        DISAPPEARS from the surface. The decision was recorded (the row keeps its
        state), but the person who made it is left with nothing: the same defect
        class as a goal that vanishes when it is finished -- an action that leaves
        no trace. The surface needs to be able to say "已采纳 / 先不" about the
        proposals it already handled.
        """
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT candidate_id, kind, reason, payload, state, expires_at,
                               source_evidence_id, created_at
                        FROM initiative_candidates
                        WHERE state IN ('accepted', 'rejected')
                        ORDER BY created_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"lim": limit},
                )
            ).all()
        return [
            {
                "candidate_id": r[0],
                "kind": r[1],
                "reason": r[2],
                "payload": json.loads(r[3] or "{}"),
                "state": r[4],
                "expires_at": r[5],
                "source_evidence_id": r[6],
                "created_at": r[7],
            }
            for r in rows
        ]

    async def list_proposed(self, limit: int = 10) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT candidate_id, kind, reason, payload, state, expires_at,
                               source_evidence_id, created_at
                        FROM initiative_candidates
                        WHERE state = 'proposed'
                        ORDER BY created_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"lim": limit},
                )
            ).all()
        return [
            {
                "candidate_id": r[0],
                "kind": r[1],
                "reason": r[2],
                "payload": json.loads(r[3] or "{}"),
                "state": r[4],
                "expires_at": r[5],
                "source_evidence_id": r[6],
                # Returned because callers order by it: the autonomy layer must
                # be able to prefer the longest-waiting candidate, and without
                # this field every sort key was empty and the order was random.
                "created_at": r[7],
            }
            for r in rows
        ]

    async def preempt_pending(self, *, reason: str = "user_turn") -> int:
        """Defer every proposed candidate when the user takes the floor (11.5).

        Preemption defers rather than deletes: preempt_count and
        last_preempted_at keep the audit trail, and the candidate can be
        surfaced later through the arbiter when the floor is free again.
        Returns the number of deferred candidates.
        """

        now = self._now_iso()
        async with self._engine.begin() as conn:
            result = await conn.execute(
                text(
                    """
                    UPDATE initiative_candidates
                    SET state = 'deferred',
                        preempt_count = preempt_count + 1,
                        last_preempted_at = :ts
                    WHERE state = 'proposed'
                    """
                ),
                {"ts": now},
            )
            return int(result.rowcount or 0)

    async def arbitrate(
        self,
        candidate_id: str,
        *,
        arbiter: InitiativeArbiter,
        now: datetime | None = None,
        busy: bool = False,
        pending_tools: int = 0,
    ) -> InitiativeGateDecision:
        """Apply the typed arbiter to one candidate and record surfacing.

        `allowed` also records the surfacing (surfaced_at/count and the global
        daily budget), so repeated calls observe their own budget. Candidates
        in terminal states (accepted/rejected/deferred beyond retry) are
        fail-closed with reason "state".
        """

        moment = now or self._clock.now()
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT state, expires_at, surfaced_at, surface_count
                        FROM initiative_candidates
                        WHERE candidate_id = :id
                        """
                    ),
                    {"id": candidate_id},
                )
            ).first()
            if row is None or row[0] not in {"proposed", "deferred", "surfaced"}:
                return InitiativeGateDecision(candidate_id, False, "state")
            state, expires_at, surfaced_at, surface_count = row
            expired = bool(expires_at) and expires_at < moment.isoformat()
            surfaced_today = int(
                (
                    await conn.execute(
                        text(
                            """
                            SELECT COUNT(*) FROM initiative_candidates
                            WHERE surfaced_at IS NOT NULL
                              AND substr(surfaced_at, 1, 10) = :day
                            """
                        ),
                        {"day": moment.date().isoformat()},
                    )
                ).scalar_one()
            )
            decision = arbiter.decide(
                candidate_id=candidate_id,
                now=moment,
                surfaced_at=surfaced_at,
                surface_count=int(surface_count or 0),
                surfaced_today=surfaced_today,
                busy=busy,
                pending_tools=pending_tools,
                expired=expired,
            )
            if decision.allowed:
                await conn.execute(
                    text(
                        """
                        UPDATE initiative_candidates
                        SET surfaced_at = :ts,
                            surface_count = surface_count + 1,
                            state = 'surfaced'
                        WHERE candidate_id = :id
                        """
                    ),
                    {"ts": moment.isoformat(), "id": candidate_id},
                )
            _ = state
            return decision


async def decide_initiative(
    *,
    goals: GoalLifeStore,
    initiatives: InitiativeStore,
    metacog_action: str | None,
    user_just_spoke: bool,
) -> dict[str, Any] | None:
    """Rule-based initiative: never auto-send without shell/user accept."""
    if user_just_spoke and metacog_action in {"answer", "clarify"}:
        return None  # conversation turn handles it
    active = await goals.list_goals(status="active")
    if metacog_action == "abstain" and not user_just_spoke:
        return await initiatives.propose(
            kind="ask",
            reason="low evidence; clarify before acting",
            payload={"metacog": metacog_action},
        )
    if active:
        goal = active[0]
        pending = [
            s for s in (await goals.get_goal(goal["goal_id"]))["steps"] if s["status"] == "pending"
        ]  # type: ignore[index]
        if pending:
            return await initiatives.propose(
                kind="act",
                reason=f"advance goal: {goal['title']}",
                payload={"goal_id": goal["goal_id"], "next_step": pending[0]["text"]},
            )
        return await initiatives.propose(
            kind="wait", reason="goal has no pending steps", payload={"goal_id": goal["goal_id"]}
        )
    return await initiatives.propose(
        kind="silence", reason="no active goals and no user turn", payload={}
    )
