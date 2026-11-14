"""Prove the hot-path indexes are used, using EXPLAIN QUERY PLAN only.

Run: uv run --project core --directory core python scripts/explain_hotpaths.py

A query plan is a property of the schema and the statement, not of the machine,
so this is the evidence that the indexes added by migrations 0024+ are
actually reachable by the statements the runtime issues. It prints each plan and
exits non-zero when a statement that should use an index falls back to a full
table scan.
"""

from __future__ import annotations

import asyncio
import shutil
import sys
import tempfile
from pathlib import Path

from sora.scratch import pin_scratch_root_or_force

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
        "indexing.vector_candidates.scoped",
        "SELECT a.id, a.subject, a.predicate, a.object, a.status, a.created_at, c.vector "
        "FROM embedding_cache c JOIN assertions a ON a.id = c.target_id "
        "WHERE c.space_id = 'x' AND c.generation = 1 AND c.target_type = 'assertion' "
        "AND c.vector IS NOT NULL AND a.id IN ('a', 'b', 'c', 'd', 'e')",
    ),
    (
        "indexing.enqueue_batch.assertion_status",
        "SELECT id, status FROM assertions WHERE id IN ('a', 'b', 'c')",
    ),
    (
        "indexing.enqueue_batch.tombstones",
        "SELECT target_id FROM memory_tombstones "
        "WHERE target_id IN ('a', 'b', 'c') "
        "AND target_type IN ('assertion', 'assertion:assertions-v1')",
    ),
    (
        "gateway.message_by_run",
        "SELECT m.id FROM messages m WHERE m.run_id = 'x'",
    ),
    (
        "conversation.recent_tool_evidence",
        "SELECT kind, content, created_at FROM interaction_evidence "
        "WHERE kind IN ('tool_proposal', 'tool_result') "
        "AND memory_revision = "
        "(SELECT revision FROM memory_context_state WHERE id = 1) "
        "ORDER BY rowid DESC LIMIT 4",
    ),
    (
        "activity.prompt_agreements",
        "SELECT agreement_id, text, source, created_at "
        "FROM relationship_agreements "
        "WHERE status = 'active' "
        "AND memory_revision = "
        "(SELECT revision FROM memory_context_state WHERE id = 1) "
        "ORDER BY created_at ASC",
    ),
    (
        "assertions.active_lookup",
        "SELECT id FROM assertions WHERE subject = 'user' AND predicate = 'name' "
        "AND status = 'active'",
    ),
    (
        "commit.snapshot",
        "SELECT cognitive.revision, memory.revision, memory.reset_at "
        "FROM cognitive_state AS cognitive "
        "CROSS JOIN memory_context_state AS memory "
        "WHERE cognitive.id = 1 AND memory.id = 1",
    ),
    (
        "relationship.prompt_view",
        "SELECT si.core_stance, rs.trust, rs.boundary_json, mcs.revision "
        "FROM self_identity AS si "
        "CROSS JOIN relationship_state AS rs "
        "CROSS JOIN memory_context_state AS mcs "
        "WHERE si.id = 1 AND rs.id = 1 AND mcs.id = 1",
    ),
    (
        "sources.validate_refs.batch",
        "SELECT 'evidence' AS kind, 'e1' AS target, "
        "EXISTS(SELECT 1 FROM evidence_events WHERE id = 'e1') AS found, "
        "EXISTS(SELECT 1 FROM memory_tombstones WHERE target_id = 'e1') AS tombstoned "
        "UNION ALL SELECT 'evidence', 'e2', "
        "EXISTS(SELECT 1 FROM evidence_events WHERE id = 'e2'), "
        "EXISTS(SELECT 1 FROM memory_tombstones WHERE target_id = 'e2')",
    ),
    (
        "activity.project_list",
        "SELECT project_id, title, updated_at FROM shared_projects "
        "ORDER BY updated_at DESC LIMIT 20",
    ),
    (
        "activity.project_versions_bounded",
        "SELECT artifact_id, version, content FROM project_artifacts "
        "WHERE project_id = 'x' ORDER BY version DESC LIMIT 20",
    ),
    (
        "activity.project_contributions_bounded",
        "SELECT id, author, text FROM project_contributions "
        "WHERE project_id = 'x' ORDER BY created_at DESC LIMIT 20",
    ),
    (
        "activity.project_questions_open",
        "SELECT id, question FROM project_questions "
        "WHERE project_id = 'x' AND status = 'open' "
        "ORDER BY created_at DESC LIMIT 20",
    ),
    (
        "activity.project_decisions_recent",
        "SELECT decision_id, selected_option FROM project_decisions "
        "WHERE project_id = 'x' ORDER BY created_at DESC LIMIT 20",
    ),
    (
        "activity.project_next_step",
        "SELECT next_step_id, text FROM project_next_steps "
        "WHERE project_id = 'x' AND status IN ('proposed', 'ready', 'waiting') "
        "ORDER BY updated_at DESC LIMIT 1",
    ),
    # Retention runs on every policy pass over a table that keeps its dead rows on
    # purpose, so the candidate query is measured against the live set only
    # (migration 0036's partial index). Without it the query sorts every live row
    # in a temp B-tree. The `COUNT(*) WHERE status='active'` shape is deliberately
    # NOT checked here: on this script's empty database the planner picks a scan
    # regardless of the index, so the assertion would be noise. It is asserted at a
    # real backlog in tests/test_perf_hotpaths.py's archival test instead.
    (
        "retention.reflection_archive_candidates",
        "SELECT reflection_id FROM reflections WHERE status = 'active' "
        "ORDER BY created_at ASC LIMIT 10",
    ),
)


