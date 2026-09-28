"""Interest projection must follow accepted memory facts, in both Core ingest modes.

All cases use isolated SQLite and the real Core commit path. Fault injection is
limited to the memory-storage boundary; no provider or generated reply is used.
"""

from __future__ import annotations

import socket
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.application.conversation import ConversationStore
from sora.cognition.commit import CognitiveCommitter
from sora.cognition.store import CognitionStore
from sora.cognition.world_learning import WorldLearningStore
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

NON_ASSERTIONS = (
    pytest.param("也许我对天文感兴趣。", id="uncertain"),
    pytest.param("我对天文感兴趣吗？", id="question"),
    pytest.param("他说“我对天文感兴趣”。", id="reported-quote"),
    pytest.param("如果我对天文感兴趣，你会推荐什么？", id="hypothetical"),
)
POSITIVE = "我对天文感兴趣。"
LIKE = {"subject": "user", "predicate": "likes", "object": "天文"}
DISLIKE = {"subject": "user", "predicate": "dislikes", "object": "天文"}


class NoGenerationModel:
    profile_id = "offline-interest-gate-test"
    supports_tools = False

    async def stream(self, **_kwargs):
        pytest.fail("ingest-only interest tests must not request model generation")
        yield ModelChunk(text="", done=True)  # pragma: no cover


@pytest.fixture(autouse=True)
def no_external_network(monkeypatch):
    """Keep Windows asyncio's socketpair working, but prohibit remote connections."""
    original_connect = socket.socket.connect
    original_getaddrinfo = socket.getaddrinfo

    def connect(sock, address):
        if not isinstance(address, tuple) or address[0] not in {"127.0.0.1", "::1"}:
            pytest.fail("external network is forbidden in interest-gate tests")
        return original_connect(sock, address)

    def getaddrinfo(host, *args, **kwargs):
        if host not in {"127.0.0.1", "::1", "localhost", None}:
            pytest.fail("external DNS is forbidden in interest-gate tests")
        return original_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


@dataclass
class GateHarness:
    mode: str
    engine: AsyncEngine
    conversation: ConversationStore
    cognition: CognitionStore
    world: WorldLearningStore
    runs: RunController
    conversation_id: str
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    sequence: int = 0

    async def ingest(self, content: str):
        self.sequence += 1
        message_id = await self.conversation.insert_message(
            conversation_id=self.conversation_id,
            role="user",
            content=content,
            seq=self.sequence,
        )
        return await self.runs._commit_user_turn(
            conversation_id=self.conversation_id,
            run_id=None,
            content=content,
            message_id=message_id,
        )

    async def facts(self):
        return sorted(
            (item.subject, item.predicate, item.object)
            for item in await self.cognition.list_active_assertions()
        )

    async def interests(self):
        return sorted(item["topic"] for item in await self.world.list_interests())

    async def assert_healthy_ingest(self):
        async with self.engine.connect() as conn:
            count = (await conn.execute(text("SELECT COUNT(*) FROM evidence_events"))).scalar_one()
        assert count == self.sequence
        assert not any(payload.get("status") == "unavailable" for _, payload in self.events)


@pytest_asyncio.fixture(params=("unified", "legacy"))
async def gate(request, tmp_path: Path):
    engine = await create_engine(tmp_path / "interest-gate.sqlite3")
    try:
        await apply_migrations(engine)
        conversation = ConversationStore(engine)
        await conversation.ensure_schema()
        cognition = CognitionStore(engine)
        world = WorldLearningStore(engine)
        events: list[tuple[str, dict[str, Any]]] = []

        async def emit(kind, payload):
            events.append((kind, payload))

        runs = RunController(
            conversation,
            NoGenerationModel(),
            emit=emit,
            cognition=cognition,
            world=world,
            embedding=None,
            committer=CognitiveCommitter(engine) if request.param == "unified" else None,
        )
        assert runs._extractor.strategies == ()
        conversation_id = await conversation.create_conversation(title="synthetic interest gate")
        yield GateHarness(
            request.param,
            engine,
            conversation,
            cognition,
            world,
            runs,
            conversation_id,
            events,
        )
    finally:
        await dispose_engine(engine)


@pytest.mark.parametrize("content", NON_ASSERTIONS)
@pytest.mark.asyncio
async def test_non_assertions_do_not_write_interest_through_either_owner_path(gate, content):
    await gate.ingest(content)
    await gate.assert_healthy_ingest()
    assert await gate.facts() == []
    assert await gate.interests() == []


@pytest.mark.asyncio
async def test_explicit_accepted_interest_is_not_blocked(gate):
    await gate.ingest(POSITIVE)
    await gate.assert_healthy_ingest()
    assert await gate.facts() == [("user", "likes", "天文")]
    assert await gate.interests() == ["天文"]


@pytest.mark.asyncio
async def test_a_plain_like_does_not_expand_the_explicit_interest_selection(gate):
    await gate.ingest("我喜欢天文。")
    await gate.assert_healthy_ingest()
    assert await gate.facts() == [("user", "likes", "天文")]
    assert await gate.interests() == []


