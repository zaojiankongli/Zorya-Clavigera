from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

logger = logging.getLogger(__name__)


async def _project_source_lineage_available(conn: AsyncConnection) -> bool:
    columns = {
        row[1]
        for row in (
            await conn.execute(text("PRAGMA table_info(shared_projects)"))
        ).all()
    }
    return "source_evidence_id" in columns


async def _invalidate_shared_project_projections(
    conn: AsyncConnection,
    invalid_refs: set[str],
    reason: str,
    now: str,
) -> set[str]:
    """Invalidate project/initiative descendants of forgotten evidence.

    This is deliberately a static owner table, not a generic ORM cascade:
    every derived table is explicit, auditable, and fail-closed. The column
    existence guard keeps the 0020 legacy migration compatible with databases
    that predate the 0026 project lineage fields.
    """

    if not invalid_refs or not await _project_source_lineage_available(conn):
        return set()
    refs = sorted(ref for ref in invalid_refs if ref)
    if not refs:
        return set()
    ids_param = bindparam("refs", expanding=True)
    project_rows = (
        await conn.execute(
            text(
                """
                SELECT project_id FROM shared_projects
                WHERE source_evidence_id IN :refs
                UNION
                SELECT project_id FROM project_artifacts
                WHERE source_evidence_id IN :refs
                UNION
                SELECT project_id FROM project_contributions
                WHERE source_evidence_id IN :refs
                UNION
                SELECT project_id FROM project_questions
                WHERE source_evidence_id IN :refs
                UNION
                SELECT project_id FROM project_decisions
                WHERE source_evidence_id IN :refs
                UNION
                SELECT project_id FROM project_next_steps
                WHERE source_evidence_id IN :refs
                """
            ).bindparams(ids_param),
            {"refs": refs},
        )
    ).scalars().all()
    project_ids = sorted({str(project_id) for project_id in project_rows if project_id})

    agreement_ids = [
        str(agreement_id)
        for agreement_id in (
            await conn.execute(
                text(
                    """
                    SELECT agreement_id FROM relationship_agreements
                    WHERE source_evidence_id IN :refs
                    """
                ).bindparams(bindparam("refs", expanding=True)),
                {"refs": refs},
            )
        ).scalars().all()
        if agreement_id
    ]
    initiative_ids = [
        str(candidate_id)
        for candidate_id in (
            await conn.execute(
                text(
                    """
                    SELECT candidate_id FROM initiative_candidates
                    WHERE source_evidence_id IN :refs AND state = 'proposed'
                    """
                ).bindparams(bindparam("refs", expanding=True)),
                {"refs": refs},
            )
        ).scalars().all()
        if candidate_id
    ]

    derived_ids: set[str] = set(project_ids) | set(agreement_ids) | set(initiative_ids)
    child_target_ids: dict[str, list[str]] = {}
    episode_ids: list[str] = []
    if project_ids:
        project_param = bindparam("project_ids", expanding=True)
        child_tables = (
            ("project_artifacts", "artifact_id", "project_artifact"),
            ("project_contributions", "id", "project_contribution"),
            ("project_questions", "id", "project_question"),
            ("project_decisions", "decision_id", "project_decision"),
            ("project_next_steps", "next_step_id", "project_next_step"),
        )
        for table, key, target_type in child_tables:
            rows = (
                await conn.execute(
                    text(
                        f"SELECT {key} FROM {table} "
                        "WHERE project_id IN :project_ids"
                    ).bindparams(project_param),
                    {"project_ids": project_ids},
                )
            ).scalars().all()
            typed_ids = [str(row) for row in rows if row]
            child_target_ids[target_type] = typed_ids
            derived_ids.update(typed_ids)

        episode_ids = [
            str(episode_id)
            for episode_id in (
                await conn.execute(
                    text(
                        """
                        SELECT id FROM episodes
                        WHERE activity_id IN :project_ids
                        """
                    ).bindparams(project_param),
                    {"project_ids": project_ids},
                )
            ).scalars().all()
            if episode_id
        ]
        derived_ids.update(episode_ids)
        if episode_ids:
            await conn.execute(
                text(
                    """
                    UPDATE episodes
                    SET status = 'invalidated', summary = '',
                        subjective_summary = '', closure_state = 'invalidated'
                    WHERE id IN :episode_ids
                    """
                ).bindparams(bindparam("episode_ids", expanding=True)),
                {"episode_ids": episode_ids},
            )
            await conn.execute(
                text(
                    """
                    UPDATE appraisals SET status = 'invalidated'
                    WHERE episode_id IN :episode_ids AND status = 'active'
                    """
                ).bindparams(bindparam("episode_ids", expanding=True)),
                {"episode_ids": episode_ids},
            )

        await conn.execute(
            text(
                """
                UPDATE shared_projects
                SET status = 'invalidated', title = '', shared_goal = '',
                    participant_roles_json = '{}', waiting_on = NULL,
                    state_revision = state_revision + 1, updated_at = :ts
                WHERE project_id IN :project_ids
                """
            ).bindparams(project_param),
            {"project_ids": project_ids, "ts": now},
        )
        await conn.execute(
            text(
                """
                UPDATE project_artifacts
                SET status = 'invalidated', content = ''
                WHERE project_id IN :project_ids
                """
            ).bindparams(project_param),
            {"project_ids": project_ids},
        )
        await conn.execute(
            text(
                """
                UPDATE project_contributions
                SET status = 'invalidated', text = ''
                WHERE project_id IN :project_ids
                """
            ).bindparams(project_param),
            {"project_ids": project_ids},
        )
        await conn.execute(
            text(
                """
                UPDATE project_questions
                SET status = 'invalidated', question = '', resolved_at = :ts
                WHERE project_id IN :project_ids
                """
            ).bindparams(project_param),
            {"project_ids": project_ids, "ts": now},
        )
        await conn.execute(
            text(
                """
                UPDATE project_decisions
                SET status = 'invalidated', question = '',
                    selected_option = '', rationale = ''
                WHERE project_id IN :project_ids
                """
            ).bindparams(project_param),
            {"project_ids": project_ids},
        )
        await conn.execute(
            text(
                """
                UPDATE project_next_steps
                SET status = 'invalidated', text = '', waiting_on = NULL,
                    updated_at = :ts
                WHERE project_id IN :project_ids
                """
            ).bindparams(project_param),
            {"project_ids": project_ids, "ts": now},
        )

    if agreement_ids:
        await conn.execute(
            text(
                """
                UPDATE relationship_agreements
                SET status = 'invalidated', text = '', superseded_at = :ts
                WHERE agreement_id IN :agreement_ids
                """
            ).bindparams(bindparam("agreement_ids", expanding=True)),
            {"agreement_ids": agreement_ids, "ts": now},
        )
    if initiative_ids:
        await conn.execute(
            text(
                """
                UPDATE initiative_candidates
                SET state = 'cancelled', payload = '{}'
                WHERE candidate_id IN :initiative_ids
                """
            ).bindparams(bindparam("initiative_ids", expanding=True)),
            {"initiative_ids": initiative_ids},
        )

    target_types = (
        ("shared_project", project_ids),
        ("episode", episode_ids),
        ("relationship_agreement", agreement_ids),
        ("initiative", initiative_ids),
        ("project_artifact", child_target_ids.get("project_artifact", [])),
        ("project_contribution", child_target_ids.get("project_contribution", [])),
        ("project_question", child_target_ids.get("project_question", [])),
        ("project_decision", child_target_ids.get("project_decision", [])),
        ("project_next_step", child_target_ids.get("project_next_step", [])),
    )
    for target_type, target_ids in target_types:
        for target_id in target_ids:
            await conn.execute(
                text(
                    """
                    INSERT OR IGNORE INTO memory_tombstones
                        (target_type, target_id, reason, created_at)
                    VALUES (:target_type, :target_id, :reason, :ts)
                    """
                ),
                {
                    "target_type": target_type,
                    "target_id": target_id,
                    "reason": reason,
                    "ts": now,
                },
            )
    return derived_ids


