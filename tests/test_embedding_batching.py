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

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.indexing import EmbeddingIndexStore
from sora.cognition.store import CognitionStore
from sora.config import PROVIDER_STATUS
from sora.ports.embedding import (
    EMBED_BATCH_SIZE,
    OpenAICompatibleEmbedding,
    parse_embedding_response,
)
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


async def test_bad_embedding_row_only_retries_that_fact(engine: AsyncEngine) -> None:
    import json

    import httpx

    index = await _seed_pending(engine, 3)
    cog = CognitionStore(engine)
    request_inputs: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        inputs = body["input"]
        request_inputs.append(inputs)
        if len(inputs) == 1:
            return httpx.Response(
                200, json={"data": [{"index": 0, "embedding": [0.0, 1.0]}]}
            )
        return httpx.Response(
            200,
            content=(
                b'{"data":['
                b'{"index":0,"embedding":[1.0,0.0]},'
                b'{"index":1,"embedding":["bad-vector",0.0]},'
                b'{"index":2,"embedding":[0.0,1.0]}'
                b']}'
            ),
            headers={"content-type": "application/json"},
        )

    client = OpenAICompatibleEmbedding(
        {"api_key": "k", "base_url": "https://example.invalid/v1", "model": "m"},
        transport=httpx.MockTransport(handler),
    )
    index = EmbeddingIndexStore(engine, cognition=cog, embedding=client)

    PROVIDER_STATUS["embedding"] = "configured"
    try:
        result = await index.drain_outbox(limit=3)
    finally:
        PROVIDER_STATUS["embedding"] = "disabled"

    assert result == {"processed": 3, "skipped": 0, "failed": 0}
    assert [len(items) for items in request_inputs] == [3, 1]
    assert len(request_inputs[1]) == 1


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


async def test_embed_many_bounds_direct_calls_and_reuses_input_order() -> None:
    """The adapter, not only its current callers, owns the provider batch cap."""
    import json

    import httpx

    request_batches: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        inputs = body["input"]
        request_batches.append(inputs)
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": index, "embedding": [float(index)]}
                    for index in reversed(range(len(inputs)))
                ]
            },
        )

    client = OpenAICompatibleEmbedding(
        {"api_key": "k", "base_url": "https://example.invalid/v1", "model": "m"},
        transport=httpx.MockTransport(handler),
    )
    texts = [f"text-{index}" for index in range(EMBED_BATCH_SIZE + 2)]
    texts[EMBED_BATCH_SIZE] = " "

    vectors = await client.embed_many(texts)

    assert [len(batch) for batch in request_batches] == [EMBED_BATCH_SIZE, 1]
    assert sum(len(batch) for batch in request_batches) == EMBED_BATCH_SIZE + 1
    assert vectors[EMBED_BATCH_SIZE] is None
    assert vectors[0] == [0.0]
    assert vectors[-1] == [0.0]


async def test_embed_many_reuses_http_client_until_explicit_close(monkeypatch) -> None:
    import json

    import httpx

    created: list[dict[str, object]] = []
    real_async_client = httpx.AsyncClient

    class CountingClient:
        def __init__(self, **kwargs) -> None:
            created.append(kwargs)
            self._inner = real_async_client(**kwargs)

        async def post(self, *args, **kwargs):
            return await self._inner.post(*args, **kwargs)

        async def aclose(self) -> None:
            await self._inner.aclose()

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": index, "embedding": [float(index)]}
                    for index, _text in enumerate(body["input"])
                ]
            },
        )

    monkeypatch.setattr(httpx, "AsyncClient", CountingClient)
    client = OpenAICompatibleEmbedding(
        {"api_key": "k", "base_url": "https://example.invalid/v1", "model": "m"},
        transport=httpx.MockTransport(handler),
    )

    assert await client.embed_many(["a"]) == [[0.0]]
    assert await client.embed_many(["b"]) == [[0.0]]
    assert len(created) == 1

    await client.aclose()
    with pytest.raises(RuntimeError, match="client is closed"):
        await client.embed_many(["c"])


async def test_embed_many_does_not_guess_indices_for_malformed_rows() -> None:
    """An omitted index must not silently assign a vector to a different input."""
    import json

    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["input"] == ["a", "b", "c"]
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 2, "embedding": [2.0]},
                    {"index": 0, "embedding": [0.0]},
                    {"embedding": [99.0]},
                ]
            },
        )

    client = OpenAICompatibleEmbedding(
        {"api_key": "k", "base_url": "https://example.invalid/v1", "model": "m"},
        transport=httpx.MockTransport(handler),
    )

    assert await client.embed_many(["a", "b", "c"]) == [[0.0], None, [2.0]]


