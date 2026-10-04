from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.sources import validate_refs
from sora.cognition.store import AssertionStatus


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class ReflectionStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def add_reflection(
        self,
        *,
        kind: str,
        text_content: str,
        evidence: list[str],
        confidence: float = 0.55,
        provisional: bool = False,
    ) -> dict[str, Any]:
        if not evidence:
            raise ValueError("reflection requires evidence refs")
        rid = str(uuid.uuid4())
        async with self._engine.begin() as conn:
            await conn.execute(
                text("UPDATE memory_context_state SET revision = revision WHERE id=1")
            )
            # Typed existence + tombstone validation (11.2): reflections may only
            # cite evidence, assertions, episodes or other reflections that exist
            # and are not forgotten. The batch is all-or-nothing.
            await validate_refs(conn, evidence)
            await conn.execute(
                text(
                    """
                    INSERT INTO reflections
                        (reflection_id, kind, text, evidence_json, confidence, status,
                         provisional, created_at)
                    VALUES (:id, :k, :t, :e, :c, 'active', :provisional, :ts)
                    """
                ),
                {
                    "id": rid,
                    "k": kind,
                    "t": text_content.strip(),
                    "e": json.dumps(evidence, ensure_ascii=False),
                    "c": confidence,
                    "provisional": 1 if provisional else 0,
                    "ts": _utc_now(),
                },
            )
        return {
            "reflection_id": rid,
            "kind": kind,
            "text": text_content.strip(),
            "evidence": evidence,
            "provisional": bool(provisional),
        }

    async def list_active(
        self, limit: int = 10, *, include_provisional: bool = False
    ) -> list[dict[str, Any]]:
        # The authoritative read the prompt consumes. Provisional candidates are
        # deliberately excluded by default: "she finished a step" is a fact, and
        # feeding it to the model unmarked is how a fact becomes a personality
        # claim nobody made (C3.3).
        clause = "" if include_provisional else "AND provisional = 0"
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT reflection_id, kind, text, evidence_json, confidence, provisional "
                        "FROM reflections WHERE status = 'active' " + clause +
                        " ORDER BY created_at DESC LIMIT :lim"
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
                "provisional": bool(r[5]),
            }
            for r in rows
        ]

    async def list_provisional(self, limit: int = 20) -> list[dict[str, Any]]:
        """Candidates awaiting a person's judgement (review surface)."""
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT reflection_id, kind, text, evidence_json, confidence, created_at "
                        "FROM reflections WHERE status = 'active' AND provisional = 1 "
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
                "created_at": r[5],
            }
            for r in rows
        ]

    async def promote(self, *, reflection_id: str) -> dict[str, Any] | None:
        """A person looks at a candidate and confirms it as an authoritative
        reflection. Only a provisional row can be promoted -- promoting
        something already authoritative is a no-op reported as such, not a
        second event. Unknown ids return None."""

        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT provisional FROM reflections "
                        "WHERE reflection_id = :id AND status = 'active'"
                    ),
                    {"id": reflection_id},
                )
            ).first()
            if row is None or not int(row[0]):
                return None
            await conn.execute(
                text(
                    "UPDATE reflections SET provisional = 0 WHERE reflection_id = :id"
                ),
                {"id": reflection_id},
            )
        return {"reflection_id": reflection_id, "provisional": False}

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
        # Include historical revisions, but never derive again from forgotten sources.
        async with self._engine.connect() as conn:
            hist = (
                await conn.execute(
                    text(
                        """
                        SELECT predicate, COUNT(*), GROUP_CONCAT(id)
                        FROM assertions
                        WHERE subject = 'user' AND status IN ('active', 'superseded')
                          AND NOT EXISTS (SELECT 1 FROM memory_tombstones t
                                          WHERE t.target_id = assertions.id)
                        GROUP BY predicate
                        HAVING COUNT(*) >= 2
                        """
                    )
                )
            ).all()
        created = []
        for pred, _n, ids in hist or rows:
            assertion_ids = [x for x in str(ids or "").split(",") if x][:5]
            if len(assertion_ids) < 2:
                continue
            text_content = f"用户多次提及与「{pred}」相关的事（归纳自断言，非新事实）"
            created.append(
                await self.add_reflection(
                    kind="insight",
                    text_content=text_content,
                    evidence=[f"assertion:{a}" for a in assertion_ids],
                    confidence=0.6,
                )
            )
        return created


