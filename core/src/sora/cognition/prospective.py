"""Prospective intentions: a cue may propose an action once.

Expired, completed, and forgotten intentions stay closed. Asking again does not
reopen them, and a forgotten source cannot be proposed.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from sora.ports.clock import Clock, SystemClock


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


async def remember_on(
    conn: AsyncConnection,
    *,
    cue: str,
    action: str,
    due_at: str | None = None,
    source_evidence_id: str | None = None,
    now: str | None = None,
) -> dict[str, Any]:
    cue = cue.strip()
    action = action.strip()
    if not cue or not action:
        raise ValueError("intention requires a cue and an action")
    now = now or _utc_now()
    intention_id = str(uuid.uuid4())
    await conn.execute(
        text(
            """
            INSERT INTO prospective_intentions
                (intention_id, cue, action, due_at, status,
                 source_evidence_id, created_at, updated_at)
            VALUES (:id, :cue, :action, :due, 'open', :src, :ts, :ts)
            """
        ),
        {
            "id": intention_id,
            "cue": cue,
            "action": action,
            "due": due_at,
            "src": source_evidence_id,
            "ts": now,
        },
    )
    return {
        "intention_id": intention_id,
        "cue": cue,
        "action": action,
        "due_at": due_at,
        "status": "open",
        "source_evidence_id": source_evidence_id,
        "created_at": now,
        "updated_at": now,
    }


class ProspectiveStore:
    def __init__(self, engine: AsyncEngine, *, clock: Clock | None = None) -> None:
        self._engine = engine
        self._clock = clock or SystemClock()

    def _now_iso(self) -> str:
        return self._clock.now().isoformat()

    async def remember(
        self,
        *,
        cue: str,
        action: str,
        due_at: str | None = None,
        source_evidence_id: str | None = None,
        now: str | None = None,
    ) -> dict[str, Any]:
        cue = cue.strip()
        action = action.strip()
        if not cue or not action:
            raise ValueError("intention requires a cue and an action")
        async with self._engine.begin() as conn:
            saved = await remember_on(
                conn,
                cue=cue,
                action=action,
                due_at=due_at,
                source_evidence_id=source_evidence_id,
                now=now or self._now_iso(),
            )
        stored = await self.get(saved["intention_id"])
        if stored is None:
            raise LookupError("intention vanished right after insert")
        return stored

    async def get(self, intention_id: str) -> dict[str, Any] | None:
        """Read one intention, or None when no such row exists.

        one() raised NoResultFound for an unknown id, which made an ordinary miss
        (the row was forgotten or never existed) look like a driver failure at
        every caller.
        """

        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT * FROM prospective_intentions WHERE intention_id = :id"),
                    {"id": intention_id},
                )
            ).mappings().one_or_none()
        return dict(row) if row is not None else None

    async def complete(self, intention_id: str) -> None:
        await self._close(intention_id, "completed")

    async def forget(self, intention_id: str) -> None:
        await self._close(intention_id, "forgotten")

    async def mark_followed_up(self, intention_id: str) -> None:
        """她确实跟进过这条承诺：只写一次，仅对 open 且未跟进的行。

        跟进与完成不同——承诺仍 open（用户还没做），只是不再被主动提醒。
        幂等：第二次调用不改写已有的 followed_up_at。
        """
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    UPDATE prospective_intentions
                    SET followed_up_at = :ts, updated_at = :ts
                    WHERE intention_id = :id AND status = 'open'
                      AND followed_up_at IS NULL
                    """
                ),
                {"ts": self._now_iso(), "id": intention_id},
            )

    async def _close(self, intention_id: str, status: str) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    UPDATE prospective_intentions
                    SET status = :status, updated_at = :ts
                    WHERE intention_id = :id AND status = 'open'
                    """
                ),
                {"status": status, "ts": self._now_iso(), "id": intention_id},
            )

    async def open_intentions(self, *, limit: int = 3) -> list[dict[str, Any]]:
        """还没做完、也没跟进过的约定，按记下的时间从近到远。

        与 :meth:`propose` 的区别在触发条件：`propose` 只在对方这句话里
        出现 cue 时才开口，所以一条约定如果对方一直不提，就永远不会被接回来。
        这个读法是「她主动记着」，给提示词用；一次最多几条，免得堆成待办清单。
        """

        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT intention_id, cue, action, due_at, created_at
                        FROM prospective_intentions
                        WHERE status = 'open' AND followed_up_at IS NULL
                        ORDER BY created_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"lim": max(1, min(limit, 10))},
                )
            ).mappings().all()
        return [dict(row) for row in rows]

    async def due_intentions(self, *, now: str, grace: timedelta) -> list[dict[str, Any]]:
        """Open intentions whose due time arrived within the grace window.

        The life-loop producer (B3) reads this, not :meth:`propose`: the cue
        path expires overdue intentions because the user showing up late means
        the reminder missed its moment, while the producer exists precisely to
        speak at that moment. The grace floor keeps week-old commitments from
        nagging -- past it, expiring is the honest outcome.
        """
        cutoff = (datetime.fromisoformat(now) - grace).isoformat()
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT intention_id, cue, action, due_at, source_evidence_id
                        FROM prospective_intentions
                        WHERE status = 'open' AND due_at IS NOT NULL
                          AND followed_up_at IS NULL
                          AND julianday(due_at) <= julianday(:now)
                          AND julianday(due_at) >= julianday(:cutoff)
                          AND (
                            source_evidence_id IS NULL
                            OR NOT EXISTS (
                              SELECT 1 FROM memory_tombstones t
                              WHERE t.target_id = source_evidence_id
                                AND t.target_type IN ('evidence', 'evidence_event')
                            )
                          )
                        ORDER BY julianday(due_at)
                        """
                    ),
                    {"now": now, "cutoff": cutoff},
                )
            ).mappings().all()
        return [dict(row) for row in rows]

    async def propose(self, *, cue: str, now: str) -> list[dict[str, Any]]:
        """Return still-open matching cues and close the ones whose due time passed."""
        cue = cue.strip()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    UPDATE prospective_intentions
                    SET status = 'expired', updated_at = :now
                    WHERE status = 'open' AND due_at IS NOT NULL
                      AND julianday(due_at) < julianday(:now)
                    """
                ),
                {"now": now},
            )
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT intention_id, cue, action, due_at, source_evidence_id
                        FROM prospective_intentions
                        WHERE status = 'open'
                          AND instr(:cue, cue) > 0
                          AND followed_up_at IS NULL
                          AND (due_at IS NULL OR julianday(due_at) >= julianday(:now))
                          AND (
                            source_evidence_id IS NULL
                            OR NOT EXISTS (
                              SELECT 1 FROM memory_tombstones t
                              WHERE t.target_id = source_evidence_id
                                AND t.target_type IN ('evidence', 'evidence_event')
                            )
                          )
                        ORDER BY created_at
                        """
                    ),
                    {"cue": cue, "now": now},
                )
            ).mappings().all()
        return [dict(row) for row in rows]

    async def cancel_matching(self, *, action: str, now: str | None = None) -> int:
        """Cancel open intentions whose action mentions this phrase.

        The counterpart of a plan withdrawal: see cancel_by_action_on.
        """

        async with self._engine.begin() as conn:
            return await cancel_by_action_on(
                conn, action=action, now=now or self._now_iso()
            )


