"""Regression tests for the 2026-09-22 hot-path polish pass.

These lock in the invariants the polish relies on, so a later refactor cannot
silently undo a measured win or reintroduce a duplicated query:

* the migration runner visits schema_migrations a bounded number of times and
  applies exactly MIGRATION_IDS in order;
* the hot-path indexes added by 0024_hotpath_indexes are actually chosen by the
  statements the runtime issues (checked with EXPLAIN QUERY PLAN, not timing);
* preprocess_chinese stays byte-identical to the per-character definition;
* an offline turn issues a bounded number of SQL statements.

Statement counts are asserted with headroom: they are a property of the code, so
a regression that adds a per-row query shows up as a jump, while a small change
in helper structure does not break the test.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.indexing import EmbeddingIndexStore
from sora.cognition.store import CognitionStore, preprocess_chinese
from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.db import MIGRATION_IDS

CJK_START = "\u4e00"
CJK_END = "\u9fff"


class _Counter:
    def __init__(self) -> None:
        self.count = 0

    def attach(self, engine: AsyncEngine) -> None:
        def _bump(*_args, **_kwargs) -> None:
            self.count += 1

        event.listen(engine.sync_engine, "before_cursor_execute", _bump)


@pytest_asyncio.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    eng = await create_engine(tmp_path / "perf.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def test_migration_runner_reads_schema_migrations_once_per_run(tmp_path: Path) -> None:
    """The runner must not re-read schema_migrations once per migration.

    The pre-polish control flow issued one SELECT per migration entry, so a warm
    re-run cost 25 statements for 23 migrations. The table-driven runner reads the
    applied set once and then walks the plan.
    """
    db = tmp_path / "warm.db"
    eng = await create_engine(db)
    try:
        await apply_migrations(eng)
        counter = _Counter()
        counter.attach(eng)
        applied = await apply_migrations(eng)
        assert applied == []
        # 1 BEGIN IMMEDIATE + 1 CREATE TABLE IF NOT EXISTS + 1 SELECT, then the
        # index reconcile (1 BEGIN + 1 sqlite_master SELECT). The reconcile is
        # what keeps a dropped or newly added index from staying missing.
        assert counter.count <= 8, f"warm re-run issued {counter.count} statements"
    finally:
        await dispose_engine(eng)


async def test_migration_plan_matches_recorded_order(tmp_path: Path) -> None:
    """Applied ids are exactly MIGRATION_IDS, in order, once each."""
    db = tmp_path / "order.db"
    eng = await create_engine(db)
    try:
        applied = await apply_migrations(eng)
        assert applied == list(MIGRATION_IDS)
        async with eng.connect() as conn:
            rows = (
                await conn.execute(
                    text("SELECT id FROM schema_migrations ORDER BY applied_at, rowid")
                )
            ).scalars().all()
        assert set(rows) == set(MIGRATION_IDS)
        assert len(rows) == len(MIGRATION_IDS)
    finally:
        await dispose_engine(eng)


async def test_lineage_digest_does_not_scan_all_messages(engine: AsyncEngine) -> None:
    """The lineage state digest must stay flat as messages accumulate.

    MAX(created_at) over messages is part of the digest returned by lineage.get.
    Without an index on created_at it reads every row (measured 3.6 ms at 20000
    messages, 0.9 ms with the index).
    """
    async with engine.connect() as conn:
        plan = (
            await conn.execute(text("EXPLAIN QUERY PLAN SELECT MAX(created_at) FROM messages"))
        ).all()
    # SQLite reports plans in upper case, so compare case-insensitively.
    rendered = " | ".join(str(row[-1]) for row in plan).upper()
    assert "IDX_MESSAGES_CREATED_AT" in rendered, rendered


async def test_hotpath_indexes_are_present(engine: AsyncEngine) -> None:
    """0024_hotpath_indexes created every index it declares."""
    from sora.store.db import _HOTPATH_INDEXES

    async with engine.connect() as conn:
        names = set(
            (
                await conn.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'index'")
                )
            ).scalars().all()
        )
    missing = [name for name, _statement in _HOTPATH_INDEXES if name not in names]
    assert missing == [], f"missing hot-path indexes: {missing}"


# Index identifiers cannot be bound parameters, so "simulate an older install"
# drops each hot-path index through its own full literal statement. A new entry
# in _HOTPATH_INDEXES must be added here too; the set assertion below makes a
# forgotten one fail loudly instead of silently never being dropped.
_DROP_HOTPATH_INDEX_SQL = (
    "DROP INDEX IF EXISTS idx_evidence_conversation",
    "DROP INDEX IF EXISTS idx_evidence_run",
    "DROP INDEX IF EXISTS idx_appraisals_episode",
    "DROP INDEX IF EXISTS idx_tool_ops_run",
    "DROP INDEX IF EXISTS idx_interaction_evidence_revision",
    "DROP INDEX IF EXISTS idx_relationship_agreements_prompt",
    "DROP INDEX IF EXISTS idx_messages_conversation",
    "DROP INDEX IF EXISTS idx_messages_run",
    "DROP INDEX IF EXISTS idx_runs_conversation",
    "DROP INDEX IF EXISTS idx_runs_status",
    "DROP INDEX IF EXISTS idx_outbox_pending",
    "DROP INDEX IF EXISTS idx_emb_cache_lookup",
    "DROP INDEX IF EXISTS idx_messages_created_at",
    "DROP INDEX IF EXISTS idx_assertions_lower_object",
    "DROP INDEX IF EXISTS idx_assertions_lower_subject",
    "DROP INDEX IF EXISTS idx_shared_projects_updated",
    "DROP INDEX IF EXISTS idx_project_artifacts_version",
    "DROP INDEX IF EXISTS idx_project_contributions_recent",
    "DROP INDEX IF EXISTS idx_project_questions_status",
    "DROP INDEX IF EXISTS idx_project_decisions_status",
    "DROP INDEX IF EXISTS idx_project_decisions_recent",
    "DROP INDEX IF EXISTS idx_project_next_steps_status",
    "DROP INDEX IF EXISTS idx_project_next_steps_recent",
    "DROP INDEX IF EXISTS idx_shared_projects_source_evidence",
    "DROP INDEX IF EXISTS idx_project_artifacts_source_evidence",
    "DROP INDEX IF EXISTS idx_project_contributions_source_evidence",
    "DROP INDEX IF EXISTS idx_project_questions_source_evidence",
    "DROP INDEX IF EXISTS idx_project_decisions_source_evidence",
    "DROP INDEX IF EXISTS idx_project_next_steps_source_evidence",
    "DROP INDEX IF EXISTS idx_relationship_agreements_source_evidence",
    "DROP INDEX IF EXISTS idx_initiative_candidates_source_evidence",
)


async def test_hotpath_indexes_are_reconciled_on_every_start(tmp_path: Path) -> None:
    """An index added to the list later must reach an already-migrated database.

    The migration id is recorded the first time 0024 runs, so on an existing
    installation the runner skips the migration entirely. Indexes are derived
    state, so they are reconciled every start; without that, a database that
    already recorded 0024 would never receive an index added afterwards, and a
    dropped index would stay missing forever.
    """
    from sora.store.db import _HOTPATH_INDEXES

    assert {
        statement.removeprefix("DROP INDEX IF EXISTS ")
        for statement in _DROP_HOTPATH_INDEX_SQL
    } == {name for name, _statement in _HOTPATH_INDEXES}

    db = tmp_path / "upgrade.db"
    eng = await create_engine(db)
    try:
        await apply_migrations(eng)
        # Simulate an older install whose indexes were lost.
        async with eng.begin() as conn:
            for statement in _DROP_HOTPATH_INDEX_SQL:
                await conn.execute(text(statement))
    finally:
        await dispose_engine(eng)

    eng = await create_engine(db)
    try:
        applied = await apply_migrations(eng)
        assert applied == [], "0024 is already recorded, so nothing is newly applied"
        async with eng.connect() as conn:
            names = set(
                (
                    await conn.execute(
                        text("SELECT name FROM sqlite_master WHERE type = 'index'")
                    )
                ).scalars().all()
            )
        missing = [name for name, _statement in _HOTPATH_INDEXES if name not in names]
        assert missing == [], f"indexes not restored on start: {missing}"
    finally:
        await dispose_engine(eng)


@pytest.mark.parametrize(
    "statement",
    [
        # Each entry is the EXPLAIN-wrapped literal of one runtime query shape:
        # EXPLAIN cannot take bound parameters, so the prefix is folded into the
        # statement text itself.
        "EXPLAIN QUERY PLAN SELECT id FROM messages WHERE conversation_id = 'x' "
        "ORDER BY rowid DESC LIMIT 40",
        "EXPLAIN QUERY PLAN SELECT id FROM runs WHERE status IN ('pending', 'streaming')",
        "EXPLAIN QUERY PLAN SELECT operation_id FROM tool_operations WHERE run_id = 'x' "
        "ORDER BY created_at",
        "EXPLAIN QUERY PLAN SELECT kind, content, created_at FROM interaction_evidence "
        "WHERE kind IN ('tool_proposal', 'tool_result') "
        "AND memory_revision = "
        "(SELECT revision FROM memory_context_state WHERE id = 1) "
        "ORDER BY rowid DESC LIMIT 4",
        "EXPLAIN QUERY PLAN SELECT agreement_id, text, source, created_at "
        "FROM relationship_agreements "
        "WHERE status = 'active' "
        "AND memory_revision = "
        "(SELECT revision FROM memory_context_state WHERE id = 1) "
        "ORDER BY created_at ASC",
        "EXPLAIN QUERY PLAN SELECT appraisal_id FROM appraisals "
        "WHERE episode_id = 'x' AND status = 'active'",
        "EXPLAIN QUERY PLAN SELECT outbox_id FROM index_outbox WHERE space_id = 'x' "
        "AND state = 'pending'",
        "EXPLAIN QUERY PLAN SELECT id FROM messages WHERE run_id = 'x'",
        # lineage.get digests MAX(created_at); the restore check scans
        # created_at > :t. Both must use the index, not read every message.
        "EXPLAIN QUERY PLAN SELECT MAX(created_at) FROM messages",
        "EXPLAIN QUERY PLAN SELECT COUNT(*) FROM messages "
        "WHERE created_at > '2026-01-01T00:00:00+00:00'",
        # The two reads merged on 2026-09-28 to collapse the assertion write path's
        # fan-out. They are now on every ordinary turn, so a plan regression here
        # costs the turn three queries, not one: each correlated subquery has to be
        # answered from an index, not by rescanning tombstones or assertion_sources.
        "EXPLAIN QUERY PLAN SELECT ev.occurred_at, ev.recorded_at, ev.rowid, "
        "COALESCE(julianday(ev.occurred_at), julianday(ev.recorded_at)) AS event_jd, "
        "(SELECT 1 FROM memory_tombstones mt WHERE "
        "(mt.target_type = 'evidence' AND mt.target_id = 'x') OR "
        "(mt.target_type = 'assertion_key' AND mt.target_id = 'user:likes' "
        "AND mt.created_at >= ev.recorded_at) LIMIT 1) AS blocked, "
        "(SELECT 1 FROM assertions a JOIN assertion_sources s "
        "ON s.assertion_id = a.id WHERE s.evidence_id = 'x' "
        "AND a.subject = 'user' AND a.predicate = 'likes' "
        "AND a.object = '茶' AND a.status != 'active' LIMIT 1) AS replayed "
        "FROM evidence_events ev WHERE ev.id = 'x'",
        "EXPLAIN QUERY PLAN SELECT a.id, a.status, "
        "(SELECT s.generation FROM embedding_spaces s "
        "WHERE s.space_id = 'assertions-v1') AS generation, "
        "(SELECT 1 FROM memory_tombstones mt WHERE mt.target_id = a.id "
        "AND mt.target_type IN ('assertion', 'assertion:assertions-v1') "
        "LIMIT 1) AS tombstoned FROM assertions a WHERE a.id = 'x'",
    ],
)
async def test_hotpath_statements_do_not_full_scan(engine: AsyncEngine, statement: str) -> None:
    """The runtime's query shapes must use an index, not a table scan.

    This is schema-level evidence: it holds regardless of machine speed or row
    counts, which is why the polish reports statement counts and plans rather
    than milliseconds.
    """
    async with engine.connect() as conn:
        plan = (await conn.execute(text(statement))).all()
    text_plan = " | ".join(str(row[-1]) for row in plan).upper()
    # "SEARCH ... USING INDEX" is the pass; a bare "SCAN <table>" is the failure.
    assert "SCAN " not in text_plan, text_plan


def test_preprocess_chinese_matches_per_character_definition() -> None:
    """str.translate must stay byte-identical to the original per-character loop."""
    import random

    def per_character(value: str) -> str:
        out: list[str] = []
        for ch in value:
            if CJK_START <= ch <= CJK_END:
                out.append(ch)
                out.append(" ")
            else:
                out.append(ch)
        return "".join(out)

    samples = [
        "",
        "我叫什么名字",
        "user:likes=红茶",
        "mixed 混合 123 !@#",
        CJK_START + CJK_END,
        "\u3400\u4dbf",
    ]
    rng = random.Random(20260922)
    samples += [
        "".join(chr(rng.randint(0x20, 0xA000)) for _ in range(40)) for _ in range(300)
    ]
    for sample in samples:
        assert preprocess_chinese(sample) == per_character(sample), repr(sample)


async def test_offline_turn_statement_budget(tmp_path: Path) -> None:
    """A full offline turn must stay within a bounded number of SQL statements.

    Before the polish pass a turn issued ~83 statements. The budget below leaves
    headroom for a few more owner writes while still failing loudly if a per-row
    query is introduced on this path.
    """
    from sora.application.conversation import ConversationStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.cognition.store import CognitionStore
    from sora.ports.model import OfflineModel
    from sora.runtime.runs import RunController

    eng = await create_engine(tmp_path / "turn.db")
    await apply_migrations(eng)
    try:
        store = ConversationStore(eng)
        cog = CognitionStore(eng)
        controller = RunController(
            store,
            OfflineModel(),
            emit=lambda *a, **k: asyncio.sleep(0),
            cognition=cog,
            emotion=AppraisalEmotionStore(eng),
            relationship=SelfRelationshipStore(eng),
            committer=CognitiveCommitter(eng),
        )
        cid = await store.create_conversation()

        counter = _Counter()
        counter.attach(eng)
        result = await controller.send(conversation_id=cid, text="我叫阿策，喜欢咖啡")
        run_id = result["run_id"]
        for _ in range(400):
            run = await store.get_run(run_id)
            if run is not None and run.status in {"complete", "cancelled", "error"}:
                break
            await asyncio.sleep(0.005)
        assert run is not None and run.status == "complete"
        # get_run polling is the test's own overhead, not the turn's.
        assert counter.count < 200, f"turn issued {counter.count} statements"
    finally:
        await dispose_engine(eng)


async def test_complete_run_uses_one_terminal_sql_batch(engine: AsyncEngine) -> None:
    """Successful terminal persistence keeps message/run/evidence together."""

    from sora.application.conversation import ConversationStore, MessageStatus

    store = ConversationStore(engine)
    conversation_id = await store.create_conversation()
    run_id = await store.create_run(
        conversation_id=conversation_id,
        provider_profile="offline-v1",
    )
    message_id = await store.insert_message(
        conversation_id=conversation_id,
        role="assistant",
        content="",
        status=MessageStatus.STREAMING.value,
        run_id=run_id,
    )

    counter = _Counter()
    counter.attach(engine)
    completed = await store.complete_run(
        run_id=run_id,
        message_id=message_id,
        conversation_id=conversation_id,
        content="完整回复",
        source="offline-v1",
    )

    # One UPDATE for the assistant message, one for the run, and one INSERT
    # for assistant evidence, all inside ConversationStore.complete_run's
    # single transaction.
    assert counter.count == 3
    assert completed.evidence_id
    # The row's own stamp comes back with the same statement (RETURNING), not
    # with an extra SELECT: the terminal write is on the hot path.
    assert completed.message_created_at


async def test_cancel_active_run_does_not_repeat_terminal_recovery(engine: AsyncEngine) -> None:
    """The active task owns cancellation persistence; the caller must not redo it."""

    from sora.application.conversation import ConversationStore
    from sora.ports.model import ModelChunk
    from sora.runtime.runs import RunController

    produced = asyncio.Event()
    events: list[tuple[str, dict]] = []

    class BlockingModel:
        profile_id = "offline-v1"
        supports_tools = False

        async def stream(self, **_kwargs):  # noqa: ANN003
            produced.set()
            yield ModelChunk(text="partial", done=False)
            await asyncio.sleep(3600)

    store = ConversationStore(engine)

    async def emit(kind: str, payload: dict) -> None:
        events.append((kind, payload))

    controller = RunController(store, BlockingModel(), emit=emit)
    conversation_id = await store.create_conversation()
    started = await controller.send(conversation_id=conversation_id, text="cancel me")
    await produced.wait()

    counter = _Counter()
    counter.attach(engine)
    await controller.cancel(started["run_id"])

    # Initial run read + partial flush + message update + task-owned run update,
    # task outcome read + caller refresh read. The old stale snapshot path added
    # a second run update and a full history scan.
    assert counter.count == 7
    cancelled_events = [
        payload
        for kind, payload in events
        if kind == "conversation.run_state"
        and payload.get("status") == "cancelled"
    ]
    assert len(cancelled_events) == 1


async def test_prompt_snapshot_reads_are_single_statement_each(engine: AsyncEngine) -> None:
    """Prompt reads consolidate stable state without losing boundary semantics."""

    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.relationship import SelfRelationshipStore

    relationship = SelfRelationshipStore(engine)
    await relationship.ensure_row()
    await relationship.ingest_user_signal("别叫我小策")
    counter = _Counter()
    counter.attach(engine)

    # Previous prompt path: relationship() reads state + 10 events, identity()
    # reads stance, then the prompt reads memory revision separately.
    old_relationship_path_start = counter.count
    rel = await relationship.relationship()
    ident = await relationship.identity()
    async with engine.connect() as conn:
        revision = (
            await conn.execute(text("SELECT revision FROM memory_context_state WHERE id=1"))
        ).scalar_one()
    old_relationship_path_count = counter.count - old_relationship_path_start
    visible_boundaries = [
        boundary
        for boundary, boundary_revision in zip(
            rel["boundaries"]["items"],
            rel["boundaries"]["item_revisions"],
            strict=True,
        )
        if boundary_revision == revision
    ]
    # companion-life-slice §2: the snippet names the derived stage instead
    # of the raw trust band; same inputs, one line, same statement count.
    from sora.cognition.relationship import relationship_stage

    expected_snippet = (
        f"{ident['core_stance']}\n"
        f"关系阶段：{relationship_stage(rel['trust'], rel['familiarity'])}"
        "——自然相处，聊项目和日常都可以。"
    )
    if visible_boundaries:
        expected_snippet += "\n用户边界：" + "；".join(visible_boundaries[-5:])

    relationship_path_start = counter.count
    new_snippet = await relationship.prompt_snippet()
    relationship_path_count = counter.count - relationship_path_start

    assert old_relationship_path_count == 4
    assert relationship_path_count == 1
    assert new_snippet == expected_snippet
    assert "别叫我小策" in new_snippet

    # A memory reset advances revision. The boundary stays stored but is no
    # longer eligible for the prompt, exactly as before the query consolidation.
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE memory_context_state SET revision = revision + 1 WHERE id = 1")
        )
    assert "别叫我小策" not in await relationship.prompt_snippet()

    # Previous CognitiveCommitter.snapshot used two independent SELECTs.
    old_snapshot_start = counter.count
    async with engine.connect() as conn:
        await conn.execute(text("SELECT revision FROM cognitive_state WHERE id=1"))
        await conn.execute(
            text("SELECT revision, reset_at FROM memory_context_state WHERE id=1")
        )
    old_snapshot_count = counter.count - old_snapshot_start

    snapshot_start = counter.count
    await CognitiveCommitter(engine).snapshot()
    snapshot_count = counter.count - snapshot_start

    assert old_snapshot_count == 2
    assert snapshot_count == 1


async def _budget_setup(tmp_path: Path, name: str) -> tuple[AsyncEngine, _Counter]:
    eng = await create_engine(tmp_path / name)
    await apply_migrations(eng)
    counter = _Counter()
    counter.attach(eng)
    return eng, counter


async def test_upsert_assertion_repeat_path_stops_at_four_statements(
    tmp_path: Path,
) -> None:
    """Re-asserting a known fact must not read the evidence neighbourhood thrice.

    ``stmt_attribution.py`` measured ``sora.cognition.store:upsert_assertion`` at
    6.0 statements per ordinary turn — the largest single caller on a 55-statement
    turn, and it was 6 even when the turn wrote nothing new: writer fence, then
    three separate reads of the same evidence row's neighbourhood (the evidence
    itself, the tombstone check, the non-active replay check), then the
    prior-assertion read, then an early return.

    The three neighbourhood reads become one statement, leaving the fence, the
    merged read, the prior-assertion read and the new source link: 4. The
    assertion-revision contract adds one more statement on the restated-fact
    path — the revision bump UPDATE that marks the fact's support as changed —
    so the repeat path carries the fence, the merged read, the prior read, the
    source link and the bump: bounded at 5. Asserted on the *repeat* call
    specifically so the win is on the path an ordinary conversation actually
    takes; the first-insert path still stops at its own budget.
    """
    eng, counter = await _budget_setup(tmp_path, "assertion-budget.db")
    try:
        cog = CognitionStore(eng)
        first_evidence = await cog.append_evidence(content="我喜欢咖啡", source="test")
        first = await cog.upsert_assertion(
            subject="user",
            predicate="likes",
            object="咖啡",
            source_evidence_id=first_evidence,
        )
        assert first is not None

        # A new evidence id, not the original one. Every conversation turn appends
        # its own evidence row, so re-stating a known fact arrives as
        # (same subject/predicate/object, fresh evidence) and takes the branch that
        # links the new source and may backfill source_evidence_id. Measuring the
        # same-evidence repeat would report a path the runtime never executes.
        second_evidence = await cog.append_evidence(content="我还是喜欢咖啡", source="test")
        counter.count = 0
        again = await cog.upsert_assertion(
            subject="user",
            predicate="likes",
            object="咖啡",
            source_evidence_id=second_evidence,
        )
        repeat_count = counter.count
        assert again is not None and again.id == first.id
        assert repeat_count <= 5, f"repeat upsert issued {repeat_count} statements"
    finally:
        await dispose_engine(eng)


async def test_merged_evidence_read_keeps_the_three_fail_closed_outcomes(
    tmp_path: Path,
) -> None:
    """Merging reads must not collapse three different outcomes into one.

    Unknown evidence raises, tombstoned evidence returns None, and a non-active
    replay for the same (evidence, subject, predicate, object) returns None — three
    callers, three different contracts. They are now decided from one row, so this
    pins both that the distinctions survive and that none of them needs a second
    round trip to be recognised. Without the second clause a merge that quietly
    dropped a check would look like a pure win here.
    """
    eng, counter = await _budget_setup(tmp_path, "assertion-failclosed.db")
    try:
        cog = CognitionStore(eng)
        evidence = await cog.append_evidence(content="我喜欢咖啡", source="test")
        assertion = await cog.upsert_assertion(
            subject="user", predicate="likes", object="咖啡", source_evidence_id=evidence
        )
        assert assertion is not None

        counter.count = 0
        with pytest.raises(ValueError, match="unknown source evidence"):
            await cog.upsert_assertion(
                subject="user", predicate="likes", object="茶", source_evidence_id="absent"
            )
        unknown_count = counter.count

        assert await cog.forget_assertion(assertion.id) is True
        counter.count = 0
        blocked = await cog.upsert_assertion(
            subject="user", predicate="likes", object="咖啡", source_evidence_id=evidence
        )
        blocked_count = counter.count

        assert blocked is None
        # Both rejections are decided inside the merged read, so each costs the
        # writer fence plus that one read. A merge that recognised a rejection only
        # after a second query would show up here as 3.
        assert unknown_count <= 2, f"unknown evidence cost {unknown_count} statements"
        assert blocked_count <= 2, f"tombstone rejection cost {blocked_count} statements"
    finally:
        await dispose_engine(eng)


async def test_enqueue_from_assertions_stops_at_three_statements(
    tmp_path: Path,
) -> None:
    """One batched enqueue must not read space, status and tombstone separately.

    Measured at 5.0 statements per ordinary turn: writer fence, the
    ``embedding_spaces`` generation read, the assertion status read, the tombstone
    read, then the outbox insert. Three of those are reads whose rows all describe
    the same assertion and can come back together.
    """
    eng, counter = await _budget_setup(tmp_path, "enqueue-budget.db")
    try:
        cog = CognitionStore(eng)
        index = EmbeddingIndexStore(eng, cog)
        evidence = await cog.append_evidence(content="我喜欢咖啡", source="test")
        assertion = await cog.upsert_assertion(
            subject="user", predicate="likes", object="咖啡", source_evidence_id=evidence
        )
        assert assertion is not None

        counter.count = 0
        results = await index.enqueue_from_assertions([assertion.id])
        enqueue_count = counter.count

        assert results == [results[0]] and results[0] is not None
        assert enqueue_count <= 3, f"enqueue issued {enqueue_count} statements"
    finally:
        await dispose_engine(eng)


async def test_capacity_archival_costs_statements_per_chunk_not_per_row(tmp_path: Path) -> None:
    """保留策略在真实积压规模下的语句条数与落点（11.9）。

    50k 行、其中 33,333 行活、上限 100：旧实现逐行 UPDATE，语句条数随溢出线性增长
    （同形状实测三万多条）。分块写必须停在几十条内，并且：活行正好停在上限、
    被遗忘的行一条都不许被改状态。

    仓规要求这类改动开到真实规模以上——小数据量掩盖过会在积压时出错的实现。
    这里引用语句条数与落点，不引用毫秒。
    """
    from sora.cognition.reflection import RetentionStore

    db = tmp_path / "retention-scale.db"
    eng = await create_engine(db)
    live, dead, ceiling = 33_333, 16_667, 100
    try:
        applied = await apply_migrations(eng)
        assert "0036_reflection_archive_index" in applied
        store = RetentionStore(eng)
        await store.ensure_defaults()
        async with eng.begin() as conn:
            await conn.execute(
                text("UPDATE retention_policies SET max_rows = :n WHERE name = 'reflections'"),
                {"n": ceiling},
            )
            # 门必须真的生效：策略行不存在时这句 UPDATE 匹配 0 行，读到的会是默认 200，
            # 那会让下面所有断言变成假的（本轮探针里就踩过一次）。
            row = (
                await conn.execute(
                    text("SELECT max_rows FROM retention_policies WHERE name = 'reflections'")
                )
            ).one()
            assert int(row[0]) == ceiling
            rows = [
                {"id": f"r{i:06d}", "ca": f"2026-01-{(i % 28) + 1:02d}T00:00:01+00:00"}
                for i in range(live + dead)
            ]
            await conn.execute(
                text(
                    "INSERT INTO reflections (reflection_id, kind, text, evidence_json, "
                    "confidence, status, provisional, created_at) "
                    "VALUES (:id, 'insight', 't', '[]', 0.5, 'active', 0, :ca)"
                ),
                rows,
            )
            await conn.execute(
                text("UPDATE reflections SET status = 'invalidated' WHERE rowid > :first"),
                {"first": live},
            )

        counter = _Counter()
        counter.attach(eng)
        actions = await store.apply_retention()

        archived = next(a for a in actions if a["policy"] == "reflections")
        assert archived["count"] == live - ceiling, archived
        async with eng.connect() as conn:
            remaining = (
                await conn.execute(
                    text("SELECT COUNT(*) FROM reflections WHERE status = 'active'")
                )
            ).scalar_one()
            untouched = (
                await conn.execute(
                    text("SELECT COUNT(*) FROM reflections WHERE status = 'invalidated'")
                )
            ).scalar_one()
            # 计划而不是毫秒：真实积压下这条 COUNT 必须走部分索引，
            # 否则它是整表扫描（空库上拿不到的证据，所以在这里而不是热路径脚本里断言）。
            count_plan = " ".join(
                str(row[3])
                for row in (
                    await conn.execute(
                        text(
                            "EXPLAIN QUERY PLAN "
                            "SELECT COUNT(*) FROM reflections WHERE status = 'active'"
                        )
                    )
                ).all()
            )
        # 活行正好停在上限；被遗忘的行状态没被挪动（归档只碰活行）。
        assert remaining == ceiling
        assert untouched == dead
        assert "IDX_REFLECTIONS_ACTIVE_CREATED" in count_plan.upper(), count_plan
        # 三万多行的溢出：逐行实现要三万多条语句；分块 + 一次候选读要停在几十条。
        assert counter.count <= 200, f"archival issued {counter.count} statements"
    finally:
        await dispose_engine(eng)