# name -> (max_rows, keep_days). Trace tables follow the retention spec §6:
# a recent window keeps full traces, and nothing here silently deletes user
# memory. "evidence" is observe-only because raw evidence is append-only.
# policy name -> (table, id column, mode). mode is "archive" (keep the row,
# change status), "trim" (delete derived diagnostics), or "observe" (report
# only, because the table is an append-only ledger of raw evidence).
_POLICY_TARGETS: dict[str, tuple[str, str, str]] = {
    "evidence": ("evidence_events", "id", "observe"),
    "reflections": ("reflections", "reflection_id", "archive"),
    "retrieval_trace": ("memory_retrieval_traces", "id", "trim"),
    "commit_trace": ("commit_traces", "id", "trim"),
}

_DEFAULT_POLICIES: tuple[tuple[str, int, int], ...] = (
    ("evidence", 5000, 365),
    ("reflections", 200, 365),
    ("retrieval_trace", 2000, 30),
    ("commit_trace", 2000, 30),
)


class RetentionStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._ensured = False

    async def ensure_defaults(self) -> None:
        if self._ensured:
            return
        async with self._engine.begin() as conn:
            for name, max_rows, keep_days in _DEFAULT_POLICIES:
                await conn.execute(
                    text(
                        """
                        INSERT INTO retention_policies (name, max_rows, keep_days, enabled)
                        VALUES (:name, :max_rows, :keep_days, 1)
                        ON CONFLICT(name) DO NOTHING
                        """
                    ),
                    {"name": name, "max_rows": max_rows, "keep_days": keep_days},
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
            plan = _POLICY_TARGETS.get(name)
            if plan is None:
                continue
            table, id_col, mode = plan
            async with self._engine.begin() as conn:
                total = (await conn.execute(text(f"SELECT COUNT(*) FROM {table}"))).scalar_one()
                overflow = int(total) - int(max_rows)
                count = 0
                if overflow > 0:
                    if mode == "archive":
                        # Reflections keep their row; status carries the state.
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
                    elif mode == "trim":
                        # Diagnostic traces: bounded window, oldest first. This
                        # deletes only derived diagnostics, never user memory or
                        # the evidence a user asked to keep.
                        #
                        # The delete uses a LIMITed subquery rather than an
                        # expanding IN list. A parameter list is capped by
                        # SQLITE_MAX_VARIABLE_NUMBER (32766 here), so a backlog
                        # larger than that would fail the whole retention run;
                        # a subquery has no such ceiling and needs no round trip
                        # to fetch the ids first.
                        result = await conn.execute(
                            text(
                                f"DELETE FROM {table} WHERE rowid IN ("
                                f"  SELECT rowid FROM {table} ORDER BY created_at ASC LIMIT :n"
                                f")"
                            ),
                            {"n": overflow},
                        )
                        count = int(result.rowcount or 0)
                    else:
                        count = overflow  # observe only: raw evidence is append-only
                aid = str(uuid.uuid4())
                action = {"archive": "archive", "trim": "trim", "observe": "observe_only"}[mode]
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

    async def restore_archived(self, *, reflection_id: str) -> dict[str, Any] | None:
        """Restore an archived reflection to active (11.9: 归档后可恢复).

        Capacity archival keeps the row (status='archived'); this flips it
        back without touching created_at, so the audit trail and evidence
        references survive the round trip. Unknown or non-archived ids
        return None — restoring is only meaningful from the archived state.
        """
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text("SELECT status FROM reflections WHERE reflection_id = :id"),
                    {"id": reflection_id},
                )
            ).first()
            if row is None or row[0] != "archived":
                return None
            await conn.execute(
                text(
                    "UPDATE reflections SET status = 'active' "
                    "WHERE reflection_id = :id"
                ),
                {"id": reflection_id},
            )
        return {"reflection_id": reflection_id, "status": "active"}

    async def archived(self, *, limit: int = 50) -> list[dict[str, Any]]:
        """List archived reflections so a restore target can be found."""
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT reflection_id, kind, text, created_at FROM reflections "
                        "WHERE status = 'archived' ORDER BY created_at DESC LIMIT :lim"
                    ),
                    {"lim": limit},
                )
            ).all()
        return [
            {"reflection_id": r[0], "kind": r[1], "text": r[2], "created_at": r[3]}
            for r in rows
        ]
