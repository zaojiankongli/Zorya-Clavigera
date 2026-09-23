"""Bounded lexical retrieval, with a small set of explicit Chinese user-fact cues.

Lexical routes are not open-domain NLU. Each route reads at most 64 candidates;
queries over 512 characters abstain, and FTS considers at most 64 literal terms.
Specific user-fact questions require the complete stated object to match.

A configured embedding may classify a paraphrase against a closed set of
predicate prototypes, then reuse these lexical routes via ``interpreted_as``.
That is still a bounded rewrite, not open-domain acceptance.
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

if TYPE_CHECKING:
    from sora.cognition.store import Assertion


class QueryFact(Protocol):
    id: str
    subject: str
    predicate: str
    object: str
    status: str
    created_at: str


_MAX_QUERY_CHARS = 512
_MAX_TERMS = 64
_ROUTE_LIMIT = 64
_WORDS = re.compile(r"[^\W_]+")
_CJK_SPACES = re.compile(r"(?<=[\u4e00-\u9fff])\s+|\s+(?=[\u4e00-\u9fff])")
_PREFIX = re.compile(r"^(?:你(?:还)?(?:记得|知道)|请告诉我|请问|你能告诉我|能告诉我|还记得)")
_SUFFIX = re.compile(r"[吗呢呀啊]+$")
_USER_CUES = (
    (re.compile(r"我(?:叫什么(?:名字)?|的名字(?:是什么|叫什么))"), "name"),
    (re.compile(r"我(?:住在?(?:哪里|哪儿|什么地方)|的住址是什么)"), "lives_in"),
    (re.compile(r"我(?:喜欢(?:什么|哪些东西)|有什么爱好|的爱好是什么)"), "likes"),
)
_SPECIFIC_FACT = re.compile(r"(我|你)(不喜欢|讨厌|很喜欢|喜欢|住在|住|叫)(.+)")
_PREDICATES = {
    "不喜欢": "dislikes",
    "讨厌": "dislikes",
    "很喜欢": "likes",
    "喜欢": "likes",
    "住在": "lives_in",
    "住": "lives_in",
    "叫": "name",
}
_INTERROGATIVE = re.compile(r"什么|哪里|哪儿|哪种|哪些|多少|是谁|叫什么")
# Attribute questions, not a phrase list. A bare verb plus a concrete object
# ("喜欢什么颜色") stays on the exact-object path and can abstain.
_ATTRIBUTE_QUESTIONS = (
    (re.compile(r"怎么称呼|的名字|姓名"), "name"),
    (re.compile(r"不喜欢的东西|讨厌的东西"), "dislikes"),
    (re.compile(r"喜欢的东西|的爱好|有什么爱好|的口味|的偏好|的兴趣"), "likes"),
    (re.compile(r"住在哪|住哪|落脚在哪|落脚|的住址"), "lives_in"),
)
_SPLIT_QUESTION = re.compile(r"[，,]|还是|或者")
_REFERENCE = re.compile(r"这个人|那位|他|她")
_TIME_ORDER = re.compile(
    r"最早|以前|之前|从前|当初|当年|过去|原先|曾经|后来|现在|最新"
)
_EARLIEST_TOKENS = ("最早", "以前", "之前", "从前", "当初", "当年", "过去", "原先", "曾经")
_FOCUS_AFTER = re.compile(r"(?:什么|啥|哪个|哪样)([\u4e00-\u9fff]+)")
_FOCUS_BEFORE = re.compile(r"([\u4e00-\u9fff]{1,6})(?:什么|啥)$")
_GENERIC_SUBJECTS = {"user", "self", "world", "relation"}
_PREDICATE_EMBED = {
    "name": "称呼或名字",
    "likes": "喜欢的东西",
    "dislikes": "不喜欢的东西",
    "lives_in": "住址或落脚地",
    "name_avoid": "不要称呼的名字",
}
_UNRECORDED_EMBED = (
    (re.compile(r"颜色"), "颜色"),
    (re.compile(r"年龄|几岁|多大|岁数"), "年龄"),
)
EMBED_TEXT_VERSION = "status-predicate-v3"
VECTOR_ABSTAIN_MIN_COSINE = 0.78
PROTOTYPE_REWRITE_MIN_COSINE = 0.5
PROTOTYPE_REWRITE_MARGIN = 0.04
_COLUMNS = """
    a.id, a.subject, a.predicate, a.object, a.confidence, a.status,
    a.source_evidence_id, a.created_at, a.updated_at
