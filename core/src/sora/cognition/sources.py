"""Typed source references and existence validation (C1 11.2).

A source reference is ``<kind>:<target-id>``. Kinds map to owner tables whose
primary key is either ``id`` or a named key column. Validation is fail-closed:
an unknown kind, a missing row or a tombstoned target rejects the whole batch,
so proposals can never build on evidence that has been forgotten or never
existed.

The module also carries the static source-propagation registry (11.1): one
declarative row per closure path that turns a forgotten source into closed
derived rows. ``cognition/lifecycle.py`` implements the actions; this map is
what makes "every derived table is explicit" checkable instead of tribal.
"""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator, Iterable
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

# kind -> (table, primary-key column)
_KIND_TABLES: dict[str, tuple[str, str]] = {
    "evidence": ("evidence_events", "id"),
    "assertion": ("assertions", "id"),
    "episode": ("episodes", "id"),
    "reflection": ("reflections", "reflection_id"),
    "shared_project": ("shared_projects", "project_id"),
    "project_artifact": ("project_artifacts", "artifact_id"),
    "project_contribution": ("project_contributions", "id"),
    "project_question": ("project_questions", "id"),
    "project_decision": ("project_decisions", "decision_id"),
    "project_next_step": ("project_next_steps", "next_step_id"),
    "initiative": ("initiative_candidates", "candidate_id"),
}

# Owners that write through CognitiveCommitter.commit_many. This is the closed
# set the propagation registry must account for: a new owner here without a
# rule, a stateless declaration, or an uncovered entry means the completeness
# check fails instead of the owner silently surviving a forget.
COMMIT_OWNER_INVENTORY: frozenset[str] = frozenset(
    {
        "memory",
        "emotion",
        "relationship",
        "episode",
        "culture",
        "world",
        "inner",
        "care",
        "intention",
    }
)


@dataclass(frozen=True, slots=True)
class SourcePropagationRule:
    """One declared closure path from a forgotten source to derived rows.

    ``action`` selects the executor in ``cognition/lifecycle.py``:

    - ``trace_change_ids``: rows are found through ``commit_traces`` -- the
      owner's change cited the forgotten evidence and its ``change_json``
      carries the created row id under ``change_id_key``. Interests, culture
      memes and private thoughts have no source column; the trace IS their
      lineage record. ``close_sql`` is the literal closure statement (bound
      ``:ids`` / ``:ts``), kept per-rule so no identifier is ever formatted
      into SQL at runtime.
    - ``source_column``: the table carries ``source_evidence_id`` and its
      closure is implemented in ``lifecycle.py``. These rows exist so the map
      answers "what happens to this table on forget" without reading SQL.
    - ``reference_scan``: rows reference sources through a json column or a
      parent row; closure walks references (episodes/reflections/project
      children). Declarations only.

    ``content_column`` names the readable column blanked on close -- the raw
    evidence ledger stays for management, derived rows keep nothing readable,
    matching how episode summaries and project rows already close.
    """

    source_kind: str
    action: str
    owner: str = ""
    target_table: str = ""
    change_id_key: str = ""
    target_type: str = ""
    close_sql: str = ""
    content_column: str = ""
    note: str = ""


