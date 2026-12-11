"""Typed, content-free query-intent seam for retrieval.

The intent object carries a bounded interpretation from lexical parsing or a
registered semantic prototype.  It never owns memory state and its trace
projection deliberately omits the user's raw query, vectors, and confidence
details beyond a coarse bucket.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from sora.cognition.object_scope import infer_object_scope
from sora.cognition.retrieval import (
    PredicatePrototype,
    align_prototype_with_query,
    query_object_hint,
    query_qualifier,
)
from sora.cognition.vocabulary import language_terms

QueryIntentSource = Literal["lexical", "semantic_prototype", "provider", "abstain"]
QueryIntentAnswerability = Literal["candidate", "unknown", "abstain"]
QueryIntentTimeScope = Literal["current", "earliest", "any"]

#: 时间线索。唯一声明在 vocabulary 模块的 language resources，这里只是派生视图。
_EARLIEST_TOKENS = language_terms("earliest_time")
_CURRENT_TOKENS = language_terms("current_time")


def _time_scope(query: str) -> QueryIntentTimeScope:
    if any(token in query for token in _EARLIEST_TOKENS):
        return "earliest"
    if any(token in query for token in _CURRENT_TOKENS):
        return "current"
    return "any"


def time_scope_of(query: str) -> QueryIntentTimeScope:
    """Public read of the temporal-scope tokens for intent builders.

    The decision-model intent path (ports/decision wiring in runs.py) builds a
    provider-sourced QueryIntent and must read time scope exactly the way the
    lexical and prototype constructors do -- one vocabulary, not two.
    """

    return _time_scope(query)


def _confidence_bucket(confidence: float | None) -> str:
    if confidence is None:
        return "none"
    if confidence < 0.6:
        return "low"
    if confidence < 0.8:
        return "medium"
    return "high"


@dataclass(frozen=True, slots=True)
class QueryIntent:
    """One bounded interpretation used by retrieval, not a memory record."""

    profile_id: str
    canonical_query: str | None
    predicate: str | None
    time_scope: QueryIntentTimeScope
    answerability: QueryIntentAnswerability
    confidence: float | None
    source: QueryIntentSource
    object_hint: str | None = None
    object_scope: str | None = None
    qualifier: str | None = None

    def __post_init__(self) -> None:
        if not self.profile_id.strip():
            raise ValueError("query intent profile id must be non-empty")
        if self.canonical_query is not None and not self.canonical_query.strip():
            raise ValueError("query intent canonical query must be non-empty when present")
        if self.predicate is not None and not self.predicate.strip():
            raise ValueError("query intent predicate must be non-empty when present")
        if self.object_hint is not None and not self.object_hint.strip():
            raise ValueError("query intent object hint must be non-empty when present")
        if self.object_scope is not None and not self.object_scope.strip():
            raise ValueError("query intent object scope must be non-empty when present")
        if self.qualifier is not None and not self.qualifier.strip():
            raise ValueError("query intent qualifier must be non-empty when present")
        if self.time_scope not in {"current", "earliest", "any"}:
            raise ValueError(f"unknown query intent time scope: {self.time_scope}")
        if self.answerability not in {"candidate", "unknown", "abstain"}:
            raise ValueError(f"unknown query intent answerability: {self.answerability}")
        if self.source not in {"lexical", "semantic_prototype", "provider", "abstain"}:
            raise ValueError(f"unknown query intent source: {self.source}")
        if self.confidence is not None and not 0.0 <= self.confidence <= 1.0:
            raise ValueError("query intent confidence must be between 0 and 1")
        if self.answerability == "candidate" and self.predicate is None:
            raise ValueError("candidate query intent requires a predicate")
        if self.object_scope is not None and self.predicate is None:
            raise ValueError("object-scoped query intent requires a predicate")
        if self.answerability == "abstain" and self.predicate is not None:
            raise ValueError("abstain query intent cannot carry a predicate")

    @classmethod
    def lexical(cls, query: str) -> QueryIntent:
        """Represent a lexical path before a registered semantic rewrite."""

        del query  # Raw text never enters this typed/content-free object.
        return cls(
            profile_id="lexical",
            canonical_query=None,
            predicate=None,
            time_scope="any",
            answerability="unknown",
            confidence=None,
            source="lexical",
        )

    @classmethod
    def safety_abstain(cls, profile_id: str) -> QueryIntent:
        """Represent a hard safety refusal without carrying raw query text."""

        return cls(
            profile_id=profile_id,
            canonical_query=None,
            predicate=None,
            time_scope="any",
            answerability="abstain",
            confidence=None,
            source="abstain",
        )

    @classmethod
    def from_prototype(
        cls,
        query: str,
        prototype: PredicatePrototype,
        *,
        confidence: float | None = None,
    ) -> QueryIntent:
        aligned = align_prototype_with_query(query, prototype)
        if aligned is None:
            return cls(
                profile_id="abstain",
                canonical_query=None,
                predicate=None,
                time_scope=_time_scope(query),
                answerability="abstain",
            confidence=confidence,
            source="abstain",
        )
        if aligned.unrecorded or aligned.predicate is None:
            return cls(
                profile_id=aligned.id,
                canonical_query=aligned.canonical_query,
                predicate=None,
                time_scope=_time_scope(query),
                answerability="abstain",
                confidence=confidence,
                source="semantic_prototype",
            )
        return cls(
            profile_id=aligned.id,
            canonical_query=aligned.canonical_query,
            predicate=aligned.predicate,
            time_scope=_time_scope(query),
            answerability="candidate",
            confidence=confidence,
            source="semantic_prototype",
            object_hint=query_object_hint(query),
            object_scope=(
                aligned.object_scope
                or infer_object_scope(query, aligned.predicate)
            ),
            qualifier=query_qualifier(query),
        )

    def as_trace(self) -> dict[str, object]:
        """Return only stable metadata safe for retrieval diagnostics."""

        trace = {
            "profile_id": self.profile_id,
            "source": self.source,
            "answerability": self.answerability,
            "time_scope": self.time_scope,
            "confidence_bucket": _confidence_bucket(self.confidence),
        }
        if self.object_scope is not None:
            trace["object_scope"] = self.object_scope
        return trace


    def retrieval_query(self) -> str | None:
        """Return a canonical query that preserves typed temporal scope.

        The canonical prototype text is intentionally stable for matching, but
        retrieval still needs the user's current/earliest policy. This method
        adds only an allow-listed temporal marker; it never reintroduces the
        raw query or arbitrary provider text.
        """

        if self.canonical_query is None or self.answerability != "candidate":
            return None
        if self.time_scope == "earliest" and not any(
            token in self.canonical_query for token in _EARLIEST_TOKENS
        ):
            return f"最早{self.canonical_query}"
        if self.time_scope == "current" and not any(
            token in self.canonical_query for token in _CURRENT_TOKENS
        ):
            return f"现在{self.canonical_query}"
        return self.canonical_query
