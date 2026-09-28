"""Retirement intent extraction: a negated fact must be able to withdraw an existing one.

Baseline case C3: 「我已经没有养猫了。」 produced neither a fact nor a withdrawal, so the
stored ``has_pet/猫`` stayed active and kept answering 「我养什么宠物？」. The retraction
channel is not a predicate -- it names the predicate it withdraws -- so nothing here may
introduce a new stored vocabulary.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.cognition.encoding import extract_user_retractions
from sora.cognition.store import CognitionStore
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    applied = await apply_migrations(eng)
    assert "0005_cognition" in applied
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def cog(engine):
    return CognitionStore(engine)


def _triples(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    return [
        {"subject": "user", "predicate": predicate, "object": value} for predicate, value in pairs
    ]


@pytest.mark.parametrize(
    ("message", "value"),
    [
        ("我已经没有养猫了。", "猫"),
        ("我没有养猫了。", "猫"),
        ("我没养猫了。", "猫"),
        ("我不再养猫了。", "猫"),
        ("我以后不养猫了。", "猫"),
        ("我不养猫。", "猫"),
        ("我早就不养狗了", "狗"),
    ],
)
def test_negated_pet_statement_is_a_retraction_of_the_positive_predicate(
    message: str, value: str
) -> None:
    assert extract_user_retractions(message) == _triples(("has_pet", value))


def test_retraction_and_new_fact_can_share_one_message() -> None:
    assert extract_user_retractions("我不再养猫了，我现在养狗。") == _triples(("has_pet", "猫"))


@pytest.mark.parametrize(
    "message",
    [
        # Same suppression the fact path uses: a question, a hedge, a report or a joke
        # never withdraws anything.
        "我没有养猫吗？",
        "我有没有养猫",
        "也许我不再养猫了",
        "如果我不养猫，你会推荐什么？",
        "他说我没有养猫。",
        "朋友说，我不养猫",
        "我不养猫，只是开玩笑",
        "‘我没有养猫’",
        # Nothing to withdraw: not a negation of a pet frame.
        "我养猫。",
        "我没有狗",
        "我不喜欢猫",
        "",
    ],
)
def test_retraction_abstains_where_the_fact_path_abstains(message: str) -> None:
    assert extract_user_retractions(message) == []


async def _objects(cog: CognitionStore, query: str) -> list[str]:
    return [item.object for item in await cog.search_active(query, limit=5)]
async def _remember(cog: CognitionStore, predicate: str, value: str, *, content: str) -> str:
    evidence = await cog.append_evidence(content=content, source="test")
    assertion = await cog.upsert_assertion(
        subject="user",
        predicate=predicate,
        object=value,
        source_evidence_id=evidence,
        confidence=1.0,
    )
    assert assertion is not None
    return assertion.id


async def test_retraction_retires_the_fact_from_every_answering_channel(
    cog: CognitionStore, engine
) -> None:
    """Flipping ``assertions.status`` alone is not enough.

    The supersede path already deletes the FTS row, the embedding cache row and drops the
    pending outbox entry. A retraction that skips those leaves the fact reachable through
    a second index -- the shape this repo keeps getting burned by.
    """
    pet_id = await _remember(cog, "has_pet", "猫", content="我养猫。")
    evidence = await cog.append_evidence(content="我已经没有养猫了。", source="test")

    retired = await cog.retract_assertion(
        subject="user", predicate="has_pet", object="猫", source_evidence_id=evidence
    )

    assert retired is not None and retired.id == pet_id
    assert await cog.search_active("我养什么宠物？", limit=5) == []
    assert [item.id for item in await cog.list_active_assertions(limit=20)] == []
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT status, superseded_by FROM assertions WHERE id = :id"),
                {"id": pet_id},
            )
        ).mappings().one()
        assert row["status"] == "superseded"
        assert row["superseded_by"] is None
        fts = (
            await conn.execute(
                text("SELECT COUNT(*) FROM assertion_search WHERE assertion_id = :id"),
                {"id": pet_id},
            )
        ).scalar_one()
        assert fts == 0
        cached = (
            await conn.execute(
                text("SELECT COUNT(*) FROM embedding_cache WHERE target_id = :id"),
                {"id": pet_id},
            )
        ).scalar_one()
        assert cached == 0
        pending = (
            await conn.execute(
                text(
                    "SELECT COUNT(*) FROM index_outbox "
                    "WHERE target_id = :id AND state = 'pending'"
                ),
                {"id": pet_id},
            )
        ).scalar_one()
        assert pending == 0


async def test_retraction_keeps_the_withdrawn_fact_answerable_as_history(
    cog: CognitionStore,
) -> None:
    """The user did once have the cat; correcting the present must not erase the past."""
    await _remember(cog, "has_pet", "猫", content="我养猫。")
    evidence = await cog.append_evidence(content="我已经没有养猫了。", source="test")
    await cog.retract_assertion(
        subject="user", predicate="has_pet", object="猫", source_evidence_id=evidence
    )

    assert await _objects(cog, "我以前养什么") == ["猫"]


async def test_retracted_predicate_can_be_stated_again(cog: CognitionStore) -> None:
    """No tombstone: withdrawing and later re-stating is a normal correction cycle."""
    await _remember(cog, "has_pet", "猫", content="我养猫。")
    withdraw = await cog.append_evidence(content="我不再养猫了。", source="test")
    await cog.retract_assertion(
        subject="user", predicate="has_pet", object="猫", source_evidence_id=withdraw
    )

    restated = await _remember(cog, "has_pet", "猫", content="我又养猫了。")
    assert await _objects(cog, "我养什么宠物？") == ["猫"]
    assert restated is not None


async def test_retraction_only_touches_the_object_it_names(cog: CognitionStore) -> None:
    await _remember(cog, "has_pet", "猫", content="我养猫。")
    await _remember(cog, "has_pet", "金鱼", content="我养了金鱼。")
    evidence = await cog.append_evidence(content="我不养猫了。", source="test")

    await cog.retract_assertion(
        subject="user", predicate="has_pet", object="猫", source_evidence_id=evidence
    )

    assert await _objects(cog, "我养什么宠物？") == ["金鱼"]


async def test_retracting_an_absent_fact_returns_none(cog: CognitionStore) -> None:
    evidence = await cog.append_evidence(content="我不养猫了。", source="test")

    assert (
        await cog.retract_assertion(
            subject="user", predicate="has_pet", object="猫", source_evidence_id=evidence
        )
        is None
    )
    assert await cog.list_active_assertions(limit=20) == []


class _NoGeneration:
    """Fail loudly if ingest ever starts a reply."""

    profile_id = "offline-diagnostic-no-generation"
    supports_tools = False

    async def stream(self, **_kwargs):
        raise AssertionError("retraction ingest must not generate a reply")
        yield  # pragma: no cover - keep the async iterator shape


async def _turn(runs, conversation, conversation_id: str, *, seq: int, text: str):
    message_id = await conversation.insert_message(
        conversation_id=conversation_id, role="user", content=text, seq=seq
    )
    return await runs._commit_user_turn(
        conversation_id=conversation_id, run_id=None, content=text, message_id=message_id
    )


@pytest.mark.parametrize("mode", ["committer", "legacy"])
async def test_a_negated_fact_is_withdrawn_through_core_ingest(
    engine, mode: str
) -> None:
    """Both write paths must withdraw, not just the one the runtime prefers.

    The interest bypass failed the same way: the memory path decided correctly while the
    second write path kept its own opinion. One test, both modes, so parity is structural.
    """
    from sora.application.conversation import ConversationStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.runtime.runs import RunController

    conversation = ConversationStore(engine)
    await conversation.ensure_schema()
    cognition = CognitionStore(engine)
    committer = CognitiveCommitter(engine) if mode == "committer" else None
    runs = RunController(
        conversation,
        _NoGeneration(),
        emit=_noop_emit,
        cognition=cognition,
        committer=committer,
        embedding=None,
    )
    conversation_id = await conversation.create_conversation(title=f"retraction {mode}")

    await _turn(runs, conversation, conversation_id, seq=1, text="我养猫。")
    assert await _objects(cognition, "我养什么宠物？") == ["猫"]

    await _turn(runs, conversation, conversation_id, seq=2, text="我已经没有养猫了。")

    assert await cognition.search_active("我养什么宠物？", limit=5) == []
    active = await cognition.list_active_assertions(limit=20)
    assert [item.predicate for item in active] == []
    if committer is not None:
        traces = await committer.traces(limit=5)
        memory = next(trace for trace in traces if trace["owner"] == "memory")
        # The memory owner creates the turn's evidence, so its trace carries the link in
        # the change payload rather than in the pre-validated evidence refs.
        assert memory["change"]["retracted"]
        assert memory["change"]["evidence_id"], "withdrawal recorded without its evidence"


async def test_a_question_about_a_fact_does_not_withdraw_it(cog: CognitionStore, engine) -> None:
    from sora.application.conversation import ConversationStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.runtime.runs import RunController

    conversation = ConversationStore(engine)
    await conversation.ensure_schema()
    committer = CognitiveCommitter(engine)
    runs = RunController(
        conversation,
        _NoGeneration(),
        emit=_noop_emit,
        cognition=cog,
        committer=committer,
        embedding=None,
    )
    conversation_id = await conversation.create_conversation(title="retraction guards")
    await _turn(runs, conversation, conversation_id, seq=1, text="我养猫。")

    await _turn(runs, conversation, conversation_id, seq=2, text="我有没有养猫")

    assert await _objects(cog, "我养什么宠物？") == ["猫"]


async def _noop_emit(kind: str, payload: dict) -> None:
    return None