def retrieval_checks() -> tuple[tuple[str, str], ...]:
    """Build plans from the same filters and ordering policy used at runtime."""
    from sora.cognition.prefetch import (
        EVALUATION_PREFETCH_REGISTRY,
        render_prefetch_order,
    )
    from sora.cognition.retrieval import (
        _ANSWERABLE,
        _COLUMNS,
        _EVENT_JOIN,
        _HISTORICAL,
        _SALIENCE_JOIN,
        _STATS_JOIN,
    )

    # 与运行时路由相同的 join 组合；_COLUMNS 引用这些别名，缺一个就是
    # 「no such column」而不是计划读数。
    joins = f"{_EVENT_JOIN} {_SALIENCE_JOIN} {_STATS_JOIN}"

    policies = tuple(
        (policy.name, policy) for policy in EVALUATION_PREFETCH_REGISTRY.policies
    )
    checks: list[tuple[str, str]] = []
    for name, policy in policies:
        predicate_order = render_prefetch_order(
            policy, "user_predicate", time_ordered=False, earliest=False
        )
        entity_order = render_prefetch_order(
            policy, "entity_exact", time_ordered=False, earliest=False
        ).replace(":anchor", "'咖啡'")
        fts_order = render_prefetch_order(
            policy, "fts_literal", time_ordered=False, earliest=False
        )
        checks.extend(
            (
                (
                    f"retrieval.predicate.active.{name}",
                    f"SELECT {_COLUMNS} FROM assertions a {joins} "
                    f"WHERE {_ANSWERABLE} AND a.subject = 'user' AND a.predicate = 'likes' "
                    f"ORDER BY {predicate_order} LIMIT 64",
                ),
                (
                    f"retrieval.entity_exact.active.{name}",
                    f"SELECT {_COLUMNS} FROM assertions a {joins} "
                    f"WHERE {_ANSWERABLE} "
                    "AND (lower(a.object) = '咖啡' OR lower(a.subject) = '咖啡') "
                    f"ORDER BY {entity_order} LIMIT 64",
                ),
                (
                    f"retrieval.fts_literal.active.{name}",
                    f"SELECT {_COLUMNS}, bm25(assertion_search) AS fts_rank "
                    "FROM assertion_search s JOIN assertions a ON a.id = s.assertion_id "
                    f"{joins} "
                    "WHERE assertion_search MATCH '\"咖\" OR \"啡\"' "
                    f"AND {_ANSWERABLE} "
                    f"ORDER BY {fts_order} LIMIT 64",
                ),
            )
        )
    historical_order = render_prefetch_order(
        EVALUATION_PREFETCH_REGISTRY.select("salience_aware"),
        "user_predicate",
        time_ordered=True,
        earliest=True,
    )
    checks.append(
        (
            "retrieval.predicate.historical_tombstone_safety",
            f"SELECT {_COLUMNS} FROM assertions a {joins} "
            f"WHERE {_HISTORICAL} AND a.subject = 'user' AND a.predicate = 'name' "
            f"ORDER BY {historical_order} LIMIT 64",
        )
    )
    nickname_order = render_prefetch_order(
        EVALUATION_PREFETCH_REGISTRY.select("salience_aware"),
        "user_predicate",
        time_ordered=False,
        earliest=False,
    )
    checks.append(
        (
            "retrieval.nickname.current",
            f"SELECT {_COLUMNS} FROM assertions a {joins} "
            f"WHERE {_ANSWERABLE} AND a.subject = 'user' AND a.predicate = 'name' "
            f"ORDER BY {nickname_order} LIMIT 64",
        )
    )
    # 触发式记忆通道（cognition/triggers.py）的每轮查询，同一 join 组合；
    # 排序子句从运行时模块导入（TRIGGER_ORDER）：运行时改排序时这条探针
    # 跟着改，不会量一个已经不存在的查询。
    from sora.cognition.triggers import TRIGGER_ORDER

    checks.append(
        (
            "retrieval.triggers.context",
            f"SELECT {_COLUMNS} "
            "FROM assertion_search s JOIN assertions a ON a.id = s.assertion_id "
            f"{joins} "
            "WHERE assertion_search MATCH '\"咖\" OR \"啡\"' "
            f"AND {_ANSWERABLE} "
            f"{TRIGGER_ORDER} "
            "LIMIT 8",
        )
    )
    return tuple(checks)


