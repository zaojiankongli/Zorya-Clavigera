"""Configured embedding client. Disabled unless the environment names a provider.

The key stays in the process environment. It is not written to SQLite, logs, or
trace payloads. Callers must still restrict vectors to an FTS selection.
"""

from __future__ import annotations

import os
from typing import Any, Protocol

import httpx


class EmbeddingClient(Protocol):
    async def embed(self, text_value: str) -> list[float] | None: ...

    async def embed_many(self, texts: list[str]) -> list[list[float] | None]:
        """Embed several texts. Implementations should use as few requests as
        possible: the OpenAI-compatible API accepts a list of inputs and returns
        one embedding per input, so one request can cover a whole batch."""
        ...


class DisabledEmbedding:
    async def embed(self, text_value: str) -> list[float] | None:
        del text_value
        return None

    async def embed_many(self, texts: list[str]) -> list[list[float] | None]:
        return [None for _ in texts]


# Providers cap how many inputs one request may carry. Staying well under the
# usual 2048 limit keeps a batch inside a single round trip without risking a
# rejection, and bounds how much work one failure can discard.
EMBED_BATCH_SIZE = 32


class OpenAICompatibleEmbedding:
    def __init__(
        self,
        settings: dict[str, str],
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._transport = transport

    async def embed(self, text_value: str) -> list[float] | None:
        vectors = await self.embed_many([text_value])
        return vectors[0] if vectors else None

    async def embed_many(self, texts: list[str]) -> list[list[float] | None]:
        """Embed a batch in one request. Missing/blank inputs yield None in place.

        The API returns one entry per input with an ``index`` field. Entries are
        placed back by that index rather than by list position, so a provider
        that reorders or omits a row cannot silently shift every later fact onto
        the wrong vector.
        """
        if not texts:
            return []
        blanks = [i for i, text_value in enumerate(texts) if not text_value.strip()]
        payload_texts = [t for t in texts if t.strip()]
        results: list[list[float] | None] = [None] * len(texts)
        if not payload_texts:
            return results
        url = self._settings["base_url"].rstrip("/") + "/embeddings"
        headers = {
            "Authorization": f"Bearer {self._settings['api_key']}",
            "Content-Type": "application/json",
        }
        payload = {"model": self._settings["model"], "input": payload_texts}
        client_kwargs: dict[str, Any] = {"timeout": 30.0}
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        async with httpx.AsyncClient(**client_kwargs) as client:
            response = await client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            body = response.json()
        rows = body.get("data") or []
        positions = [i for i, text_value in enumerate(texts) if text_value.strip()]
        for position, row in enumerate(rows):
            vector = row.get("embedding")
            if not isinstance(vector, list) or not vector:
                continue
            index = row.get("index")
            if isinstance(index, int) and 0 <= index < len(positions):
                slot = index
            else:
                slot = position
            if slot >= len(positions):
                continue
            results[positions[slot]] = [float(item) for item in vector]
        del blanks
        return results


def embedding_settings_from_env() -> dict[str, str] | None:
    key = os.environ.get("SORA_EMBEDDING_API_KEY", "")
    base = os.environ.get("SORA_EMBEDDING_BASE_URL", "")
    model = os.environ.get("SORA_EMBEDDING_MODEL", "")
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
