"""Source-propagation registry: derived rows die with their source (11.1/A1).

Three kinds of falsifiability live here:

1. Counter-probes on the registry itself -- deleting a row must surface its
   kind, and an owner missing from the map must be reported, so neither the
   kind map nor the owner inventory can drift silently.
2. Integration on real SQLite -- interests, culture memes and private thoughts
   are created inside the same commit as their trigger evidence without a
   source column of their own; forgetting the evidence must close them through
   the commit trace, blank their readable content, tombstone them, and leave
   them gone from every reader including ``public_export``.
3. Relearn -- the tombstone must not block a later, still-supported fact from
   recreating the derived row.
"""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.cognition.lifecycle import forget_assertion
from sora.cognition.sources import (
    _KIND_TABLES,
    COMMIT_OWNER_INVENTORY,
    KNOWN_UNCOVERED_PROPAGATION,
    SOURCE_PROPAGATION_RULES,
    STATELESS_PROPAGATION_OWNERS,
    missing_propagation_kinds,
    trace_propagation_rules,
    uncovered_propagation_owners,
)
from sora.cognition.store import CognitionStore
from sora.cognition.world_learning import WorldLearningStore
from sora.inner.culture import SharedCultureStore
from sora.inner.inner_life import InnerLifeStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    engine = await create_engine(tmp_path / "propagation.db")
    await apply_migrations(engine)
    yield engine
    await dispose_engine(engine)


def test_every_source_kind_has_a_closure_row() -> None:
    missing = missing_propagation_kinds(SOURCE_PROPAGATION_RULES)
    assert not missing, f"source kinds without any closure row: {sorted(missing)}"


def test_the_kind_map_and_the_registry_agree() -> None:
    """Every _KIND_TABLES kind is covered, and every rule kind is real."""

    assert {rule.source_kind for rule in SOURCE_PROPAGATION_RULES} == set(_KIND_TABLES)


def test_deleting_any_registry_row_surfaces_its_kind() -> None:
    """Counter-probe: the completeness check must be able to fail.

    One row is removed in turn; each removal has to show up as a missing kind
    unless a same-kind sibling still covers it.
    """
    for row in SOURCE_PROPAGATION_RULES:
        reduced = tuple(item for item in SOURCE_PROPAGATION_RULES if item is not row)
        missing = missing_propagation_kinds(reduced)
        if not missing:
            continue  # a same-kind sibling still covers it
        assert missing == {row.source_kind}


def test_every_commit_owner_is_accounted_for() -> None:
    uncovered = uncovered_propagation_owners(COMMIT_OWNER_INVENTORY)
    assert not uncovered, f"commit owners that would silently survive a forget: {uncovered}"


def test_an_unknown_commit_owner_is_reported_not_silently_kept() -> None:
    """Counter-probe: a future owner absent from the map must be reported."""

    assert uncovered_propagation_owners({"memory", "brand_new_owner"}) == ["brand_new_owner"]
    # The known-uncovered list is an auditable gap, not a silent pass. It is
    # empty since entity closed (2026-10-09): keeping the emptiness asserted
    # here means a future "just add it to the list" shortcut has to argue with
    # this test instead of passing silently. Coverage itself is what
    # test_every_commit_owner_is_accounted_for checks.
    assert KNOWN_UNCOVERED_PROPAGATION == {}, (
        "the uncovered list should be empty; new gaps need a rule, a stateless "
        "declaration, or an explicit entry replacing this assertion with a reason"
    )


def test_registry_rules_are_declared_not_generated() -> None:
    """Each trace rule's literal SQL names its declared table and nothing else."""

    for rule in trace_propagation_rules():
        assert rule.target_table in rule.close_sql, rule
        assert ":ids" in rule.close_sql, rule
        assert "f\"" not in rule.close_sql and "f'" not in rule.close_sql, rule
        if rule.content_column:
            assert rule.content_column in rule.close_sql, rule


def test_stateless_declarations_cover_their_owners() -> None:
    assert {"memory", "emotion", "relationship"} <= set(STATELESS_PROPAGATION_OWNERS)
    for rule in SOURCE_PROPAGATION_RULES:
        if rule.owner:
            assert rule.owner in COMMIT_OWNER_INVENTORY, rule


@pytest.mark.asyncio
async def test_registry_rules_carry_literals_for_real_tables(engine) -> None:
    """Each trace rule names an existing table/column shape (declared, not hoped)."""

    async with engine.connect() as conn:
        for rule in trace_propagation_rules():
            columns = {
                row[0]
                for row in (
                    await conn.execute(
                        text("SELECT name FROM pragma_table_info(:t)"),
                        {"t": rule.target_table},
                    )
                ).all()
            }
            assert rule.change_id_key in columns, (rule, columns)
            assert rule.content_column in columns, (rule, columns)