async def invalidate_projections(
    conn: AsyncConnection, invalid_refs: set[str], reason: str, now: str
) -> None:
    """Invalidate episode/reflection descendants, including multi-hop references."""
    invalid_refs = set(invalid_refs)
    invalid_refs.update(
        await _invalidate_shared_project_projections(conn, invalid_refs, reason, now)
    )
    episodes = (
        await conn.execute(
            text("""
        SELECT episode_id, evidence_id FROM episode_evidence
    """)
        )
    ).all()
    for episode_id, evidence_id in episodes:
        if evidence_id in invalid_refs:
            invalid_refs.add(episode_id)
            # 与项目经历那条失效路径（_invalidate_shared_project_projections）
            # 保持同一形状：派生文本与闭包状态一起清空，否则被遗忘的证据摘要
            # 仍留在 subjective_summary 列里。
            await conn.execute(
                text("""
                UPDATE episodes
                SET status = 'invalidated', summary = '',
                    subjective_summary = '', closure_state = 'invalidated'
                WHERE id = :id
            """),
                {"id": episode_id},
            )
            await conn.execute(
                text("""
                INSERT OR IGNORE INTO memory_tombstones
                    (target_type, target_id, reason, created_at)
                VALUES ('episode', :id, :reason, :ts)
            """),
                {"id": episode_id, "reason": reason, "ts": now},
            )
            # Forgotten sources invalidate the episode's multi-perspective
            # appraisals too, so stale evaluations cannot shape later context (11.3).
            await conn.execute(
                text("""
                UPDATE appraisals SET status = 'invalidated'
                WHERE episode_id = :id AND status = 'active'
            """),
                {"id": episode_id},
            )
    pending = list(
        (
            await conn.execute(
                text("""
        SELECT reflection_id, evidence_json FROM reflections WHERE status != 'invalidated'
    """)
            )
        ).all()
    )
    while pending:
        remainder = []
        for rid, evidence_json in pending:
            refs = {str(ref).split(":", 1)[-1] for ref in json.loads(evidence_json)}
            if refs & invalid_refs:
                await conn.execute(
                    text("""
                    UPDATE reflections SET status = 'invalidated' WHERE reflection_id = :id
                """),
                    {"id": rid},
                )
                invalid_refs.add(rid)
                await conn.execute(
                    text("""
                    INSERT OR IGNORE INTO memory_tombstones
                        (target_type, target_id, reason, created_at)
                    VALUES ('reflection', :id, :reason, :ts)
                """),
                    {"id": rid, "reason": reason, "ts": now},
                )
            else:
                remainder.append((rid, evidence_json))
        if len(remainder) == len(pending):
            break
        pending = remainder


