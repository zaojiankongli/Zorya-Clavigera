"""E2: validate_refs dedupes at member level inside one write transaction.

Design: docs/compose/spec/validate-refs-merge-design-20261009.md. A maximal
co-writing turn used to pay three existence/tombstone statements for what is
really one fact: the story commit validated the cycle evidence, the episode
create/continue callback re-validated the *same* refs inside the same
transaction across a call boundary, and the main owner batch validated it
again. The old set-level skip inside commit_many could not see any of that:
it only compared identical ref *lists* inside one batch.

These tests pin the replacement contract:

- VR-01 a repeat validation of known members costs zero SQL;
- VR-02 dedupe is member-level, so partial overlaps stop re-querying too;
- VR-03 a failed batch caches nothing -- fail-closed stays fail-closed;
- VR-04 without a scope the behaviour is exactly the old one (every call
  queries), so no read path or cross-transaction caller can inherit staleness;
- VR-05 the cache dies with the scope; a new transaction re-checks everything;
- VR-06 commit_many + apply-callback re-validation costs ONE statement for
  one shared evidence across owners (the grounded turn shape);
- VR-07 the safety argument itself is fenced: the commit machinery must never
  write memory_tombstones inside the transaction that trusts the writer lock.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import event

import sora.cognition.commit as commit_module
import sora.cognition.episode as episode_module
import sora.cognition.sources as sources_module
from sora.cognition.commit import CognitiveCommitter, OwnerChange
from sora.cognition.sources import (
    SourceValidationError,
    parse_refs,
    validate_refs,
    validation_scope,
)
from sora.cognition.store import CognitionStore
from sora.store import apply_migrations, create_engine, dispose_engine

# No module-level asyncio mark: VR-07 is a sync source-scanner test, and a
# global pytestmark would flag it "marked but not async" every run. Each
# async test below carries its own @pytest.mark.asyncio instead.


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "refs-scope.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


def _count_validation_sql(engine) -> list[str]:  # type: ignore[no-untyped-def]
    """Record every existence/tombstone statement the engine executes.

    The validation statement is the only SELECT that mentions the tombstone
    table, so matching on both keeps the count about validate_refs alone.
    """

    seen: list[str] = []

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def _count(conn, cursor, statement, parameters, context, executemany):  # type: ignore[no-untyped-def]
        if "memory_tombstones" in statement and statement.lstrip().upper().startswith("SELECT"):
            seen.append(statement)

    return seen


async def _evidence(engine, content: str = "她说过的一句话") -> str:  # type: ignore[no-untyped-def]
    return await CognitionStore(engine).append_evidence(content=content, source="test")


# --- VR-01 known members cost zero SQL ----------------------------------------


@pytest.mark.asyncio
async def test_repeat_validation_in_one_scope_costs_no_sql(engine) -> None:  # type: ignore[no-untyped-def]
    evidence = await _evidence(engine)
    refs = [f"evidence:{evidence}"]
    counts = _count_validation_sql(engine)

    async with engine.begin() as conn, validation_scope():
        first = await validate_refs(conn, refs)
        assert len(counts) == 1
        second = await validate_refs(conn, refs)
        third = await validate_refs(conn, refs)

    assert len(counts) == 1, "已知成员：0 SQL"
    assert first == second == third == parse_refs(refs)


# --- VR-02 member-level, not set-level -----------------------------------------


@pytest.mark.asyncio
async def test_dedupe_is_member_level_not_set_level(engine) -> None:  # type: ignore[no-untyped-def]
    e1 = await _evidence(engine, "第一句")
    e2 = await _evidence(engine, "第二句")
    counts = _count_validation_sql(engine)

    async with engine.begin() as conn, validation_scope():
        await validate_refs(conn, [f"evidence:{e1}", f"evidence:{e2}"])
        assert len(counts) == 1
        # The old set-level skip would re-query both of these: neither list is
        # identical to the first, but every member is already proven.
        await validate_refs(conn, [f"evidence:{e1}"])
        await validate_refs(conn, [f"evidence:{e2}"])
        await validate_refs(conn, [f"evidence:{e2}", f"evidence:{e1}"])

    assert len(counts) == 1, "部分重叠也必须按成员去重"


# --- VR-03 failures cache nothing ----------------------------------------------


@pytest.mark.asyncio
async def test_a_failed_batch_caches_no_member(engine) -> None:  # type: ignore[no-untyped-def]
    good = await _evidence(engine)
    counts = _count_validation_sql(engine)

    async with engine.begin() as conn, validation_scope():
        with pytest.raises(SourceValidationError):
            await validate_refs(conn, [f"evidence:{good}", "evidence:does-not-exist"])
        assert len(counts) == 1
        # The good member rode along in a FAILED batch, so it was never proven:
        # validating it alone must hit the database again.
        await validate_refs(conn, [f"evidence:{good}"])

    assert len(counts) == 2, "失败不写缓存"


@pytest.mark.asyncio
async def test_a_tombstoned_member_is_never_cached_as_live(engine) -> None:  # type: ignore[no-untyped-def]
    """VR-03b: existence alone is not liveness -- the tombstone check is the point."""

    from sora.cognition.lifecycle import forget_assertion

    evidence = await _evidence(engine, "会被遗忘的一句")
    assertion = await CognitionStore(engine).upsert_assertion(
        subject="user", predicate="goal", object="写完短篇", source_evidence_id=evidence
    )
    await forget_assertion(engine, assertion.id, "test")
    counts = _count_validation_sql(engine)

    async with engine.begin() as conn, validation_scope():
        with pytest.raises(SourceValidationError):
            await validate_refs(conn, [f"evidence:{evidence}"])
        assert len(counts) == 1
        # Still refused on the second call in the same scope: a tombstoned
        # member is never served from cache, and the refusal repeats.
        with pytest.raises(SourceValidationError):
            await validate_refs(conn, [f"evidence:{evidence}"])

    assert len(counts) == 2


# --- VR-04 no scope, no caching --------------------------------------------------


@pytest.mark.asyncio
async def test_without_a_scope_every_call_queries(engine) -> None:  # type: ignore[no-untyped-def]
    evidence = await _evidence(engine)
    refs = [f"evidence:{evidence}"]
    counts = _count_validation_sql(engine)

    async with engine.begin() as conn:
        await validate_refs(conn, refs)
        await validate_refs(conn, refs)
    async with engine.begin() as conn:
        await validate_refs(conn, refs)

    assert len(counts) == 3, "无 scope 时行为与旧版逐条一致"


# --- VR-05 the cache dies with the scope ------------------------------------------


@pytest.mark.asyncio
async def test_the_cache_dies_with_the_scope(engine) -> None:  # type: ignore[no-untyped-def]
    evidence = await _evidence(engine)
    refs = [f"evidence:{evidence}"]
    counts = _count_validation_sql(engine)

    async with engine.begin() as conn, validation_scope():
        await validate_refs(conn, refs)
        await validate_refs(conn, refs)
    assert len(counts) == 1

    # A NEW transaction (a forget could have interleaved here): full re-check.
    async with engine.begin() as conn, validation_scope():
        await validate_refs(conn, refs)
    assert len(counts) == 2, "跨事务绝不复用"


# --- VR-06 the grounded commit shape ----------------------------------------------


@pytest.mark.asyncio
async def test_commit_many_pays_one_validation_for_shared_evidence(engine) -> None:  # type: ignore[no-untyped-def]
    """The turn shape: owners + an episode-style callback all cite one evidence."""

    evidence = await _evidence(engine)
    refs = [f"evidence:{evidence}"]
    counts = _count_validation_sql(engine)
    calls: list[str] = []

    async def apply_with_callback_revalidation(conn):  # type: ignore[no-untyped-def]
        # episode.create_episode_on/continue_episode_on re-validate their refs
        # inside the caller's transaction; this is that call boundary.
        calls.append("callback")
        await validate_refs(conn, refs)
        return None

    async def apply_plain(conn):  # type: ignore[no-untyped-def]
        calls.append("plain")
        return None

    committer = CognitiveCommitter(engine)
    revision = await committer.commit_many(
        changes=[
            OwnerChange(
                owner="memory", evidence=list(refs), apply=apply_with_callback_revalidation
            ),
            OwnerChange(owner="emotion", evidence=list(refs), apply=apply_plain),
        ]
    )

    assert revision >= 1
    assert calls == ["callback", "plain"]
    assert len(counts) == 1, f"批内所有重验合计一条 SQL，实际 {len(counts)}"


# --- VR-07 the safety argument, fenced ---------------------------------------------

_TOMBSTONE_WRITE = re.compile(
    r"(INSERT\s+(?:OR\s+\w+\s+)?INTO\s+memory_tombstones"
    r"|UPDATE\s+memory_tombstones"
    r"|DELETE\s+FROM\s+memory_tombstones)",
    re.IGNORECASE,
)


def _scan_for_tombstone_writes(source: str) -> list[str]:
    return [m.group(0) for m in _TOMBSTONE_WRITE.finditer(source)]


def test_the_commit_machinery_never_writes_tombstones() -> None:
    """VR-07: the cache trusts the writer lock; forget must stay outside it.

    The member cache is only sound because nothing inside a commit transaction
    can tombstone a ref mid-batch. Tombstone writes live in lifecycle.py (the
    forget path), which never runs inside a cognitive commit. This fence makes
    that a checked property of the three modules the transaction executes
    (commit, sources, and the on-conn episode helpers its applies call), not a
    remembered fact. Positive control: the scanner must flag an injected
    violation, or the fence is decoration.
    """

    for module in (commit_module, sources_module, episode_module):
        source = Path(module.__file__).read_text(encoding="utf-8")
        hits = _scan_for_tombstone_writes(source)
        assert hits == [], f"{module.__name__} 不得在提交事务写 memory_tombstones: {hits}"

    # Positive control: a violating snippet must be caught by the same scanner.
    violating = (
        "async def forget_inside(conn):\n"
        "    await conn.execute(text(\n"
        "        \"INSERT INTO memory_tombstones (id, target_id) VALUES (:i, :t)\"\n"
        "    ))\n"
    )
    assert _scan_for_tombstone_writes(violating), "正例对照：扫描器必须能抓到注入的违规"
    assert _scan_for_tombstone_writes("UPDATE memory_tombstones SET x = 1")
    assert _scan_for_tombstone_writes("delete from memory_tombstones where 1=1")
    # Negative control: reads and unrelated writes are not flagged.
    assert _scan_for_tombstone_writes(
        "SELECT 1 FROM memory_tombstones WHERE target_id = :id"
    ) == []
