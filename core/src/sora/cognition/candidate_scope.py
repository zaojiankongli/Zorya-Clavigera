"""Explicit boundaries between primary retrieval and secondary vector reranking.

The first-stage retrieval route owns answerability and lexical policy. A vector
index may only reorder the bounded window handed to it; it is never allowed to
expand that window from the full cache. Keeping the scope as a value object
makes the boundary visible to runtime traces and leaves one seam for adding
other secondary rerankers later.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

VECTOR_RERANK_LIMIT = 5


@dataclass(frozen=True, slots=True)
class VectorCandidateHit:
    """One bounded vector-rerank result, suitable for trace serialization."""

    id: str
    rank: int
    score: float | None = None
    source_revision: int = 0

    def __post_init__(self) -> None:
        if not self.id:
            raise ValueError("vector candidate id cannot be empty")
        if self.rank < 1:
            raise ValueError("vector candidate rank must be positive")

    def as_trace(self) -> dict[str, object]:
        return {
            "id": self.id,
            "rank": self.rank,
            "score": self.score,
            "source_revision": self.source_revision,
        }


@dataclass(frozen=True, slots=True)
class VectorCandidateScope:
    """The bounded primary-candidate window visible to a vector reranker."""

    source: str
    candidate_ids: tuple[str, ...]
    limit: int
    input_count: int

    @classmethod
    def lexical_top_k(
        cls,
        candidate_ids: Iterable[str],
        *,
        limit: int = VECTOR_RERANK_LIMIT,
    ) -> VectorCandidateScope:
        """Create a stable, deduplicated lexical window.

        ``limit`` is intentionally capped by the current product contract.
        Future candidate sources can add another named constructor without
        allowing an accidental vector call to widen the current lexical lane.
        """

        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("vector candidate limit must be a positive integer")
        effective_limit = min(limit, VECTOR_RERANK_LIMIT)
        unique = tuple(
            dict.fromkeys(item for item in candidate_ids if isinstance(item, str) and item)
        )
        return cls(
            source="lexical_top_k",
            candidate_ids=unique[:effective_limit],
            limit=effective_limit,
            input_count=len(unique),
        )

    @classmethod
    def active_space(cls, *, limit: int = VECTOR_RERANK_LIMIT) -> VectorCandidateScope:
        """A scope with no lexical window: the reranker may read the whole space.

        This is the one constructor that lets a vector search contribute a fact the
        lexical route never saw. It exists because a paraphrase shares no characters
        with the stored sentence -- 「那个喝的东西」 can never be recalled from 咖啡 by
        FTS -- and a scope built from the lexical top-k would hand the reranker an
        empty window forever. Eligibility does not move here: the hits still pass
        the same answerability and predicate rules before they are returned.
        """

        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("vector candidate limit must be a positive integer")
        effective_limit = min(limit, VECTOR_RERANK_LIMIT)
        return cls(
            source="active_space",
            candidate_ids=(),
            limit=effective_limit,
            input_count=0,
        )

    def as_trace(self) -> dict[str, object]:
        """Return JSON-safe provenance for ``memory_retrieval_traces``."""

        return {
            "source": self.source,
            "limit": self.limit,
            "input_count": self.input_count,
            "candidate_ids": list(self.candidate_ids),
        }
