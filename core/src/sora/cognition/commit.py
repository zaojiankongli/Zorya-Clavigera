"""Unified cognitive snapshots and atomic owner commits (roadmap 11.2)."""

from __future__ import annotations

import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from sora.cognition.sources import validate_refs, validation_scope


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class CommitConflictError(RuntimeError):
    """A proposal was derived from a stale cognitive revision."""


@dataclass(frozen=True, slots=True)
class CognitiveSnapshot:
    revision: int
    memory_revision: int
    reset_at: str | None
    current_time: str
    views: dict[str, Any] = field(default_factory=dict)


ApplyChange = Callable[[AsyncConnection], Awaitable[dict[str, Any] | None]]


@dataclass
class OwnerChange:
    """One owner's atomic change inside a shared cognitive commit.

    ``evidence`` names the sources recorded in the trace (and validated first
    when ``validate_after`` is not set). ``validate_after`` supports cycles whose
    trigger evidence is created by an earlier change in the same batch: those
    refs are validated after the earlier change applied, inside the same
    transaction, so later owners can cite the cycle's own evidence. It may be a
    static list or a zero-argument callable evaluated at validation time (e.g.
    reading the id created by the first change in the batch).
    """

    owner: str
    evidence: list[str]
    apply: ApplyChange
    validate_after: list[str] | Callable[[], list[str]] | None = None
    change: dict[str, Any] = field(default_factory=dict)


class CognitiveCommitter:
    """Single-writer CAS ledger for state changes grounded in evidence."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def current_revision(self) -> int:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(text("SELECT revision FROM cognitive_state WHERE id = 1"))
            ).first()
        return int(row[0]) if row else 0

    async def snapshot(self, *, views: dict[str, Any] | None = None) -> CognitiveSnapshot:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT cognitive.revision,
                               memory.revision,
                               memory.reset_at
                        FROM cognitive_state AS cognitive
                        CROSS JOIN memory_context_state AS memory
                        WHERE cognitive.id = 1 AND memory.id = 1
                        """
                    )
                )
            ).first()
        return CognitiveSnapshot(
            revision=int(row[0]) if row else 0,
            memory_revision=int(row[1]) if row else 0,
            reset_at=row[2] if row else None,
            current_time=_utc_now(),
            views=dict(views or {}),
        )

    async def commit(
        self,
        *,
        owner: str,
        evidence: list[str],
        change: dict[str, Any],
        apply: ApplyChange,
        expected_revision: int | None = None,
    ) -> int:
        """Validate, apply and trace one atomic owner change.

        The callback receives the same transaction connection used for CAS and
        trace insertion. Any callback failure rolls back every owner write.
        """
        return await self.commit_many(
            changes=[
                OwnerChange(owner=owner, evidence=evidence, apply=apply, change=change)
            ],
            expected_revision=expected_revision,
        )

    async def commit_many(
        self,
        *,
        changes: list[OwnerChange],
        expected_revision: int | None = None,
    ) -> int:
        """Atomically commit every owner change with its own explanation trace.

        All changes share one SQLite transaction and one new cognitive
        revision. The batch is all-or-nothing: a validation failure or a
        callback error rolls back every owner write and no trace is kept.
        """
        if not changes:
            raise ValueError("commit_many requires at least one change")
        # One member cache for the whole batch transaction: owner refs and the
        # refs re-validated inside ``apply`` callbacks (episode create/continue)
        # dedupe at member level, and the cache dies with this transaction
        # (design: validate-refs-merge-design-20261009).
        async with self._engine.begin() as conn, validation_scope():
            # SQLite's single writer lock makes the read/compare/apply sequence
            # indivisible from another cognitive commit. The same statement
            # takes that lock and claims the next revision, so the counter is
            # bumped exactly once per batch. A stale ``expected_revision``
            # therefore raises *after* the bump; the enclosing transaction rolls
            # it back, and the compare still runs before any owner callback so
            # nothing that a rollback cannot undo has happened yet.
            now = _utc_now()
            row = (
                await conn.execute(
                    text(
                        """
                        UPDATE cognitive_state
                        SET revision = revision + 1, updated_at = :ts
                        WHERE id = 1
                        RETURNING revision
                        """
                    ),
                    {"ts": now},
                )
            ).first()
            new_revision = int(row[0])
            revision = new_revision - 1
            if expected_revision is not None and revision != expected_revision:
                raise CommitConflictError(
                    f"cognitive revision changed: expected {expected_revision}, got {revision}"
                )
            # Resolve and validate each change's refs exactly once, then reuse
            # that same list for the trace. The previous version evaluated the
            # validate_after callable twice per change - once to validate and
            # once to trace - which doubled the existence and tombstone lookups
            # and could in principle validate one set of refs while tracing
            # another. Resolution stays in apply order: validate_after may read
            # state an earlier change's apply just created (cycle evidence).
            # Duplicate validation is deduped at member level inside
            # validate_refs under this batch's validation_scope -- which also
            # covers apply callbacks re-validating the batch's own refs and
            # partial overlaps the old set-level skip could not see.
            validated_refs: list[list[str]] = []
            for ch in changes:
                refs = ch.validate_after if ch.validate_after is not None else ch.evidence
                if callable(refs):
                    refs = refs()
                refs = list(refs or [])
                if refs:
                    await validate_refs(conn, refs)
                validated_refs.append(refs)
                result = await ch.apply(conn)
                if result:
                    ch.change = {**ch.change, **result}
            # One executemany statement for the whole trace batch.
            trace_params = [
                {
                    "id": str(uuid.uuid4()),
                    "revision": new_revision,
                    "owner": ch.owner,
                    "evidence": json.dumps(refs or ch.evidence, ensure_ascii=False),
                    "change": json.dumps(ch.change, ensure_ascii=False),
                    "ts": now,
                }
                for ch, refs in zip(changes, validated_refs, strict=True)
            ]
            await conn.execute(
                text(
                    """
                    INSERT INTO commit_traces
                        (id, revision, owner, evidence_json, change_json, created_at)
                    VALUES (:id, :revision, :owner, :evidence, :change, :ts)
                    """
                ),
                trace_params,
            )
        return new_revision

    async def traces(self, *, limit: int = 20) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT id, revision, owner, evidence_json, change_json, created_at
                        FROM commit_traces ORDER BY revision DESC LIMIT :limit
                        """
                    ),
                    {"limit": limit},
                )
            ).mappings().all()
        return [
            {
                "id": row["id"],
                "revision": int(row["revision"]),
                "owner": row["owner"],
                "evidence": json.loads(row["evidence_json"]),
                "change": json.loads(row["change_json"]),
                "created_at": row["created_at"],
            }
            for row in rows
        ]