async def clear_forgotten_nickname(conn: AsyncConnection) -> None:
    exists = (
        await conn.execute(
            text("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'onboarding_state'")
        )
    ).first()
    if exists:
        await conn.execute(
            text("""
            UPDATE onboarding_state SET nickname = NULL WHERE nickname IN (
                SELECT object FROM assertions WHERE status = 'deleted'
                AND subject = 'user' AND predicate IN ('name', 'name_avoid')
            )
        """)
        )


async def _close_derived_entities(
    conn: AsyncConnection, evidence_ids: list[str], reason: str, now: str
) -> None:
    """Close name-derived entities when their derivation evidence is forgotten.

    Entities are derived after the cognitive commit (not inside it), so their
    lineage is the alias row's ``source_evidence_id`` (0038) rather than a
    commit trace. Forgetting an evidence deletes exactly the aliases it
    derived; an entity survives while any alias that is not being deleted
    keeps it alive, and only an orphan is closed (status ``forgotten``, label
    blanked) so「阿策」can no longer reach the prompt via ``candidates_for``.
    Aliases with a NULL source (pre-0038 rows, IPC ENTITY_RESOLVE) never close
    here -- no account to close on; the slice doc records that boundary.
    """

    if not evidence_ids:
        return
    doomed = bindparam("ids", expanding=True)
    # An orphan is an entity all of whose aliases are being deleted: it has at
    # least one doomed alias and none that would survive the DELETE below.
    orphaned = (
        (
            await conn.execute(
                text(
                    """
                    SELECT e.entity_id FROM entities e
                    WHERE e.lifecycle_status = 'active'
                      AND EXISTS (
                          SELECT 1 FROM entity_aliases gone
                          WHERE gone.entity_id = e.entity_id
                            AND gone.source_evidence_id IN :ids
                      )
                      AND NOT EXISTS (
                          SELECT 1 FROM entity_aliases stay
                          WHERE stay.entity_id = e.entity_id
                            AND (stay.source_evidence_id IS NULL
                                 OR stay.source_evidence_id NOT IN :ids)
                      )
                    """
                ).bindparams(doomed),
                {"ids": evidence_ids},
            )
        )
        .scalars()
        .all()
    )
    deleted_aliases = (
        (
            await conn.execute(
                text(
                    "SELECT alias FROM entity_aliases WHERE source_evidence_id IN :ids"
                ).bindparams(bindparam("ids", expanding=True)),
                {"ids": evidence_ids},
            )
        )
        .scalars()
        .all()
    )
    await conn.execute(
        text("DELETE FROM entity_aliases WHERE source_evidence_id IN :ids").bindparams(
            bindparam("ids", expanding=True)
        ),
        {"ids": evidence_ids},
    )
    for entity_id in orphaned:
        await conn.execute(
            text(
                "UPDATE entities SET lifecycle_status = 'forgotten', canonical_label = '' "
                "WHERE entity_id = :id AND lifecycle_status = 'active'"
            ),
            {"id": entity_id},
        )
    for target_type, target_ids in (("entity", orphaned), ("entity_alias", deleted_aliases)):
        for target_id in target_ids:
            await conn.execute(
                text(
                    """
                    INSERT OR IGNORE INTO memory_tombstones
                        (target_type, target_id, reason, created_at)
                    VALUES (:ttype, :id, :reason, :ts)
                """
                ),
                {"ttype": target_type, "id": target_id, "reason": reason, "ts": now},
            )