"""
_HISTORICAL = "a.status IN ('active', 'superseded')"
_ANSWERABLE = """
    a.status = 'active'
    AND NOT EXISTS (
        SELECT 1 FROM memory_tombstones t
        WHERE (t.target_type = 'assertion' AND t.target_id = a.id)
           OR (t.target_type = 'assertion_key'
               AND t.target_id = a.subject || ':' || a.predicate
               AND NOT EXISTS (
                   SELECT 1 FROM evidence_events newer
                   WHERE newer.id IN (
                       SELECT a.source_evidence_id
                       UNION ALL
                       SELECT s.evidence_id FROM assertion_sources s
                       WHERE s.assertion_id = a.id AND s.relation = 'supports'
                   )
                     AND newer.recorded_at > t.created_at
                     AND NOT EXISTS (
                         SELECT 1 FROM memory_tombstones et
                         WHERE et.target_type IN ('evidence', 'evidence_event')
                           AND et.target_id = newer.id
                     )
               ))
           OR (t.target_type IN ('evidence', 'evidence_event')
               AND t.target_id = a.source_evidence_id)
    )
    AND (a.source_evidence_id IS NULL OR EXISTS (
        SELECT 1 FROM evidence_events e WHERE e.id = a.source_evidence_id
    ))
"""
_SCOPE = """
    AND (:subject IS NULL OR (a.subject = :subject AND a.predicate = :predicate))