async def cancel_by_action_on(
    conn: AsyncConnection,
    *,
    action: str,
    now: str | None = None,
) -> int:
    """Close the open intentions a withdrawn plan leaves behind.

    「我明天不去面试了」 retires two records of one thing: the upcoming_plan
    assertion, and the prospective intention that would have reminded the person at
    that moment. Retiring only the assertion lets the life loop propose a follow-up
    for a plan the user cancelled -- the expensive direction, because she then asks
    about something they already called off.

    A new closed status ('cancelled') is used instead of 'forgotten': forgetting is
    a privacy action that also tombstones sources, while this is the user saying the
    plan no longer exists. Every reader filters status = 'open', so a cancelled row
    leaves every surface at once and stays as the record of what was called off.

    The phrase is the withdrawn plan object, which the rule table only produces for
    a plan frame (我明天不去面试了 -> 面试). A one-character phrase would match nearly
    every action, so anything shorter than two characters is refused outright.
    """

    phrase = action.strip()
    if len(phrase) < 2:
        return 0
    result = await conn.execute(
        text(
            """
            UPDATE prospective_intentions
            SET status = 'cancelled', updated_at = :ts
            WHERE status = 'open' AND instr(action, :phrase) > 0
            """
        ),
        {"ts": now or _utc_now(), "phrase": phrase},
    )
    return int(result.rowcount or 0)