async def invalidate_assertions(
    conn: AsyncConnection, assertion_ids: set[str], reason: str, now: str
) -> set[str]:
    """Share the historical-value/source closure between live forget and upgrades."""
    affected = set(assertion_ids)
    for assertion_id in assertion_ids:
        target = (
            await conn.execute(
                text("SELECT subject, predicate, object FROM assertions WHERE id = :id"),
                {"id": assertion_id},
            )
        ).first()
        if target is None:
            continue
        # Include prior versions of this value, so old support cannot resurrect it.
        opposite = {
            "likes": "dislikes",
            "dislikes": "likes",
            "name": "name_avoid",
            "name_avoid": "name",
        }.get(target.predicate)
        matching = (
            (
                await conn.execute(
                    text("""
            SELECT id FROM assertions WHERE subject = :s AND object = :o
            AND (predicate = :p OR predicate = :opposite)
        """),
                    {
                        "s": target.subject,
                        "o": target.object,
                        "p": target.predicate,
                        "opposite": opposite,
                    },
                )
            )
            .scalars()
            .all()
        )
        affected.update(matching)

    sources: set[str] = set()
    frontier = list(affected)
    while frontier:
        aid = frontier.pop()
        evidence_ids = (
            (
                await conn.execute(
                    text("""
                SELECT evidence_id FROM assertion_sources WHERE assertion_id = :id
            """),
                    {"id": aid},
                )
            )
            .scalars()
            .all()
        )
        for eid in evidence_ids:
            if eid in sources:
                continue
            sources.add(eid)
            derived = (
                (
                    await conn.execute(
                        text("""
                    SELECT assertion_id FROM assertion_sources WHERE evidence_id = :id
                """),
                        {"id": eid},
                    )
                )
                .scalars()
                .all()
            )
            for derived_id in derived:
                if derived_id not in affected:
                    affected.add(derived_id)
                    frontier.append(derived_id)

    salience_table = (
        await conn.execute(
            text("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'assertion_salience'")
        )
    ).first()
    if salience_table and affected:
        await conn.execute(
            text("""
                UPDATE assertion_salience SET status = 'invalidated'
                WHERE assertion_id IN :ids AND status = 'active'
            """).bindparams(bindparam("ids", expanding=True)),
            {"ids": sorted(affected)},
        )

    # 加固计数是纯派生行：断言被遗忘即删除，重新学习从新的计数开始。
    stats_table = (
        await conn.execute(
            text(
                "SELECT 1 FROM sqlite_master WHERE type = 'table'"
                " AND name = 'assertion_retrieval_stats'"
            )
        )
    ).first()
    if stats_table and affected:
        await conn.execute(
            text("""
                DELETE FROM assertion_retrieval_stats
                WHERE assertion_id IN :ids
            """).bindparams(bindparam("ids", expanding=True)),
            {"ids": sorted(affected)},
        )

    for kind, ids in (("assertion", affected), ("evidence", sources)):
        for target_id in ids:
            await conn.execute(
                text("""
                    INSERT INTO memory_tombstones (target_type, target_id, reason, created_at)
                    VALUES (:kind, :id, :reason, :ts)
                    ON CONFLICT(target_id) DO NOTHING
                """),
                {"kind": kind, "id": target_id, "reason": reason, "ts": now},
            )
    for aid in affected:
        await conn.execute(
            text("""
                UPDATE assertions SET status = 'deleted', revision = revision + 1,
                    updated_at = :ts WHERE id = :id
            """),
            {"id": aid, "ts": now},
        )
        await conn.execute(
            text("DELETE FROM assertion_search WHERE assertion_id = :id"), {"id": aid}
        )
        await conn.execute(
            text("DELETE FROM assertion_fts WHERE assertion_id = :id"), {"id": aid}
        )
        await conn.execute(
            text("DELETE FROM embedding_cache WHERE target_id = :id"), {"id": aid}
        )
        await conn.execute(
            text("""
                UPDATE index_outbox SET state = 'dropped', payload = NULL, updated_at = :ts
                WHERE target_id = :id
            """),
            {"id": aid, "ts": now},
        )
    return affected | sources