SOURCE_PROPAGATION_RULES: tuple[SourcePropagationRule, ...] = (
    # --- evidence closures driven through commit_traces (the new coverage) ---
    SourcePropagationRule(
        source_kind="evidence",
        action="trace_change_ids",
        owner="world",
        target_table="interests",
        change_id_key="interest_id",
        target_type="world_interest",
        close_sql="UPDATE interests SET status = 'forgotten', topic = '' "
        "WHERE interest_id IN :ids",
        content_column="topic",
        note="兴趣投影经同一事实判定产生，但行上没有来源列；关闭走 commit_traces 的变更记录。",
    ),
    SourcePropagationRule(
        source_kind="evidence",
        action="trace_change_ids",
        owner="culture",
        target_table="culture_items",
        change_id_key="item_id",
        target_type="culture_item",
        close_sql="UPDATE culture_items SET status = 'forgotten', text = '' "
        "WHERE item_id IN :ids",
        content_column="text",
        note="共同文化条目同上。",
    ),
    SourcePropagationRule(
        source_kind="evidence",
        action="trace_change_ids",
        owner="inner",
        target_table="inner_thoughts",
        change_id_key="thought_id",
        target_type="inner_thought",
        close_sql="UPDATE inner_thoughts SET status = 'forgotten', content = '' "
        "WHERE thought_id IN :ids",
        content_column="content",
        note="私密思绪的来源被遗忘后内容一并清空；export 路径同时按 status 拒绝。",
    ),
    SourcePropagationRule(
        source_kind="evidence",
        action="trace_change_ids",
        owner="care",
        target_table="care_preferences",
        change_id_key="pref_id",
        target_type="care_preference",
        close_sql="UPDATE care_preferences SET status = 'forgotten', preference = '', "
        "topic = '' WHERE pref_id IN :ids",
        content_column="preference",
        note="「我对 X 敏感」这类偏好的来源被遗忘后状态关闭、文本与敏感词一并清空；"
        "读面按 status 过滤。提交器未接线的回退写入与迁移前存量行无 trace 账，"
        "关不掉（切片文档 S4 记账）。",
    ),
    # --- evidence closures already implemented via source_evidence_id ---
    SourcePropagationRule(
        source_kind="evidence",
        action="source_column",
        target_table="shared_projects",
        note="项目族关闭（含五张子表经 parent 级联）在 lifecycle 的"
        "_invalidate_shared_project_projections。",
    ),
    SourcePropagationRule(
        source_kind="evidence",
        action="source_column",
        target_table="relationship_agreements",
        note="约定关闭在同一函数。",
    ),
    SourcePropagationRule(
        source_kind="evidence",
        action="source_column",
        owner="intention",
        target_table="prospective_intentions",
        note="承诺在 forget_assertion 内按 source_evidence_id 置 forgotten。",
    ),
    SourcePropagationRule(
        source_kind="evidence",
        action="source_column",
        target_table="initiative_candidates",
        note="proposed 候选按来源取消（0027）。",
    ),
    # --- other kinds: closure paths already implemented in lifecycle ---
    SourcePropagationRule(
        source_kind="assertion",
        action="direct",
        target_table="assertions",
        note="invalidate_assertions 关闭断言本体、FTS、embedding_cache、index_outbox、"
        "salience 与 retrieval_stats。",
    ),
    SourcePropagationRule(
        source_kind="episode",
        action="reference_scan",
        target_table="appraisals",
        note="episode 关闭时按 episode_id 失效其全部 active appraisal（11.3）。",
    ),
    SourcePropagationRule(
        source_kind="reflection",
        action="reference_scan",
        target_table="reflections",
        note="evidence_json 引用图多跳扫描，关闭时置 invalidated 并打墓碑。",
    ),
    SourcePropagationRule(
        source_kind="shared_project",
        action="reference_scan",
        target_table="project_artifacts",
        note="项目关闭时五张子表经 project_id 级联置 invalidated 并打墓碑。",
    ),
    SourcePropagationRule(
        source_kind="project_artifact",
        action="reference_scan",
        target_table="project_artifacts",
        note="随父项目关闭（墓碑 target_type 同名）。",
    ),
    SourcePropagationRule(
        source_kind="project_contribution",
        action="reference_scan",
        target_table="project_contributions",
        note="随父项目关闭。",
    ),
    SourcePropagationRule(
        source_kind="project_question",
        action="reference_scan",
        target_table="project_questions",
        note="随父项目关闭。",
    ),
    SourcePropagationRule(
        source_kind="project_decision",
        action="reference_scan",
        target_table="project_decisions",
        note="随父项目关闭。",
    ),
    SourcePropagationRule(
        source_kind="project_next_step",
        action="reference_scan",
        target_table="project_next_steps",
        note="随父项目关闭。",
    ),
    SourcePropagationRule(
        source_kind="initiative",
        action="source_column",
        target_table="initiative_candidates",
        note="proposed 候选按来源取消；已关闭（cancelled）的历史行保留审计。",
    ),
    SourcePropagationRule(
        source_kind="evidence",
        action="source_column",
        target_table="entity_aliases",
        note="回合后派生的名字实体走 alias 行的 source_evidence_id（0038）关闭："
        "遗忘证据删掉它派生的别名，孤儿实体置 forgotten 并清空 label；"
        "无账别名（存量行、IPC ENTITY_RESOLVE）不闭（切片文档 S4 记账）。",
    ),
)

