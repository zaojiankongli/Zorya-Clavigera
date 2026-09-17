from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class SimulationStore:
    """Plan / counterfactual / creative simulation — isolated from evidence."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def _insert(
        self, *, kind: str, prompt: str, branches: list[dict[str, str]], world: str
    ) -> dict[str, Any]:
        sid = str(uuid.uuid4())
        now = _utc_now()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO simulations
                        (simulation_id, kind, prompt, world, status, created_at)
                    VALUES (:id, :k, :p, :w, 'done', :ts)
                    """
                ),
                {"id": sid, "k": kind, "p": prompt, "w": world, "ts": now},
            )
            for b in branches:
                await conn.execute(
                    text(
                        """
                        INSERT INTO simulation_branches
                            (branch_id, simulation_id, label, outcome_note, risk, created_at)
                        VALUES (:bid, :sid, :l, :o, :r, :ts)
                        """
                    ),
                    {
                        "bid": str(uuid.uuid4()),
                        "sid": sid,
                        "l": b["label"],
                        "o": b["outcome_note"],
                        "r": b.get("risk", "medium"),
                        "ts": now,
                    },
                )
        return {
            "simulation_id": sid,
            "kind": kind,
            "prompt": prompt,
            "world": world,
            "branches": branches,
        }

    async def plan_goal(self, *, goal_title: str, pending_steps: list[str]) -> dict[str, Any]:
        next_step = pending_steps[0] if pending_steps else "明确下一步"
        branches = [
            {
                "label": "立即做下一步",
                "outcome_note": f"推进：{next_step}",
                "risk": "low",
            },
            {
                "label": "跳过该步",
                "outcome_note": "可能拖延，目标保持 active",
                "risk": "medium",
            },
            {
                "label": "向用户求助",
                "outcome_note": "需要用户输入才能继续",
                "risk": "low",
            },
        ]
        return await self._insert(
            kind="plan",
            prompt=f"目标预演：{goal_title}",
            branches=branches,
            world="simulation",
        )

    async def counterfactual(self, *, event_summary: str) -> dict[str, Any]:
        branches = [
            {
                "label": "若当时更谨慎",
                "outcome_note": f"可能降低误解风险，但推进更慢（基于：{event_summary}）",
                "risk": "medium",
            },
            {
                "label": "若当时直接询问",
                "outcome_note": "证据会更清楚，避免臆测",
                "risk": "low",
            },
        ]
        return await self._insert(
            kind="counterfactual",
            prompt=f"反事实：{event_summary}",
            branches=branches,
            world="simulation",
        )

    async def list_simulations(self, limit: int = 10) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            sims = (
                await conn.execute(
                    text(
                        "SELECT simulation_id, kind, prompt, world, created_at "
                        "FROM simulations ORDER BY created_at DESC LIMIT :lim"
                    ),
                    {"lim": limit},
                )
            ).all()
            out = []
            for s in sims:
                branches = (
                    await conn.execute(
                        text(
                            "SELECT label, outcome_note, risk FROM simulation_branches "
                            "WHERE simulation_id = :id"
                        ),
                        {"id": s[0]},
                    )
                ).all()
                out.append(
                    {
                        "simulation_id": s[0],
                        "kind": s[1],
                        "prompt": s[2],
                        "world": s[3],
                        "created_at": s[4],
                        "branches": [
                            {"label": b[0], "outcome_note": b[1], "risk": b[2]} for b in branches
                        ],
                    }
                )
        return out
