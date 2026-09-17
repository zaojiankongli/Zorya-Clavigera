from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class GoalLifeStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def create_goal(
        self, *, title: str, kind: str = "project", steps: list[str] | None = None
    ) -> dict[str, Any]:
        gid = str(uuid.uuid4())
        now = _utc_now()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO goals
                        (goal_id, title, kind, status, priority, created_at, updated_at)
                    VALUES (:id, :t, :k, 'active', 0.5, :ts, :ts)
                    """
                ),
                {"id": gid, "t": title.strip() or "未命名目标", "k": kind, "ts": now},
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
        return await self.get_goal(gid)  # type: ignore[return-value]

    async def get_goal(self, goal_id: str) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT goal_id, title, kind, status, priority, created_at, updated_at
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
            "steps": [{"step_id": s[0], "text": s[1], "status": s[2]} for s in steps],
        }

    async def list_goals(self, *, status: str | None = "active") -> list[dict[str, Any]]:
        q = "SELECT goal_id, title, kind, status, priority, updated_at FROM goals"
        params: dict[str, Any] = {}
        if status:
            q += " WHERE status = :st"
            params["st"] = status
        q += " ORDER BY priority DESC, updated_at DESC LIMIT 20"
        async with self._engine.connect() as conn:
            rows = (await conn.execute(text(q), params)).all()
        return [
            {
                "goal_id": r[0],
                "title": r[1],
                "kind": r[2],
                "status": r[3],
                "priority": float(r[4]),
                "updated_at": r[5],
            }
            for r in rows
        ]

    async def advance_goal(self, goal_id: str) -> dict[str, Any] | None:
        async with self._engine.begin() as conn:
            pend = (
                await conn.execute(
                    text(
                        "SELECT step_id FROM goal_steps WHERE goal_id = :g "
                        "AND status = 'pending' ORDER BY created_at ASC LIMIT 1"
                    ),
                    {"g": goal_id},
                )
            ).first()
            if pend is None:
                await conn.execute(
                    text(
                        "UPDATE goals SET status = 'done', updated_at = :ts "
                        "WHERE goal_id = :g AND status = 'active'"
                    ),
                    {"g": goal_id, "ts": _utc_now()},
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
                            "WHERE goal_id = :g"
                        ),
                        {"ts": _utc_now(), "g": goal_id},
                    )
                else:
                    await conn.execute(
                        text("UPDATE goals SET updated_at = :ts WHERE goal_id = :g"),
                        {"ts": _utc_now(), "g": goal_id},
                    )
        return await self.get_goal(goal_id)

    async def set_goal_status(self, goal_id: str, status: str) -> dict[str, Any] | None:
        if status not in {"active", "paused", "done"}:
            raise ValueError("invalid status")
        async with self._engine.begin() as conn:
            await conn.execute(
                text("UPDATE goals SET status = :s, updated_at = :ts WHERE goal_id = :g"),
                {"s": status, "ts": _utc_now(), "g": goal_id},
            )
        return await self.get_goal(goal_id)


class InitiativeStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def propose(
        self, *, kind: str, reason: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        cid = str(uuid.uuid4())
        now = _utc_now()
        expires = (datetime.now(UTC) + timedelta(minutes=30)).isoformat()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO initiative_candidates
                        (candidate_id, kind, reason, payload, state, expires_at, created_at)
                    VALUES (:id, :k, :r, :p, 'proposed', :exp, :ts)
                    """
                ),
                {
                    "id": cid,
                    "k": kind,
                    "r": reason,
                    "p": json.dumps(payload or {}, ensure_ascii=False),
                    "exp": expires,
                    "ts": now,
                },
            )
        return {
            "candidate_id": cid,
            "kind": kind,
            "reason": reason,
            "state": "proposed",
            "expires_at": expires,
        }

    async def decide(self, candidate_id: str, *, accept: bool) -> dict[str, Any]:
        state = "accepted" if accept else "rejected"
        async with self._engine.begin() as conn:
            await conn.execute(
                text("UPDATE initiative_candidates SET state = :s WHERE candidate_id = :id"),
                {"s": state, "id": candidate_id},
            )
        return {"candidate_id": candidate_id, "state": state}

    async def list_proposed(self, limit: int = 10) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT candidate_id, kind, reason, payload, state, expires_at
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
            }
            for r in rows
        ]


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