# Owners whose commit-trace rows are deliberately skipped by the trace-driven
# closure: their rows either close through another declared path (reference
# scan, source column, direct assertion closure) or are the companion's own
# rolling state that a forgotten user fact must not gaslight. Every entry
# carries the reason so the skip is an auditable declaration, not a gap.
STATELESS_PROPAGATION_OWNERS: dict[str, str] = {
    "memory": "由 invalidate_assertions 直接关闭（断言/FTS/缓存/outbox/salience），"
    "不经 commit_traces。",
    "emotion": "情绪是她自己的滚动状态（mood/appraisal 按各自生命周期修订），不按证据派生行关闭。",
    "relationship": "关系同样是她自己的状态，来源遗忘不回滚既有信任变化。",
    "episode": "episode 与项目族行由 invalidate_projections 的 episode_evidence/来源列扫描关闭，"
    "不经 change ids。",
}

# Owners known NOT to propagate today. Entries here are the auditable
# "未接入" list the roadmap requires before anyone may claim 全域删除完成.
# Empty since entity closed (2026-10-09): every commit owner now has a rule,
# a stateless declaration, or a source-column closure path.
KNOWN_UNCOVERED_PROPAGATION: dict[str, str] = {}

_TRACE_RULES: tuple[SourcePropagationRule, ...] = tuple(
    rule for rule in SOURCE_PROPAGATION_RULES if rule.action == "trace_change_ids"
)


def trace_propagation_rules() -> tuple[SourcePropagationRule, ...]:
    """Rules executed against ``commit_traces`` during a forget."""
    return _TRACE_RULES


def covered_propagation_owners() -> set[str]:
    """Owners with either a closure rule or an explicit stateless declaration."""
    owned = {rule.owner for rule in SOURCE_PROPAGATION_RULES if rule.owner}
    return owned | set(STATELESS_PROPAGATION_OWNERS)


def uncovered_propagation_owners(observed: Iterable[str]) -> list[str]:
    """Owners that would silently survive a forget (fail-closed completeness).

    An owner counts as uncovered when it is neither a closure rule's owner,
    nor declared stateless, nor on the auditable known-uncovered list.
    """
    covered = covered_propagation_owners() | set(KNOWN_UNCOVERED_PROPAGATION)
    return sorted({owner for owner in observed if owner and owner not in covered})


def missing_propagation_kinds(registry: tuple[SourcePropagationRule, ...]) -> set[str]:
    """Source kinds with no closure row at all.

    The counter-probe feeds a mutated registry here: deleting any row must
    surface its kind, so the map cannot drift from ``_KIND_TABLES``.
    """
    return set(_KIND_TABLES) - {rule.source_kind for rule in registry}


class SourceValidationError(ValueError):
    """One or more source references failed existence/type/tombstone checks."""


@dataclass(frozen=True, slots=True)
class SourceRef:
    kind: str
    target_id: str

    @classmethod
    def parse(cls, ref: str) -> SourceRef:
        kind, sep, target = ref.partition(":")
        if not sep or not kind or not target or kind not in _KIND_TABLES:
            raise SourceValidationError(f"invalid source reference: {ref!r}")
        return cls(kind=kind, target_id=target)

    def __str__(self) -> str:
        return f"{self.kind}:{self.target_id}"


