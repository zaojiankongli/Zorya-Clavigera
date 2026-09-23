"""Prove the hot-path indexes are used, using EXPLAIN QUERY PLAN only.

Run: uv run --project core --directory core python scripts/explain_hotpaths.py

A query plan is a property of the schema and the statement, not of the machine,
so this is the evidence that the indexes added by 0024_hotpath_indexes are
actually reachable by the statements the runtime issues. It prints each plan and
exits non-zero when a statement that should use an index falls back to a full
table scan.
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

# (label, statement) pairs mirroring the runtime's actual WHERE/ORDER shapes.
CHECKS: tuple[tuple[str, str], ...] = (
    (
        "conversation.history",
        "SELECT id, conversation_id, role, content, status, run_id, seq, created_at "
        "FROM messages WHERE conversation_id = 'x' ORDER BY rowid DESC LIMIT 40",
    ),
    (
        "conversation.recover_incomplete_after_restart",
        "SELECT id, conversation_id, status, provider_profile, started_at, ended_at, error "
        "FROM runs WHERE status IN ('pending', 'streaming')",
    ),
    (
        "store.recent_tool_evidence",
        "SELECT operation_id, state FROM tool_operations WHERE run_id = 'x' ORDER BY created_at",
    ),
    (
        "retrieval.assertion_sources_by_evidence",
        "SELECT assertion_id FROM assertion_sources WHERE evidence_id = 'x'",
    ),
    (
        "emotion.list_episode_appraisals",
        "SELECT appraisal_id FROM appraisals WHERE episode_id = 'x' AND status = 'active' "
        "ORDER BY created_at",
    ),
    (
        "indexing.drain_outbox_pending",
        "SELECT outbox_id FROM index_outbox WHERE space_id = 'x' AND state = 'pending' "
        "ORDER BY created_at ASC LIMIT 50",
    ),
    (
        "indexing.vector_candidates_cache",
        "SELECT a.id FROM embedding_cache c JOIN assertions a ON a.id = c.target_id "
        "WHERE c.space_id = 'x' AND c.generation = 1 AND c.target_type = 'assertion' "
        "AND c.vector IS NOT NULL",
    ),
    (
        "gateway.message_by_run",
        "SELECT m.id FROM messages m WHERE m.run_id = 'x'",
    ),
    (
        "assertions.active_lookup",
        "SELECT id FROM assertions WHERE subject = 'user' AND predicate = 'name' "
        "AND status = 'active'",
    ),
    (
        # The entity_exact route compares lower(object) OR lower(subject). Without
        # expression indexes this degrades to a full scan as facts accumulate.
        "retrieval.entity_exact",
        "SELECT a.id FROM assertions a WHERE a.status = 'active' "
        "AND (lower(a.object) = 'x' OR lower(a.subject) = 'x') "
        "ORDER BY CASE WHEN lower(a.object) = 'x' THEN 0 ELSE 1 END, "
        "a.confidence DESC, a.id ASC LIMIT 64",
    ),
)


async def main() -> int:
    from sqlalchemy import text

    from sora.store import apply_migrations, create_engine, dispose_engine

    tmp = Path(tempfile.mkdtemp(prefix="sora-explain-"))
    engine = await create_engine(tmp / "plan.db")
    await apply_migrations(engine)
    failures = 0
    async with engine.connect() as conn:
        for label, statement in CHECKS:
            rows = (
                await conn.execute(text("EXPLAIN QUERY PLAN " + statement))
            ).all()
            plan = " | ".join(str(row[-1]) for row in rows)
            scans = "SCAN" in plan.upper()
            flag = "SCAN" if scans else "ok"
            print(f"[{flag:>4}] {label}\n         {plan}", flush=True)
            if scans:
                failures += 1
    await dispose_engine(engine)
    if failures:
        print(f"HOTPATH_PLAN_FAIL {failures} statement(s) fall back to a table scan")
        return 1
    print("HOTPATH_PLAN_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