@pytest.mark.asyncio
async def test_storage_rejection_cannot_fall_back_to_raw_interest_regex(gate, monkeypatch):
    calls = []

    async def reject(**kwargs):
        calls.append(kwargs)
        return None

    monkeypatch.setattr(gate.cognition, "upsert_assertion", reject)
    await gate.ingest(POSITIVE)
    await gate.assert_healthy_ingest()
    assert len(calls) == 1
    assert await gate.facts() == []
    assert await gate.interests() == []


@pytest.mark.parametrize("replacement", [{"predicate": "dislikes"}, {"object": "园艺"}])
@pytest.mark.asyncio
async def test_owner_uses_returned_storage_fields_not_unaccepted_proposal(
    gate, monkeypatch, replacement
):
    original = gate.cognition.upsert_assertion

    async def accept_different_fields(**kwargs):
        return await original(**{**kwargs, **replacement})

    monkeypatch.setattr(gate.cognition, "upsert_assertion", accept_different_fields)
    await gate.ingest(POSITIVE)
    await gate.assert_healthy_ingest()
    accepted = {**LIKE, **replacement}
    assert await gate.facts() == [(accepted["subject"], accepted["predicate"], accepted["object"])]
    assert await gate.interests() == []


@pytest.mark.parametrize("failure_at", ["append_evidence", "upsert_assertion"])
@pytest.mark.asyncio
async def test_memory_failure_must_not_write_interest(gate, monkeypatch, failure_at):
    calls = []

    async def fail(**kwargs):
        calls.append(kwargs)
        raise RuntimeError("injected memory failure")

    monkeypatch.setattr(gate.cognition, failure_at, fail)
    await gate.ingest(POSITIVE)
    assert len(calls) == 1
    assert any(payload.get("status") == "unavailable" for _, payload in gate.events)
    assert await gate.facts() == []
    assert await gate.interests() == []


@pytest.mark.asyncio
async def test_failure_after_one_accepted_fact_still_closes_interest_owner(gate, monkeypatch):
    original = gate.cognition.upsert_assertion
    calls = []

    async def fail_second(**kwargs):
        calls.append(kwargs)
        if len(calls) == 2:
            raise RuntimeError("injected second-assertion failure")
        return await original(**kwargs)

    monkeypatch.setattr(gate.cognition, "upsert_assertion", fail_second)
    await gate.ingest("我对天文感兴趣，我喜欢园艺。")
    assert len(calls) == 2
    assert any(payload.get("status") == "unavailable" for _, payload in gate.events)
    assert await gate.interests() == []
    if gate.mode == "unified":
        assert await gate.facts() == []  # The real unified transaction rolled back.
    # Legacy may retain the first write; a failed memory step still cannot promote it.


@pytest.mark.parametrize(
    ("content", "predicate", "interests"),
    [
        ("我对天文感兴趣，我不喜欢天文。", "dislikes", []),
        ("我不喜欢天文，我对天文感兴趣。", "likes", ["天文"]),
    ],
    ids=("dislike-last-vetoes", "like-last-allows"),
)
@pytest.mark.asyncio
async def test_last_accepted_polarity_in_one_turn_controls_interest(
    gate, content, predicate, interests
):
    await gate.ingest(content)
    await gate.assert_healthy_ingest()
    assert await gate.facts() == [("user", predicate, "天文")]
    assert await gate.interests() == interests


@pytest.mark.parametrize("content", NON_ASSERTIONS)
def test_standalone_compatibility_uses_main_fact_acceptance(content):
    assert WorldLearningStore.extract_interest(content) is None
    assert WorldLearningStore.extract_interest(content, accepted_facts=None) is None


@pytest.mark.parametrize("content", [POSITIVE, "我对天文很感兴趣。"])
def test_standalone_explicit_interest_positive_controls(content):
    assert WorldLearningStore.extract_interest(content) == "天文"
    assert WorldLearningStore.extract_interest(content, accepted_facts=None) == "天文"


def test_standalone_plain_like_is_not_an_interest():
    assert WorldLearningStore.extract_interest("我喜欢天文。") is None
    assert WorldLearningStore.extract_interest("我喜欢天文。", accepted_facts=[LIKE]) is None


@pytest.mark.parametrize(
    "accepted_facts",
    [[], [DISLIKE], [{**LIKE, "subject": "someone_else"}], [{**LIKE, "object": "园艺"}]],
    ids=("explicit-empty-veto", "dislike-only", "other-subject", "different-object"),
)
def test_explicit_memory_decisions_are_authoritative(accepted_facts):
    assert WorldLearningStore.extract_interest(POSITIVE, accepted_facts=accepted_facts) is None


def test_explicit_accepted_user_like_allows_the_matching_interest():
    assert WorldLearningStore.extract_interest(POSITIVE, accepted_facts=[LIKE]) == "天文"


@pytest.mark.parametrize(
    ("facts", "expected"),
    [([LIKE, DISLIKE], None), ([DISLIKE, LIKE], "天文")],
    ids=("dislike-last", "like-last"),
)
def test_explicit_decision_order_preserves_same_object_polarity(facts, expected):
    assert WorldLearningStore.extract_interest(POSITIVE, accepted_facts=facts) == expected