async def _invalidate_trace_derived_rows(
    conn: AsyncConnection,
    forgotten_ids: set[str],
    reason: str,
    now: str,
) -> set[str]:
    """Close derived rows whose only lineage is the commit trace.

    Interests, culture memes and private thoughts are created inside the same
    ``commit_many`` transaction as their trigger evidence but carry no source
    column of their own; the trace's ``evidence_json`` / ``change_json`` pair
    is their lineage record. Rules come from the static registry in
    ``sources.py``. An owner with trace rows but no rule, stateless
    declaration, or uncovered entry raises instead of silently surviving the
    forget -- that is the fail-closed half of the registry contract, and the
    owner-inventory test makes it nigh-unreachable before merge anyway.
    """

    from sora.cognition.sources import (
        KNOWN_UNCOVERED_PROPAGATION,
        SOURCE_PROPAGATION_RULES,
        STATELESS_PROPAGATION_OWNERS,
    )

    refs = [f"evidence:{evidence_id}" for evidence_id in sorted(forgotten_ids) if evidence_id]
    if not refs:
        return set()
    rules = {rule.owner: rule for rule in SOURCE_PROPAGATION_RULES if rule.owner}
    matched = (
        await conn.execute(
            text(
                "SELECT ct.owner AS owner, ct.change_json AS change_json "
                "FROM commit_traces AS ct, json_each(ct.evidence_json) AS je "
                "WHERE je.value IN :refs"
            ).bindparams(bindparam("refs", expanding=True)),
            {"refs": refs},
        )
    ).all()
    ids_by_owner: dict[str, list[str]] = {}
    for owner, change_json in matched:
        owner = str(owner)
        if owner in STATELESS_PROPAGATION_OWNERS or owner in KNOWN_UNCOVERED_PROPAGATION:
            continue
        rule = rules.get(owner)
        if rule is None:
            raise ValueError(
                f"source propagation registry has no rule for commit owner {owner!r}; "
                "declare a rule (or a stateless/uncovered entry) in sources.py first"
            )
        if rule.action != "trace_change_ids":
            # The owner's rows close through their own declared path (source
            # column, reference scan, direct closure) -- not via change ids.
            continue
        try:
            change = json.loads(change_json)
        except (TypeError, ValueError):
            # 一条变化的载荷读不出来，它的目标 id 就不进传播闭包：派生行会留下。
            # 闭包本身继续算，但这处丢了一条必须能在日志里看到。
            logger.warning(
                "lifecycle: change payload unreadable; its target id is not propagated",
                exc_info=True,
            )
            continue
        target = change.get(rule.change_id_key) if isinstance(change, dict) else None
        if isinstance(target, str) and target:
            ids_by_owner.setdefault(owner, []).append(target)

    closed: set[str] = set()
    for owner, ids in ids_by_owner.items():
        rule = rules[owner]
        unique_ids = sorted(set(ids))
        await conn.execute(
            text(rule.close_sql).bindparams(bindparam("ids", expanding=True)),
            {"ids": unique_ids, "ts": now},
        )
        for target_id in unique_ids:
            await conn.execute(
                text(
                    """
                    INSERT OR IGNORE INTO memory_tombstones
                        (target_type, target_id, reason, created_at)
                    VALUES (:target_type, :target_id, :reason, :ts)
                    """
                ),
                {
                    "target_type": rule.target_type,
                    "target_id": target_id,
                    "reason": reason,
                    "ts": now,
                },
            )
        closed.update(unique_ids)
    return closed


