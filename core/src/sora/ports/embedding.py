"""Configured embedding client. Disabled unless the environment names a provider.

The key stays in the process environment. It is not written to SQLite, logs, or
trace payloads. Callers must still restrict vectors to an FTS selection.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Mapping
from typing import Any, Protocol

import httpx

from sora.config import provider_env_file_settings
from sora.vector_math import finite_embedding_vector


class EmbeddingClient(Protocol):
    async def embed(self, text_value: str) -> list[float] | None: ...

    async def embed_many(self, texts: list[str]) -> list[list[float] | None]:
        """Embed several texts. Implementations should use as few requests as
        possible: the OpenAI-compatible API accepts a list of inputs and returns
        one embedding per input, so one request can cover a whole batch."""
        ...

    async def aclose(self) -> None: ...


class DisabledEmbedding:
    async def embed(self, text_value: str) -> list[float] | None:
        del text_value
        return None

    async def embed_many(self, texts: list[str]) -> list[list[float] | None]:
        return [None for _ in texts]

    async def aclose(self) -> None:
        return None


# Providers cap how many inputs one request may carry. Staying well under the
# usual 2048 limit keeps a batch inside a single round trip without risking a
# rejection, and bounds how much work one failure can discard.
EMBED_BATCH_SIZE = 32
# Process-local cache size for repeat embeddings (queries are highly repetitive
# in companion usage; see OpenAICompatibleEmbedding._cache).
EMBED_CACHE_SIZE = 512


def parse_embedding_response(
    body: object,
    input_count: int,
    *,
    strict: bool = False,
) -> list[list[float] | None]:
    """Map provider rows to payload order with optional fail-closed completeness.

    Runtime callers use the non-strict mode so one malformed row becomes a
    per-input fallback. Evaluation callers use strict mode so missing,
    duplicated, or malformed rows fail the provider case instead of being
    mistaken for a successful quality result.
    """
    if input_count < 0:
        raise ValueError("embedding input count must be non-negative")
    if not isinstance(body, Mapping):
        raise ValueError("embedding response must be an object")
    rows = body.get("data")
    if not isinstance(rows, list):
        raise ValueError("embedding response must contain a data array")

    results: list[list[float] | None] = [None] * input_count
    seen_indices: set[int] = set()
    duplicate_indices: set[int] = set()
    invalid_index = False
    invalid_vector = False
    for row in rows:
        if not isinstance(row, Mapping):
            invalid_index = True
            continue
        index = row.get("index")
        if (
            not isinstance(index, int)
            or isinstance(index, bool)
            or not 0 <= index < input_count
        ):
            invalid_index = True
            continue
        if index in seen_indices:
            duplicate_indices.add(index)
            continue
        seen_indices.add(index)
        vector = finite_embedding_vector(row.get("embedding"))
        if vector is None:
            invalid_vector = True
            continue
        results[index] = vector

    if strict:
        if invalid_index or duplicate_indices:
            raise ValueError("embedding response indexes must be unique and in range")
        if invalid_vector:
            raise ValueError(
                "embedding response vectors must contain finite float32-compatible numbers"
            )
        if any(vector is None for vector in results):
            raise ValueError("embedding response is missing one or more input indexes")
    for index in duplicate_indices:
        results[index] = None
    return results


class OpenAICompatibleEmbedding:
    def __init__(
        self,
        settings: dict[str, str],
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self._client_lock = asyncio.Lock()
        self._closed = False
        # Process-local LRU keyed by (model, input text). Companion queries are
        # highly repetitive ("我叫什么名字"), and a repeat hit skips a ~0.7s
        # provider round trip in the retrieval hot path. Same text -> same
        # stored vector by construction of the cache key.
        self._cache: dict[tuple[str, str], list[float]] = {}
        self._cache_order: list[tuple[str, str]] = []

    def _cache_get(self, key: tuple[str, str]) -> list[float] | None:
        hit = self._cache.get(key)
        if hit is not None:
            self._cache_order.remove(key)
            self._cache_order.append(key)
        return hit

    def _cache_put(self, key: tuple[str, str], vector: list[float]) -> None:
        if key in self._cache:
            return
        self._cache[key] = vector
        self._cache_order.append(key)
        while len(self._cache_order) > EMBED_CACHE_SIZE:
            oldest = self._cache_order.pop(0)
            self._cache.pop(oldest, None)

    async def embed(self, text_value: str) -> list[float] | None:
        key = (self._settings["model"], text_value)
        hit = self._cache_get(key)
        if hit is not None:
            return list(hit)
        vectors = await self.embed_many([text_value])
        vector = vectors[0] if vectors else None
        if vector is not None:
            self._cache_put(key, vector)
        return vector

    async def embed_many(self, texts: list[str]) -> list[list[float] | None]:
        """Embed inputs in bounded requests and preserve the caller's order.

        A single caller may provide more than the provider-safe batch size. The
        adapter owns the cap so new callers cannot accidentally create an
        oversized request. One AsyncClient is reused across batches and
        subsequent calls until ``aclose()`` to retain connection pooling.
        Missing/blank inputs yield None in place. Cache hits (same model+text
        as a previous call on this adapter instance) are served without a
        request and do not disturb batch boundaries of the misses.
        The API returns one entry per input with an ``index`` field; entries are
        placed back by that index rather than response position. Only unique,
        in-range integer indices are trusted; malformed or duplicate rows leave
        the affected slot as None so callers can retry that input individually.
        """
        if not texts:
            return []
        results: list[list[float] | None] = [None] * len(texts)
        if not any(text_value.strip() for text_value in texts):
            return results
        pending: list[int] = []
        for index, text_value in enumerate(texts):
            if not text_value.strip():
                continue
            key = (self._settings["model"], text_value)
            hit = self._cache_get(key)
            if hit is not None:
                results[index] = list(hit)
            else:
                pending.append(index)
        if not pending:
            return results
        url = self._settings["base_url"].rstrip("/") + "/embeddings"
        headers = {
            "Authorization": f"Bearer {self._settings['api_key']}",
            "Content-Type": "application/json",
        }
        client = await self._get_client()
        for start in range(0, len(pending), EMBED_BATCH_SIZE):
            pending_batch = pending[start : start + EMBED_BATCH_SIZE]
            payload_texts = [texts[i] for i in pending_batch if texts[i].strip()]
            if not payload_texts:
                continue
            response = await client.post(
                url,
                json={"model": self._settings["model"], "input": payload_texts},
                headers=headers,
            )
            response.raise_for_status()
            body = response.json()
            parsed = parse_embedding_response(body, len(payload_texts))
            payload_positions = [i for i in pending_batch if texts[i].strip()]
            for position, vector in enumerate(parsed):
                if vector is None:
                    continue
                original = payload_positions[position]
                results[original] = vector
                self._cache_put((self._settings["model"], texts[original]), vector)
        return results

    async def _get_client(self) -> httpx.AsyncClient:
        if self._closed:
            raise RuntimeError("embedding client is closed")
        if self._client is not None:
            return self._client
        async with self._client_lock:
            if self._closed:
                raise RuntimeError("embedding client is closed")
            if self._client is None:
                # trust_env=False：与 media_fetch/recognizer 同一纪律。
                client_kwargs: dict[str, Any] = {"timeout": 30.0, "trust_env": False}
                if self._transport is not None:
                    client_kwargs["transport"] = self._transport
                self._client = httpx.AsyncClient(**client_kwargs)
            return self._client

    async def aclose(self) -> None:
        """Close the pooled HTTP client; safe to call more than once."""

        async with self._client_lock:
            self._closed = True
            client, self._client = self._client, None
        if client is not None:
            await client.aclose()


def embedding_settings_from_env() -> dict[str, str] | None:
    # Environment first (real exports or shell-injected config file values);
    # the local provider-env.json is the fallback so the key never has to live
    # in the registry.
    file_settings = provider_env_file_settings()

    def pick(name: str) -> str:
        return os.environ.get(name, "") or file_settings.get(name, "")

    key = pick("SORA_EMBEDDING_API_KEY")
    base = pick("SORA_EMBEDDING_BASE_URL")
    model = pick("SORA_EMBEDDING_MODEL")
    if not key or not base or not model:
        return None
    return {"api_key": key, "base_url": base, "model": model}


def build_embedding(
    *, transport: httpx.AsyncBaseTransport | None = None
) -> EmbeddingClient:
    settings = embedding_settings_from_env()
    if settings is None:
        return DisabledEmbedding()
    return OpenAICompatibleEmbedding(settings, transport=transport)


async def close_embedding(client: EmbeddingClient | None) -> None:
    if client is not None:
        await client.aclose()