async def main() -> int:
    pin_scratch_root_or_force()
    from sqlalchemy import text

    from sora.store import apply_migrations, create_engine, dispose_engine

    tmp = Path(tempfile.mkdtemp(prefix="sora-explain-"))
    engine = await create_engine(tmp / "plan.db")
    await apply_migrations(engine)
    failures = 0
    async with engine.connect() as conn:
        for label, statement in (*CHECKS, *retrieval_checks()):
            rows = (
                await conn.execute(text("EXPLAIN QUERY PLAN " + statement))
            ).all()
            plan_details = [str(row[-1]) for row in rows]
            plan = " | ".join(plan_details)
            normalized_plan = plan.upper().replace("SCAN CONSTANT ROW", "")
            ordinary_scans = [
                detail
                for detail in plan_details
                if "SCAN " in detail.upper()
                and "SCAN CONSTANT ROW" not in detail.upper()
                and "USING INDEX" not in detail.upper()
                and not (
                    label.startswith(("retrieval.fts_literal.", "retrieval.triggers."))
                    and "VIRTUAL TABLE INDEX" in detail.upper()
                )
            ]
            scans = bool(ordinary_scans)
            flag = "SCAN" if scans else "ok"
            print(f"[{flag:>4}] {label}\n         {plan}", flush=True)
            if scans:
                failures += 1
            if label.startswith("retrieval.predicate.") and not scans:
                if "IDX_ASSERTIONS_ACTIVE" not in normalized_plan:
                    print("         missing indexed user/predicate assertion lookup", flush=True)
                    failures += 1
            if label == "retrieval.nickname.current" and not scans:
                if "IDX_ASSERTIONS_ACTIVE" not in normalized_plan:
                    print("         missing indexed current-name assertion lookup", flush=True)
                    failures += 1
                if "IDX_ASSERTION_SALIENCE_ACTIVE" not in normalized_plan:
                    print("         missing indexed active-salience join", flush=True)
                    failures += 1
            if label.startswith("retrieval.entity_exact.") and not scans:
                if not all(
                    index in normalized_plan
                    for index in ("IDX_ASSERTIONS_LOWER_OBJECT", "IDX_ASSERTIONS_LOWER_SUBJECT")
                ):
                    print("         missing indexed exact object/subject lookup", flush=True)
                    failures += 1
            if label.startswith(
                ("retrieval.fts_literal.", "retrieval.triggers.")
            ) and not scans:
                if "VIRTUAL TABLE INDEX" not in normalized_plan:
                    print("         missing FTS virtual-table search", flush=True)
                    failures += 1
            if label.startswith(
                (
                    "retrieval.predicate.",
                    "retrieval.entity_exact.",
                    "retrieval.fts_literal.",
                    "retrieval.triggers.",
                )
            ) and not scans:
                if "IDX_ASSERTION_SALIENCE_ACTIVE" not in normalized_plan:
                    print("         missing indexed active-salience join", flush=True)
                    failures += 1
            if label == "sources.validate_refs.batch" and not scans:
                uses_source_keys = all(
                    f"SEARCH {table}" in normalized_plan
                    for table in ("EVIDENCE_EVENTS", "MEMORY_TOMBSTONES")
                )
                if not uses_source_keys:
                    print("         missing indexed source/tombstone lookup", flush=True)
                    failures += 1
            if label == "indexing.enqueue_batch.assertion_status" and not scans:
                if "SQLITE_AUTOINDEX_ASSERTIONS_1" not in normalized_plan:
                    print("         missing primary-key assertion status lookup", flush=True)
                    failures += 1
            if label == "indexing.enqueue_batch.tombstones" and not scans:
                if "SQLITE_AUTOINDEX_MEMORY_TOMBSTONES_1" not in normalized_plan:
                    print("         missing primary-key tombstone lookup", flush=True)
                    failures += 1
            if label == "conversation.recent_tool_evidence" and not scans:
                if "IDX_INTERACTION_EVIDENCE_REVISION" not in normalized_plan:
                    print("         missing current-memory revision lookup", flush=True)
                    failures += 1
            if label == "activity.prompt_agreements" and not scans:
                if "IDX_RELATIONSHIP_AGREEMENTS_PROMPT" not in normalized_plan:
                    print("         missing current-memory agreement lookup", flush=True)
                    failures += 1
            if label.startswith("retention.reflection") and not scans:
                if "IDX_REFLECTIONS_ACTIVE_CREATED" not in normalized_plan:
                    print("         missing the partial live-reflection index", flush=True)
                    failures += 1
            if label == "indexing.vector_candidates.scoped" and not scans:
                if not all(
                    index in normalized_plan
                    for index in ("IDX_EMB_CACHE_TARGET", "SQLITE_AUTOINDEX_ASSERTIONS_1")
                ):
                    print("         missing scoped cache/assertion lookup", flush=True)
                    failures += 1
    await dispose_engine(engine)
    shutil.rmtree(tmp, ignore_errors=True)
    if failures:
        print(f"HOTPATH_PLAN_FAIL {failures} statement(s) fall back to a table scan")
        return 1
    print("HOTPATH_PLAN_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
