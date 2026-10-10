from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

CLAIM_THRESHOLD = 0.6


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
        return {
            "trial_id": tid,
            "capability_id": capability_id,
            "outcome": outcome,
            "confidence": conf,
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
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text("SELECT capability_id, name, version, status, risk FROM capabilities")
                )
            ).all()
        return [
            {
                "capability_id": r[0],
                "name": r[1],
                "version": r[2],
                "status": r[3],
                "risk": r[4],
            }
            for r in rows
        ]