async def _anchor_evidence_and_trace(
    engine,
    *,
    owner: str,
    change: dict,
    object_value: str = "天文",
) -> tuple[str, str]:
    """Create a real evidence+assertion pair and one trace row citing it."""

    cognition = CognitionStore(engine)
    evidence_id = await cognition.append_evidence(
        content=f"用户说喜欢{object_value}", source="test"
    )
    assertion = await cognition.upsert_assertion(
        subject="user",
        predicate="likes",
        object=object_value,
        source_evidence_id=evidence_id,
    )
    assert assertion is not None
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO commit_traces
                    (id, revision, owner, evidence_json, change_json, created_at)
                VALUES (:id, 1, :owner, :evidence, :change, '2026-09-29T00:00:00+00:00')
                """
            ),
            {
                "id": str(uuid4()),
                "owner": owner,
                "evidence": json.dumps([f"evidence:{evidence_id}"]),
                "change": json.dumps(change),
            },
        )
    return evidence_id, assertion.id


@pytest.mark.asyncio
async def test_forgetting_evidence_closes_trace_derived_rows(engine) -> None:
    """The integration path: one commit's world/culture/inner rows all die."""

    world = WorldLearningStore(engine)
    culture = SharedCultureStore(engine)
    inner = InnerLifeStore(engine)

    interest = await world.add_interest("天文")
    meme = await culture.remember_meme(text_content="把话说完")
    thought = await inner.add_thought(content="他今天提到星空", kind="draft")

    evidence_id, assertion_id = await _anchor_evidence_and_trace(
        engine,
        owner="world",
        change={"interest_id": interest["interest_id"], "topic": "天文"},
    )
    async with engine.begin() as conn:
        for owner, change in (
            ("culture", {"item_id": meme["item_id"], "kind": "meme"}),
            ("inner", {"thought_id": thought["thought_id"], "kind": "draft"}),
        ):
            await conn.execute(
                text(
                    """
                    INSERT INTO commit_traces
                        (id, revision, owner, evidence_json, change_json, created_at)
                    VALUES (:id, 1, :owner, :evidence, :change, '2026-09-29T00:00:00+00:00')
                    """
                ),
                {
                    "id": str(uuid4()),
                    "owner": owner,
                    "evidence": json.dumps([f"evidence:{evidence_id}"]),
                    "change": json.dumps(change),
                },
            )
        # A stateless owner on the same evidence must be skipped, not closed.
        await conn.execute(
            text(
                """
                INSERT INTO commit_traces
                    (id, revision, owner, evidence_json, change_json, created_at)
                VALUES (:id, 1, 'emotion', :evidence, '{"mood":"ok"}',
                        '2026-09-29T00:00:00+00:00')
                """
            ),
            {"id": str(uuid4()), "evidence": json.dumps([f"evidence:{evidence_id}"])},
        )

    # Sanity: all three are visible before the forget.
    assert [item["topic"] for item in await world.list_interests()] == ["天文"]
    assert [item["item_id"] for item in await culture.list_memes()] == [meme["item_id"]]
    assert [item["thought_id"] for item in await inner.list_private()] == [
        thought["thought_id"]
    ]

    assert await forget_assertion(engine, assertion_id, "test_forget") is True

    assert await world.list_interests() == []
    assert await culture.list_memes() == []
    assert await inner.list_private() == []
    async with engine.connect() as conn:
        blanks = (
            await conn.execute(
                text(
                    "SELECT topic FROM interests WHERE interest_id = :id"
                    " UNION ALL SELECT text FROM culture_items WHERE item_id = :id2"
                    " UNION ALL SELECT content FROM inner_thoughts WHERE thought_id = :id3"
                ),
                {
                    "id": interest["interest_id"],
                    "id2": meme["item_id"],
                    "id3": thought["thought_id"],
                },
            )
        ).all()
        assert all(row[0] == "" for row in blanks), blanks
        tombstones = (
            await conn.execute(
                text(
                    "SELECT target_type FROM memory_tombstones "
                    "WHERE target_id IN (:a, :b, :c)"
                ),
                {
                    "a": interest["interest_id"],
                    "b": meme["item_id"],
                    "c": thought["thought_id"],
                },
            )
        ).scalars().all()
    assert set(tombstones) == {"world_interest", "culture_item", "inner_thought"}


@pytest.mark.asyncio
async def test_a_closed_thought_cannot_be_exported_even_if_once_shared(engine) -> None:
    """public_export is the only path out; a forgotten source seals it too."""

    inner = InnerLifeStore(engine)
    thought = await inner.add_thought(content="他喜欢面包", kind="draft")
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE inner_thoughts SET visibility = 'shared' WHERE thought_id = :id"),
            {"id": thought["thought_id"]},
        )
    await inner.decide_share(thought["thought_id"], share=True)

    _evidence_id, assertion_id = await _anchor_evidence_and_trace(
        engine,
        owner="inner",
        change={"thought_id": thought["thought_id"], "kind": "draft"},
        object_value="面包",
    )

    exported_before = await inner.public_export(thought["thought_id"])
    assert exported_before == "他喜欢面包"

    assert await forget_assertion(engine, assertion_id, "test_forget") is True
    assert await inner.public_export(thought["thought_id"]) is None
    assert await inner.list_private() == []


@pytest.mark.asyncio
async def test_relearning_after_a_forget_is_not_blocked_by_the_tombstone(engine) -> None:
    world = WorldLearningStore(engine)
    interest = await world.add_interest("天文")
    _evidence_id, assertion_id = await _anchor_evidence_and_trace(
        engine,
        owner="world",
        change={"interest_id": interest["interest_id"]},
    )

    assert await forget_assertion(engine, assertion_id, "test_forget") is True
    assert await world.list_interests() == []

    again = await world.add_interest("天文")
    assert again["status"] == "active"
    assert [item["topic"] for item in await world.list_interests()] == ["天文"]


@pytest.mark.asyncio
async def test_an_owner_without_a_registry_row_fails_the_forget_closed(engine) -> None:
    """A trace citing an unaccounted owner must stop the forget, not skip it."""

    world = WorldLearningStore(engine)
    interest = await world.add_interest("天文")
    evidence_id, assertion_id = await _anchor_evidence_and_trace(
        engine,
        owner="brand_new_owner",
        change={"interest_id": interest["interest_id"]},
    )
    # The unaccounted owner also has no rule to close anything, so nothing was
    # written through its change that the registry could reach -- the point is
    # that the forget refuses rather than leaving the trace half-processed.
    with pytest.raises(ValueError, match="brand_new_owner"):
        await forget_assertion(engine, assertion_id, "test_forget")
