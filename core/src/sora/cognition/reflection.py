from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.store import AssertionStatus


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class ReflectionStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def add_reflection(
        self, *, kind: str, text_content: str, evidence: list[str], confidence: float = 0.55
    ) -> dict[str, Any]:
        if not evidence:
            raise ValueError("reflection requires evidence refs")
        rid = str(uuid.uuid4())
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO reflections
                        (reflection_id, kind, text, evidence_json, confidence, status, created_at)
                    VALUES (:id, :k, :t, :e, :c, 'active', :ts)
                    """
                ),
                {
                    "id": rid,
                    "k": kind,
                    "t": text_content.strip(),
                    "e": json.dumps(evidence, ensure_ascii=False),
                    "c": confidence,
                    "ts": _utc_now(),
                },
            )
        return {
            "reflection_id": rid,
            "kind": kind,
            "text": text_content.strip(),
            "evidence": evidence,
        }

    async def list_active(self, limit: int = 10) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT reflection_id, kind, text, evidence_json, confidence "
                        "FROM reflections WHERE status = 'active' "
                        "ORDER BY created_at DESC LIMIT :lim"
                    ),
                    {"lim": limit},
                )
            ).all()
        return [
            {
                "reflection_id": r[0],
                "kind": r[1],
                "text": r[2],
                "evidence": json.loads(r[3] or "[]"),
                "confidence": float(r[4]),
            }
            for r in rows
        ]

    async def maybe_induct_from_assertions(self) -> list[dict[str, Any]]:
        """Evidence-backed insight when user repeats the same predicate."""
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT predicate, COUNT(*), GROUP_CONCAT(id)
                        FROM assertions
                        WHERE subject = 'user' AND status = :st
                        GROUP BY predicate
                        HAVING COUNT(*) >= 2
                        """
                    ),
                    {"st": AssertionStatus.ACTIVE.value},
                )
            ).all()
        # Note: supersede means count often 1; also scan historical superseded
        async with self._engine.connect() as conn:
            hist = (
                await conn.execute(
                    text(
                        """
                        SELECT predicate, COUNT(*), GROUP_CONCAT(id)
                        FROM assertions
                        WHERE subject = 'user'
                        GROUP BY predicate
                        HAVING COUNT(*) >= 2
                        """
                    )
                )
            ).all()
        created = []
        for pred, _n, ids in list(rows) + list(hist):
            evidence = [x for x in str(ids or "").split(",") if x][:5]
            if len(evidence) < 2:
                continue
            text_content = f"用户多次提及与「{pred}」相关的事（归纳自断言，非新事实）"
            created.append(
                await self.add_reflection(
                    kind="insight",
                    text_content=text_content,
                    evidence=evidence,
                    confidence=0.6,
                )
            )
        return created


class RetentionStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._ensured = False

    async def ensure_defaults(self) -> None:
        if self._ensured:
            return
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO retention_policies (name, max_rows, keep_days, enabled)
                    VALUES ('evidence', 5000, 365, 1)
                    ON CONFLICT(name) DO NOTHING
                    """
                )
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO retention_policies (name, max_rows, keep_days, enabled)
                    VALUES ('reflections', 200, 365, 1)
                    ON CONFLICT(name) DO NOTHING
                    """
                )
            )
        self._ensured = True

    async def apply_retention(self) -> list[dict[str, Any]]:
        """Archive overflow rows; never silent-delete user memory without forget."""
        await self.ensure_defaults()
        actions: list[dict[str, Any]] = []
        async with self._engine.connect() as conn:
            pols = (
                await conn.execute(
                    text("SELECT name, max_rows, keep_days, enabled FROM retention_policies")
                )
            ).all()
        for name, max_rows, _keep, enabled in pols:
            if not int(enabled):
                continue
            table = "evidence_events" if name == "evidence" else "reflections"
            id_col = "id" if name == "evidence" else "reflection_id"
            status_col = None if name == "evidence" else "status"
            async with self._engine.begin() as conn:
                total = (await conn.execute(text(f"SELECT COUNT(*) FROM {table}"))).scalar_one()
                overflow = int(total) - int(max_rows)
                count = 0
                if overflow > 0:
                    # archive oldest reflections; evidence is append-only — log only
                    if status_col:
                        rows = (
                            await conn.execute(
                                text(
                                    f"SELECT {id_col} FROM {table} ORDER BY created_at ASC LIMIT :n"
                                ),
                                {"n": overflow},
                            )
                        ).all()
                        for (rid,) in rows:
                            await conn.execute(
                                text(
                                    f"UPDATE {table} SET status = 'archived' WHERE {id_col} = :id"
                                ),
                                {"id": rid},
                            )
                            count += 1
                    else:
                        count = overflow  # report only
                aid = str(uuid.uuid4())
                action = "archive" if status_col else "observe_only"
                await conn.execute(
                    text(
                        """
                        INSERT INTO retention_actions
                            (action_id, policy, target_kind, action, count, created_at)
                        VALUES (:id, :p, :t, :a, :c, :ts)
                        """
                    ),
                    {
                        "id": aid,
                        "p": name,
                        "t": table,
                        "a": action,
                        "c": count,
                        "ts": _utc_now(),
                    },
                )
            actions.append({"policy": name, "action": action, "count": count})
        return actions