"""


@dataclass(frozen=True, slots=True)
class PredicatePrototype:
    id: str
    canonical_query: str
    predicate: str | None
    unrecorded: bool = False
    exemplars: tuple[str, ...] = ()

    @property
    def embed_texts(self) -> tuple[str, ...]:
        texts: list[str] = []
        for item in (self.canonical_query, *self.exemplars):
            if item not in texts:
                texts.append(item)
        return tuple(texts)


PREDICATE_PROTOTYPES = (
    PredicatePrototype("name-now", "现在怎么称呼", "name"),
    PredicatePrototype("name-earliest", "最早怎么称呼", "name"),
    PredicatePrototype(
        "likes-now",
        "喜欢的东西是什么",
        "likes",
        exemplars=("平常爱吃什么", "喜欢吃什么", "平常喝什么"),
    ),
    PredicatePrototype(
        "dislikes-now",
        "不喜欢的东西是什么",
        "dislikes",
        exemplars=("不爱吃什么", "讨厌吃什么"),
    ),
    PredicatePrototype("lives-in", "落脚在哪", "lives_in"),
    PredicatePrototype("color", "喜欢什么颜色", None, True),
    PredicatePrototype("age", "今年几岁", None, True),
    PredicatePrototype("job", "做什么工作", None, True),
    PredicatePrototype(
        "pet",
        "养了什么",
        None,
        True,
        exemplars=("家里养什么", "养了什么宠物"),
    ),
    PredicatePrototype(
        "season",
        "喜欢什么季节",
        None,
        True,
        exemplars=("爱什么季节",),
    ),
)


@dataclass(frozen=True, slots=True)
class _Query:
    anchor: str
    subject: str | None = None
    predicate: str | None = None
    predicate_only: bool = False


@dataclass(frozen=True, slots=True)
class _TimeScope:
    """Time-word decisions for one query, computed once per retrieval.

    ``ordered`` means the query names a point in time, ``earliest`` means it asks
    for the oldest one. Both used to be recomputed for every candidate row.
    """

    ordered: bool = False
    earliest: bool = False


def _time_scope(query: str) -> _TimeScope:
    if not _TIME_ORDER.search(query):
        return _TimeScope()
    return _TimeScope(ordered=True, earliest=any(token in query for token in _EARLIEST_TOKENS))


@dataclass(slots=True)
class _Candidate:
    assertion: Assertion
    routes: set[str] = field(default_factory=set)
    fts_rank: float | None = None
    scores: dict[str, float] = field(default_factory=dict)
    eligible: bool = False

    @property
    def score(self) -> float:
        return sum(self.scores.values()) if self.eligible else 0.0


def _normalize(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    value = " ".join(_WORDS.findall(value))
    return _CJK_SPACES.sub("", value)


def _parse_query(query: str) -> _Query:
    anchor = _normalize(query)
    for _ in range(2):
        anchor = _PREFIX.sub("", anchor, count=1)
    anchor = _SUFFIX.sub("", anchor)
    for pattern, predicate in _USER_CUES:
        if pattern.fullmatch(anchor):
            return _Query("", "user", predicate, predicate_only=True)
    if _SPLIT_QUESTION.search(anchor) is None:
        for pattern, predicate in _ATTRIBUTE_QUESTIONS:
            if pattern.search(anchor):
                return _Query("", "user", predicate, predicate_only=True)
    match = _SPECIFIC_FACT.fullmatch(anchor)
    if match:
        person, verb, target = match.groups()
        # A category question is not evidence that an arbitrary preference answers it.
        if _INTERROGATIVE.search(target):
            target = ""
        return _Query(target, "user" if person == "我" else "self", _PREDICATES[verb])
    return _Query(anchor)


def _contains_phrase(value: str, phrase: str) -> bool:
    if not phrase:
        return False
    if value == phrase:
        return True
    if len(phrase) == 1 and "\u4e00" <= phrase <= "\u9fff":
        return False
    left = r"(?<!\w)" if not "\u4e00" <= phrase[0] <= "\u9fff" else ""
    right = r"(?!\w)" if not "\u4e00" <= phrase[-1] <= "\u9fff" else ""
    return re.search(left + re.escape(phrase) + right, value) is not None


def _attribute_query(query: str) -> bool:
    anchor = _normalize(query)
    return any(pattern.search(anchor) for pattern, _predicate in _ATTRIBUTE_QUESTIONS)


def _trace_purpose(query: str, parsed: _Query, selected: list[Assertion]) -> str:
    if not selected:
        return "answer"
    if _TIME_ORDER.search(query):
        return "temporal"
    if any(item.status == "superseded" for item in selected):
        return "conflict"
    if _REFERENCE.search(query) and ("称呼" in query or "名字" in query):
        return "reference"
    if parsed.predicate_only and _attribute_query(query):
        return "rewrite"
    if selected and all(item.source_evidence_id for item in selected):
        return "repair"
    return "answer"


def _filter_reason(candidate: _Candidate, query: _Query) -> str:
    assertion = candidate.assertion
    if query.subject is not None and (
        assertion.subject != query.subject or assertion.predicate != query.predicate
    ):
        return "subject_or_predicate_mismatch"
    if query.subject is not None and not query.predicate_only:
        return "object_not_exact"
    return "no_literal_match"


def _earliest_query(query: str) -> bool:
    return bool(_TIME_ORDER.search(query)) and any(
        token in query for token in _EARLIEST_TOKENS
    )


def _query_category_focus(query: str) -> str:
    """Noun after 什么/啥, or the short run before a trailing 什么/啥.

    A closed prototype cannot answer a category it never names. This is not a
    per-phrase regex: 歌 and 外号 are rejected because they are absent from the
    prototype texts, not because those sentences are listed.
    """
    stripped = query.strip()
    after = _FOCUS_AFTER.search(stripped)
    if after:
        return after.group(1)
    before = _FOCUS_BEFORE.search(stripped)
    if before:
        return before.group(1)
    return ""


def _prototype_covers_focus(proto: PredicatePrototype, focus: str) -> bool:
    if not focus:
        return True
    blob = "".join(proto.embed_texts)
    return any("\u4e00" <= char <= "\u9fff" and char in blob for char in focus)


def _fact_matches_parsed(parsed: _Query, time_scope: _TimeScope, fact: QueryFact) -> bool:
    """Decide whether one fact may answer an already-parsed query.

    ``time_scope`` carries the two time-word decisions made once per retrieval
    instead of once per candidate row.
    """
    status = fact.status
    if time_scope.earliest:
        if status not in {"active", "superseded"}:
            return False
    elif status != "active":
        return False
    subject = fact.subject
    predicate = fact.predicate
    obj = _normalize(fact.object)
    subj = _normalize(subject)
    scoped = parsed.subject is None or (
        subject == parsed.subject and predicate == parsed.predicate
    )
    object_exact = bool(parsed.anchor) and obj == parsed.anchor
    subject_exact = (
        bool(parsed.anchor) and subj == parsed.anchor and subject not in _GENERIC_SUBJECTS
    )
    lexical = _contains_phrase(obj, parsed.anchor) or (
        subject not in _GENERIC_SUBJECTS and _contains_phrase(subj, parsed.anchor)
    )
    if parsed.predicate_only:
        return scoped
    if parsed.subject is not None:
        return scoped and object_exact
    return object_exact or subject_exact or lexical


def facts_for_query[T: QueryFact](query: str, facts: list[T]) -> list[T]:
    """Keep facts that may answer the query. Time words pick one row; else abstain.

    Cosine similarity is not consulted. Superseded facts answer only earliest /
    previous questions. A color or address question cannot be filled by a nearby
    like or name. Empty means refuse to invent.
    """
    if not query.strip() or len(query) > _MAX_QUERY_CHARS:
        return []
    parsed = _parse_query(query)
    time_scope = _time_scope(query)
    matched = [fact for fact in facts if _fact_matches_parsed(parsed, time_scope, fact)]
    if time_scope.ordered and matched:
        matched = sorted(matched, key=lambda item: (item.created_at, item.id))
        return list(matched[:1] if time_scope.earliest else matched[-1:])
    return matched


def encode_fact_for_embedding(fact: QueryFact) -> str:
    """Turn a stored fact into embedding text. Status and predicate stay in the string.

    Shared boilerplate and version strings are omitted so cosine is not inflated
    by identical suffixes. Negated words are omitted: embeddings treat
    “不是颜色” as a color match. Address facts do not share time tokens with
    names.
    """
    pred = _PREDICATE_EMBED.get(fact.predicate, fact.predicate)
    bits: list[str] = [pred, fact.object]
    if fact.status == "superseded":
        bits.extend(["时效最早", "历史"])
        if fact.predicate == "name":
            bits.append("历史称呼")
        elif fact.predicate == "likes":
            bits.append("历史喜欢")
    elif fact.status == "active":
        if fact.predicate == "lives_in":
            bits.extend(["落脚地", "住址"])
        else:
            bits.extend(["时效现在", "当前"])
            if fact.predicate == "name":
                bits.append("当前称呼")
            elif fact.predicate == "likes":
                bits.append("当前喜欢")
            elif fact.predicate == "dislikes":
                bits.append("当前不喜欢")
    return "passage: " + "。".join(bits) + "。"


def encode_query_for_embedding(query: str) -> str:
    """Turn a user question into embedding text with disjoint time and attribute tokens."""
    stripped = query.strip()
    parsed = _parse_query(stripped)
    bits: list[str] = []
    if parsed.predicate:
        pred = _PREDICATE_EMBED.get(parsed.predicate, parsed.predicate)
        bits.append(pred)
        if parsed.predicate == "lives_in":
            bits.extend(["落脚地", "住址"])
        elif _earliest_query(stripped):
            bits.extend(["时效最早", "历史"])
            if parsed.predicate == "name":
                bits.append("历史称呼")
        else:
            bits.extend(["时效现在", "当前"])
            if parsed.predicate == "name":
                bits.append("当前称呼")
            elif parsed.predicate == "likes":
                bits.append("当前喜欢")
            elif parsed.predicate == "dislikes":
                bits.append("当前不喜欢")
    else:
        for pattern, label in _UNRECORDED_EMBED:
            if pattern.search(stripped):
                bits.append(label)
                break
        else:
            bits.append(stripped)
            if _earliest_query(stripped):
                bits.extend(["时效最早", "历史"])
            else:
                bits.extend(["时效现在", "当前"])
    return "query: " + "。".join(bits) + "。"


def _embed_cosine(left: list[float], right: list[float]) -> float:
    if not left or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return dot / (left_norm * right_norm)


def nearest_or_abstain(
    query_vector: list[float],
    vectors: dict[str, list[float]],
    *,
    min_cosine: float = VECTOR_ABSTAIN_MIN_COSINE,
) -> tuple[str, float]:
    """Unrestricted nearest neighbor. Below ``min_cosine`` means refuse to invent.

    Policy-gated fusion does not use this. Cosine still cannot decide eligibility
    when a nearer wrong fact is above the floor.
    """
    if not vectors:
        return "abstain", 0.0
    ranked = sorted(
        ((_embed_cosine(query_vector, vector), label) for label, vector in vectors.items()),
        reverse=True,
    )
    score, label = ranked[0]
    if score < min_cosine:
        return "abstain", score
    return label, score


def query_needs_semantic_rewrite(query: str) -> bool:
    """True when lexical parse found no predicate. Rewrite is then prototype cosine.

    Color and age already abstain as unrecorded attributes. Those stay lexical
    so an empty selection does not call a provider.
    """
    if not query.strip() or len(query) > _MAX_QUERY_CHARS:
        return False
    if _parse_query(query).predicate is not None:
        return False
    return not any(pattern.search(query) for pattern, _label in _UNRECORDED_EMBED)


def _as_prototype_vectors(encoded: object) -> list[list[float]]:
    if not isinstance(encoded, (list, tuple)) or not encoded:
        return []
    first = encoded[0]
    if isinstance(first, (int, float)):
        return [[float(item) for item in encoded]]
    return [[float(item) for item in vector] for vector in encoded if vector]


def _prototype_cosine(query_vector: list[float], encoded: object) -> float:
    vectors = _as_prototype_vectors(encoded)
    if not vectors:
        return 0.0
    return max(_embed_cosine(query_vector, vector) for vector in vectors)


def match_query_prototype(
    query_vector: list[float],
    prototype_vectors: dict[str, list[float] | list[list[float]]],
    *,
    query: str = "",
    min_cosine: float = PROTOTYPE_REWRITE_MIN_COSINE,
    margin: float = PROTOTYPE_REWRITE_MARGIN,
) -> PredicatePrototype | None:
    """Nearest bounded prototype. Tied or weak scores do not rewrite.

    Each prototype may have several exemplar vectors; the best cosine wins.
    A 什么-category in the query must share a character with that prototype's
    texts, so 听什么歌 cannot become a like. This classifies a paraphrase into
    the closed predicate set. It is not open-domain NLU and does not add a
    regex per phrase.
    """
    if not query_vector or not prototype_vectors:
        return None
    focus = _query_category_focus(query)
    ranked = sorted(
        (
            (_prototype_cosine(query_vector, vector), proto_id)
            for proto_id, vector in prototype_vectors.items()
        ),
        reverse=True,
    )
    covered: list[tuple[float, str]] = []
    for score, proto_id in ranked:
        proto = next((item for item in PREDICATE_PROTOTYPES if item.id == proto_id), None)
        if proto is not None and _prototype_covers_focus(proto, focus):
            covered.append((score, proto_id))
    if not covered:
        return None
    score, proto_id = covered[0]
    if score < min_cosine:
        return None
    if len(covered) > 1 and score - covered[1][0] < margin:
        return None
    return next((item for item in PREDICATE_PROTOTYPES if item.id == proto_id), None)


def align_prototype_with_query(
    query: str, proto: PredicatePrototype | None
) -> PredicatePrototype | None:
    """Keep cosine from overriding time words already in the query policy.

    A name paraphrase with 最早/以前/之前/从前 cannot land on the current-name
    prototype. Cosine still cannot invent a like from an unrecorded job.
    """
    if proto is None or proto.predicate != "name":
        return proto
    target = "name-earliest" if _earliest_query(query) else "name-now"
    if proto.id == target:
        return proto
    return next(item for item in PREDICATE_PROTOTYPES if item.id == target)


def _rank(
    candidate: _Candidate,
    query: _Query,
    terms: set[str],
    field_terms: set[str],
    time_scope: _TimeScope,
) -> None:
    """Score one candidate against an already-parsed query.

    The query is normalized and its time-word scope computed once per retrieval
    rather than once per candidate. ``_fact_matches`` is passed those parsed
    values instead of re-parsing the raw text for every row.
    """
    assertion = candidate.assertion
    obj, subject = _normalize(assertion.object), _normalize(assertion.subject)
    scoped = query.subject is None or (
        assertion.subject == query.subject and assertion.predicate == query.predicate
    )
    object_exact = bool(query.anchor) and obj == query.anchor
    subject_exact = (
        bool(query.anchor) and subject == query.anchor and subject not in _GENERIC_SUBJECTS
    )
    candidate.eligible = _fact_matches_parsed(query, time_scope, assertion)
    candidate.scores = {
        "entity_exact": 100.0 if object_exact else 70.0 if subject_exact else 0.0,
        "lexical": round(20.0 * len(terms & field_terms) / max(1, len(terms)), 6),
        "user_predicate": 100.0 if query.predicate_only and scoped else 0.0,
    }


async def retrieve_assertions(
    engine: AsyncEngine,
    query: str,
    limit: int = 8,
    *,
    interpreted_as: str | None = None,
) -> tuple[list[Assertion], str | None]:
    """Retrieve answer candidates and persist their routes, scores and final IDs.

    Null evidence references are allowed by the assertion schema; missing or
    tombstoned referenced evidence is excluded. Ties use confidence, then ID.
    Exact entities here mean literal subject/object values, not entity inference.
    Legacy key tombstones block old evidence, but permit newer accepted support.
    ``interpreted_as`` is a canonical attribute question chosen by prototype
    rewrite. Time, contradiction, and abstain still run on that canonical text.

    Returns the selected assertions and the id of the trace row just written, so
    a caller can annotate that exact row without re-reading the newest one.
    """
    from sora.cognition.store import PREPROCESS_VERSION, Assertion, preprocess_chinese

    if not query.strip():
        return [], None
    try:
        bounded_limit = max(1, min(50, int(limit)))
    except (TypeError, ValueError, OverflowError):
        bounded_limit = 8
    if len(query) > _MAX_QUERY_CHARS:
        parsed = _Query("")
        policy_text = query
    else:
        policy_text = (interpreted_as or query).strip() or query
        if interpreted_as and any(
            item.unrecorded and item.canonical_query == interpreted_as.strip()
            for item in PREDICATE_PROTOTYPES
        ):
            parsed = _Query("")
        else:
            parsed = _parse_query(policy_text)
    terms = list(
        dict.fromkeys(
            _WORDS.findall(preprocess_chinese(parsed.anchor, version=PREPROCESS_VERSION))
        )
    )[:_MAX_TERMS]
    time_scope = _time_scope(policy_text)
    candidates: dict[str, _Candidate] = {}

    async with engine.begin() as conn:
        # Serialize candidate reads and trace writes with the forget transaction.
        await conn.execute(text("UPDATE memory_context_state SET revision=revision WHERE id=1"))
        routes: list[tuple[str, str, dict[str, object]]] = []
        if parsed.anchor:
            routes.append(
                (
                    "entity_exact",
                    f"""
                    SELECT {_COLUMNS} FROM assertions a
                    WHERE {_ANSWERABLE} {_SCOPE}
                      AND (lower(a.object) = :anchor OR lower(a.subject) = :anchor)
                    ORDER BY CASE WHEN lower(a.object) = :anchor THEN 0 ELSE 1 END,
                             a.confidence DESC, a.id ASC
                    LIMIT :lim
                    """,
                    {
                        "anchor": parsed.anchor,
                        "subject": parsed.subject,
                        "predicate": parsed.predicate,
                        "lim": _ROUTE_LIMIT,
                    },
                )
            )
        if terms:
            # Only our OR operators are syntax. Every user token is an FTS literal.
            literal_query = " OR ".join('"' + term.replace('"', '""') + '"' for term in terms)
            routes.append(
                (
                    "fts_literal",
                    f"""
                    SELECT {_COLUMNS}, bm25(assertion_search) AS fts_rank
                    FROM assertion_search s JOIN assertions a ON a.id = s.assertion_id
                    WHERE assertion_search MATCH :q AND {_ANSWERABLE} {_SCOPE}
                    ORDER BY fts_rank ASC, a.id ASC
                    LIMIT :lim
                    """,
                    {
                        "q": literal_query,
                        "subject": parsed.subject,
                        "predicate": parsed.predicate,
                        "lim": _ROUTE_LIMIT,
                    },
                )
            )
        if parsed.predicate_only:
            status_filter = _HISTORICAL if _TIME_ORDER.search(policy_text) else _ANSWERABLE
            routes.append(
                (
                    "user_predicate",
                    f"""
                    SELECT {_COLUMNS} FROM assertions a
                    WHERE {status_filter} AND a.subject = 'user' AND a.predicate = :predicate
                    ORDER BY a.updated_at ASC, a.id ASC
                    LIMIT :lim
                    """,
                    {"predicate": parsed.predicate, "lim": _ROUTE_LIMIT},
                )
            )
        for route, statement, params in routes:
            rows = (await conn.execute(text(statement), params)).mappings().all()
            for row in rows:
                values = dict(row)
                fts_rank = values.pop("fts_rank", None)
                candidate = candidates.get(row["id"])
                if candidate is None:
                    values["confidence"] = float(values["confidence"])
                    candidate = candidates[row["id"]] = _Candidate(Assertion(**values))
                candidate.routes.add(route)
                if fts_rank is not None:
                    candidate.fts_rank = float(fts_rank)

        query_terms = set(terms)
        # Tokenize subject+object as one string, not as two. The concatenation is
        # not the union of the parts: _normalize drops the separator space when it
        # sits next to a CJK character, so "user 项目" tokenizes to "user项"+"目",
        # while the parts separately give "user"+"项"+"目". Caching by the
        # concatenation was measured 8% slower for a user whose facts have
        # distinct objects, so it is deliberately not cached.
        for candidate in candidates.values():
            assertion = candidate.assertion
            field_terms = set(
                _WORDS.findall(
                    preprocess_chinese(
                        _normalize(assertion.subject + " " + assertion.object),
                        version=PREPROCESS_VERSION,
                    )
                )
            )
            _rank(candidate, parsed, query_terms, field_terms, time_scope)
        ranked = sorted(
            candidates.values(),
            key=lambda c: (-c.score, -c.assertion.confidence, c.assertion.id),
        )
        eligible = [c.assertion for c in ranked if c.eligible]
        selected = facts_for_query(policy_text, eligible)[:bounded_limit]
        purpose = _trace_purpose(policy_text, parsed, selected)
        trace = [
            {
                "id": c.assertion.id,
                "source_evidence_id": c.assertion.source_evidence_id,
                "routes": sorted(c.routes),
                "fts_rank": c.fts_rank,
                "scores": c.scores,
                "score": c.score,
                "eligible": c.eligible,
                "filter_reason": None if c.eligible else _filter_reason(c, parsed),
                "candidate_kind": "time" if _TIME_ORDER.search(policy_text) else "fact",
            }
            for c in ranked
        ]
        trace_id = str(uuid.uuid4())
        await conn.execute(
            text(
                """
                INSERT INTO memory_retrieval_traces
                    (id, query, purpose, candidates_json, selected_json, created_at)
                VALUES (:id, :query, :purpose, :candidates, :selected, :created_at)
                """
            ),
            {
                "id": trace_id,
                "purpose": purpose,
                "query": query[:_MAX_QUERY_CHARS],
                "candidates": json.dumps(trace, ensure_ascii=False),
                "selected": json.dumps([a.id for a in selected]),
                "created_at": datetime.now(UTC).isoformat(),
            },
        )
    # The runtime merges its context-candidate block into the trace this call
    # just wrote. Returning the id keeps that merge targeted instead of making
    # the caller re-discover "the newest trace" with an extra read-modify-write.
    return selected, trace_id