def parse_refs(refs: list[str]) -> list[SourceRef]:
    return [SourceRef.parse(ref) for ref in refs]


# Transaction-scoped member cache (E2, design: validate-refs-merge-design-20261009).
# One cognitive commit validates the same cycle evidence more than once: the
# batch validates each owner's refs, and ``apply`` callbacks (episode
# create/continue) re-validate the very refs the enclosing batch just proved
# live, inside the same write transaction. Under SQLite's single-writer lock a
# tombstone cannot appear mid-transaction, so a member (kind, target_id) proven
# live once inside the transaction cannot become invalid before it ends. The
# cache is member-level, so partial overlaps dedupe too, and it is
# per-transaction by construction: the scope never outlives the ``engine.begin()``
# block that opened it, so a forget interleaving *between* transactions is
# always re-checked by the next one. Failed validations add no members.
_VALIDATED_REF_MEMBERS: ContextVar[set[tuple[str, str]] | None] = ContextVar(
    "sora_validated_ref_members", default=None
)


@contextlib.asynccontextmanager
async def validation_scope() -> AsyncIterator[None]:
    """Open a member cache valid for exactly one write transaction.

    Enter together with ``engine.begin()`` (async, so the two combine in one
    ``async with``). Exiting always drops the cache -- there is no
    cross-transaction staleness by construction. Using this around read-only
    work or across several transactions is a bug by contract: the safety
    argument is the writer lock held for the scope's whole lifetime.
    """

    token = _VALIDATED_REF_MEMBERS.set(set())
    try:
        yield
    finally:
        _VALIDATED_REF_MEMBERS.reset(token)


async def validate_refs(conn: AsyncConnection, refs: list[str]) -> list[SourceRef]:
    """Fail-closed existence + tombstone validation for a batch of references.

    Returns the parsed refs when every one exists and is not tombstoned;
    raises :class:`SourceValidationError` otherwise. The batch is atomic from
    the caller's perspective: either every reference is usable or none are.
    Existence and tombstone checks share one SQL statement for the full batch.

    Inside a :func:`validation_scope`, members already proven live in this
    transaction are filtered out first and an all-known batch costs zero SQL;
    only successes extend the cache. Outside a scope the behaviour is
    byte-identical to before the cache existed.
    """
    parsed = parse_refs(refs)
    if not parsed:
        return parsed
    members = _VALIDATED_REF_MEMBERS.get()
    if members is None:
        unknown = parsed
    else:
        unknown = [p for p in parsed if (p.kind, p.target_id) not in members]
        if not unknown:
            return parsed
    table_expr = " UNION ALL ".join(
        f"SELECT :k{i} AS kind, :id{i} AS target, "
        f"EXISTS(SELECT 1 FROM {table} WHERE {pk} = :id{i}) AS found, "
        f"EXISTS(SELECT 1 FROM memory_tombstones WHERE target_id = :id{i}) "
        "AS tombstoned"
        for i, p in enumerate(unknown)
        for table, pk in (_KIND_TABLES[p.kind],)
    )
    params: dict[str, Any] = {}
    for i, p in enumerate(unknown):
        params[f"k{i}"] = p.kind
        params[f"id{i}"] = p.target_id
    rows = (
        await conn.execute(text(table_expr), params)
    ).mappings().all()
    missing = [
        (row["kind"], row["target"])
        for row in rows
        if not row["found"]
    ]
    if missing:
        raise SourceValidationError(
            "missing source refs: " + ", ".join(f"{k}:{t}" for k, t in missing)
        )
    blocked = {str(row["target"]) for row in rows if row["tombstoned"]}
    if blocked:
        raise SourceValidationError(
            "tombstoned source refs: " + ", ".join(sorted(blocked))
        )
    if members is not None:
        members.update((p.kind, p.target_id) for p in unknown)
    return parsed
