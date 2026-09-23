"""Embedding must be batched: one request per batch, not one per fact.

The drain used to call embed() once per pending fact. Against a real provider each
call is a network round trip, so draining 50 facts measured 3.3 s at a 50 ms round
trip; with batching the same work is 2 requests and ~231 ms.

These tests pin the request count and the failure behaviour, using a fake client
so no provider is contacted.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.indexing import EmbeddingIndexStore
from sora.cognition.store import CognitionStore
from sora.config import PROVIDER_STATUS
from sora.ports.embedding import EMBED_BATCH_SIZE, OpenAICompatibleEmbedding
from sora.store import apply_migrations, create_engine, dispose_engine


class RecordingEmbedding:
    """Records batch sizes and can fail a chosen number of leading calls."""

    def __init__(self, *, fail_first: int = 0, dim: int = 4) -> None:
        self.batch_sizes: list[int] = []
        self.single_calls = 0
        self._fail_first = fail_first
        self._dim = dim

    async def embed(self, text_value: str) -> list[float] | None:
        self.single_calls += 1
        return [0.5] * self._dim if text_value.strip() else None

    async def embed_many(self, texts: list[str]) -> list[list[float] | None]:
        self.batch_sizes.append(len(texts))
        if len(self.batch_sizes) <= self._fail_first:
            raise RuntimeError("simulated provider failure")
        return [[0.5] * self._dim if t.strip() else None for t in texts]


@pytest_asyncio.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    eng = await create_engine(tmp_path / "embed.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def _seed_pending(engine: AsyncEngine, count: int) -> EmbeddingIndexStore:
    cog = CognitionStore(engine)
    index = EmbeddingIndexStore(engine, cognition=cog)
    await index.ensure_space()
    for i in range(count):
        ev = await cog.append_evidence(content=f"user:likes=item{i}", source="test")
        assertion = await cog.upsert_assertion(
            subject="user", predicate="likes", object=f"item{i}", source_evidence_id=ev
        )
        assert assertion is not None
        await index.enqueue_upsert(
            space_id="assertions-v1",
            target_type="assertion",
            target_id=assertion.id,
            vector=None,
        )
    return index


async def test_drain_batches_requests_instead_of_one_per_fact(engine: AsyncEngine) -> None:
    """50 pending facts must cost ceil(50 / batch) requests, not 50."""
    cog = CognitionStore(engine)
    client = RecordingEmbedding()
    index = EmbeddingIndexStore(engine, cognition=cog, embedding=client)
    await index.ensure_space()
    for i in range(50):
        ev = await cog.append_evidence(content=f"user:likes=item{i}", source="test")
        assertion = await cog.upsert_assertion(
            subject="user", predicate="likes", object=f"item{i}", source_evidence_id=ev
        )
        assert assertion is not None
        await index.enqueue_upsert(
            space_id="assertions-v1",
            target_type="assertion",
            target_id=assertion.id,
            vector=None,
        )

    PROVIDER_STATUS["embedding"] = "configured"
    try:
        result = await index.drain_outbox(limit=50)
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"

    assert result["processed"] == 50
    assert result["failed"] == 0
    assert client.single_calls == 0, "every fact should arrive through a batch"
    assert len(client.batch_sizes) == 2, client.batch_sizes
    assert client.batch_sizes[0] == EMBED_BATCH_SIZE
    assert sum(client.batch_sizes) == 50


async def test_batch_failure_falls_back_to_per_fact_calls(engine: AsyncEngine) -> None:
    """One bad input must not lose the whole batch."""
    index = await _seed_pending(engine, 4)
    cog = CognitionStore(engine)
    client = RecordingEmbedding(fail_first=1)
    index = EmbeddingIndexStore(engine, cognition=cog, embedding=client)

    PROVIDER_STATUS["embedding"] = "configured"
    try:
        result = await index.drain_outbox(limit=4)
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"

    assert result["processed"] == 4
    assert result["failed"] == 0
    assert client.single_calls == 4, "the failed batch should retry per fact"


async def test_embed_many_places_vectors_by_reported_index() -> None:
    """A provider that reorders rows must not shift vectors onto wrong facts."""
    import json

    import httpx

    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        captured["input"] = body["input"]
        # Deliberately reversed order, each row tagged with its input index.
        data = [
            {"index": i, "embedding": [float(i), 1.0]}
            for i in reversed(range(len(body["input"])))
        ]
        return httpx.Response(200, json={"data": data})

    client = OpenAICompatibleEmbedding(
        {"api_key": "k", "base_url": "https://example.invalid/v1", "model": "m"},
        transport=httpx.MockTransport(handler),
    )
    vectors = await client.embed_many(["a", "b", "c"])
    assert captured["input"] == ["a", "b", "c"]
    assert vectors == [[0.0, 1.0], [1.0, 1.0], [2.0, 1.0]]


async def test_embed_many_returns_none_for_blank_inputs_without_sending_them() -> None:
    """Blank text is skipped and mapped back to None in place."""
    import json

    import httpx

    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        captured["input"] = body["input"]
        rows = [{"index": i, "embedding": [1.0]} for i in range(len(body["input"]))]
        return httpx.Response(200, json={"data": rows})

    client = OpenAICompatibleEmbedding(
        {"api_key": "k", "base_url": "https://example.invalid/v1", "model": "m"},
        transport=httpx.MockTransport(handler),
    )
    vectors = await client.embed_many(["x", "   ", "y"])
    assert captured["input"] == ["x", "y"]
    assert vectors == [[1.0], None, [1.0]]