async def test_embed_many_marks_duplicate_indices_as_missing() -> None:
    """Ambiguous duplicate response indices are left for per-input fallback."""
    import json

    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["input"] == ["a", "b", "c"]
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [1.0]},
                    {"index": 1, "embedding": [99.0]},
                    {"index": 2, "embedding": [2.0]},
                ]
            },
        )

    client = OpenAICompatibleEmbedding(
        {"api_key": "k", "base_url": "https://example.invalid/v1", "model": "m"},
        transport=httpx.MockTransport(handler),
    )

    assert await client.embed_many(["a", "b", "c"]) == [None, None, [2.0]]


async def test_embed_many_keeps_bad_numeric_vectors_local_to_their_rows() -> None:
    """Malformed or unpersistable vectors must not discard the rest of a batch."""
    import json

    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["input"] == ["a", "b", "c", "d"]
        return httpx.Response(
            200,
            content=(
                b'{"data":['
                b'{"index":0,"embedding":[1.0,0.0]},'
                b'{"index":1,"embedding":[NaN,0.0]},'
                b'{"index":2,"embedding":[1.0,"not-a-number"]},'
                b'{"index":3,"embedding":[1e100,0.0]}'
                b']}'
            ),
            headers={"content-type": "application/json"},
        )

    client = OpenAICompatibleEmbedding(
        {"api_key": "k", "base_url": "https://example.invalid/v1", "model": "m"},
        transport=httpx.MockTransport(handler),
    )

    assert await client.embed_many(["a", "b", "c", "d"]) == [
        [1.0, 0.0],
        None,
        None,
        None,
    ]


async def test_enqueue_rejects_non_finite_vectors(engine: AsyncEngine) -> None:
    import pytest

    index = EmbeddingIndexStore(engine)

    with pytest.raises(ValueError, match="finite float32-compatible"):
        await index.enqueue_upsert(
            space_id="assertions-v1",
            target_type="assertion",
            target_id="test",
            vector=[float("inf"), 0.0],
        )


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


async def test_embed_many_skips_client_for_all_blank_inputs() -> None:
    import httpx

    def fail_if_called(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("blank inputs must not reach the provider")

    client = OpenAICompatibleEmbedding(
        {"api_key": "k", "base_url": "https://example.invalid/v1", "model": "m"},
        transport=httpx.MockTransport(fail_if_called),
    )

    assert await client.embed_many([" ", "\t"]) == [None, None]


def test_shared_embedding_response_parser_has_runtime_and_provider_modes() -> None:
    body = {
        "data": [
            {"index": 1, "embedding": [0.0, 1.0]},
            {"index": 0, "embedding": [1.0, 0.0]},
            {"embedding": [9.0, 9.0]},
        ]
    }

    assert parse_embedding_response(body, 3) == [[1.0, 0.0], [0.0, 1.0], None]
    with pytest.raises(ValueError, match="index"):
        parse_embedding_response(body, 3, strict=True)


async def test_repeat_texts_are_served_from_cache_without_requests() -> None:
    """Repeat queries skip the provider round trip (retrieval hot path win)."""
    import json

    import httpx

    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        body = json.loads(request.content)
        data = [
            {"index": i, "embedding": [float(i), 1.0]}
            for i in range(len(body["input"]))
        ]
        return httpx.Response(200, json={"data": data})

    client = OpenAICompatibleEmbedding(
        {"api_key": "k", "base_url": "https://example.invalid/v1", "model": "m"},
        transport=httpx.MockTransport(handler),
    )
    first = await client.embed_many(["重复问句", "另一句"])
    assert calls["count"] == 1

    again = await client.embed("重复问句")
    assert calls["count"] == 1  # cache hit: no request
    assert again == first[0]

    mixed = await client.embed_many(["新句子", "重复问句", "重复问句"])
    assert calls["count"] == 2  # one request for the single miss
    assert mixed[0] == [0.0, 1.0]
    assert mixed[1] == mixed[2] == first[0]
    await client.aclose()


async def test_embedding_cache_is_bounded_lru() -> None:
    import json

    import httpx

    from sora.ports.embedding import EMBED_CACHE_SIZE

    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        body = json.loads(request.content)
        data = [
            {"index": i, "embedding": [1.0, float(i)]}
            for i in range(len(body["input"]))
        ]
        return httpx.Response(200, json={"data": data})

    client = OpenAICompatibleEmbedding(
        {"api_key": "k", "base_url": "https://example.invalid/v1", "model": "m"},
        transport=httpx.MockTransport(handler),
    )
    texts = [f"第{i}句" for i in range(EMBED_CACHE_SIZE + 5)]
    await client.embed_many(texts)
    assert len(client._cache) == EMBED_CACHE_SIZE
    # Oldest entries were evicted: the first text misses again, the last hits.
    from sora.ports.embedding import EMBED_BATCH_SIZE

    fill_requests = (len(texts) + EMBED_BATCH_SIZE - 1) // EMBED_BATCH_SIZE
    await client.embed(texts[0])
    await client.embed(texts[-1])
    assert calls["count"] == fill_requests + 1
    await client.aclose()
