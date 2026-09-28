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

from sora.cognition.store import preprocess_chinese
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


async def test_hotpath_indexes_are_reconciled_on_every_start(tmp_path: Path) -> None:
    """An index added to the list later must reach an already-migrated database.

    The migration id is recorded the first time 0024 runs, so on an existing
    installation the runner skips the migration entirely. Indexes are derived
    state, so they are reconciled every start; without that, a database that
    already recorded 0024 would never receive an index added afterwards, and a
    dropped index would stay missing forever.
    """
    from sora.store.db import _HOTPATH_INDEXES

    db = tmp_path / "upgrade.db"
    eng = await create_engine(db)
    try:
        await apply_migrations(eng)
        # Simulate an older install whose indexes were lost.
        async with eng.begin() as conn:
            for name, _statement in _HOTPATH_INDEXES:
                await conn.execute(text(f"DROP INDEX IF EXISTS {name}"))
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
        "SELECT id FROM messages WHERE conversation_id = 'x' ORDER BY rowid DESC LIMIT 40",
        "SELECT id FROM runs WHERE status IN ('pending', 'streaming')",
        "SELECT operation_id FROM tool_operations WHERE run_id = 'x' ORDER BY created_at",
        "SELECT kind, content, created_at FROM interaction_evidence "
        "WHERE kind IN ('tool_proposal', 'tool_result') "
        "AND memory_revision = "
        "(SELECT revision FROM memory_context_state WHERE id = 1) "
        "ORDER BY rowid DESC LIMIT 4",
        "SELECT agreement_id, text, source, created_at "
        "FROM relationship_agreements "
        "WHERE status = 'active' "
        "AND memory_revision = "
        "(SELECT revision FROM memory_context_state WHERE id = 1) "
        "ORDER BY created_at ASC",
        "SELECT appraisal_id FROM appraisals WHERE episode_id = 'x' AND status = 'active'",
        "SELECT outbox_id FROM index_outbox WHERE space_id = 'x' AND state = 'pending'",
        "SELECT id FROM messages WHERE run_id = 'x'",
        # lineage.get digests MAX(created_at); the restore check scans
        # created_at > :t. Both must use the index, not read every message.
        "SELECT MAX(created_at) FROM messages",
        "SELECT COUNT(*) FROM messages WHERE created_at > '2026-01-01T00:00:00+00:00'",
    ],
)
async def test_hotpath_statements_do_not_full_scan(engine: AsyncEngine, statement: str) -> None:
    """The runtime's query shapes must use an index, not a table scan.

    This is schema-level evidence: it holds regardless of machine speed or row
    counts, which is why the polish reports statement counts and plans rather
    than milliseconds.
    """
    async with engine.connect() as conn:
        plan = (
            await conn.execute(text("EXPLAIN QUERY PLAN " + statement))
        ).all()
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
    evidence_id = await store.complete_run(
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
    assert evidence_id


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
    expected_snippet = (
        f"{ident['core_stance']}\n"
        f"关系信任带：{relationship.trust_band(rel['trust'])}（非商品分数）"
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