async def forget_assertion(engine: AsyncEngine, assertion_id: str, reason: str) -> bool:
    """Invalidate old evidence and its projections in one SQLite transaction.

    Evidence currently has message granularity. All assertions sourced from a
    forgotten message are invalidated together; the raw ledger remains available
    for management, never for encoding again.
    """
    now = datetime.now(UTC).isoformat()
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE memory_context_state SET revision = revision WHERE id=1"))
        target = (
            await conn.execute(
                text("SELECT status FROM assertions WHERE id = :id"), {"id": assertion_id}
            )
        ).first()
        if target is None:
            return False
        if target.status == "deleted":
            return True
        forgotten = await invalidate_assertions(conn, {assertion_id}, reason, now)
        await invalidate_projections(conn, forgotten, reason, now)
        await _invalidate_trace_derived_rows(conn, forgotten, reason, now)
        evidence_ids = [item for item in forgotten if item]
        if evidence_ids:
            await conn.execute(
                text(
                    """
                    UPDATE prospective_intentions
                    SET status = 'forgotten', updated_at = :ts
                    WHERE status = 'open' AND source_evidence_id IN :ids
                    """
                ).bindparams(bindparam("ids", expanding=True)),
                {"ts": now, "ids": evidence_ids},
            )
            await _close_derived_entities(conn, evidence_ids, reason, now)
        await clear_forgotten_nickname(conn)

        # Until every prompt attachment has fine-grained provenance, a new context
        # boundary prevents indirect mentions in assistant/tool history being reused.
        await conn.execute(
            text("""
            UPDATE memory_context_state SET revision = revision + 1, reset_at = :ts WHERE id = 1
        """),
            {"ts": now},
        )
        await conn.execute(text("DELETE FROM working_memory"))
        await conn.execute(text("DELETE FROM attention_focus"))
        await conn.execute(text("DELETE FROM confidence_claims"))
        await conn.execute(text("DELETE FROM memory_retrieval_traces"))
    return True
