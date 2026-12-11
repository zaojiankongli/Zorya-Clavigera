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
from typing import TYPE_CHECKING, Literal, Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.interpretation import (
    EllipticalObjectInterpreter,
    ExplicitObject,
    FocusCategoryInterpreter,
    Interpretation,
    InterpreterRegistry,
    PredicateLexicon,
    PredicateLexiconInterpreter,
    PredicatePrototypeSpec,
    SafetyGateInterpreter,
    strip_function_words,
)
from sora.cognition.object_scope import (
    infer_object_scope,
    is_object_scope_complete,
    matches_object_scope,
    query_granularity,
)
from sora.cognition.prefetch import (
    DEFAULT_PREFETCH_REGISTRY,
    EVALUATION_PREFETCH_REGISTRY,
    SALIENCE_AWARE_PREFETCH_POLICY,
    CandidatePrefetchPolicy,
    CandidatePrefetchRegistry,
    CandidateRoute,
    render_prefetch_order,
)
from sora.cognition.query_safety import classify_query_safety
from sora.cognition.ranking import (
    DEFAULT_RANKING_SIGNALS,
    RankingSignal,
    validate_ranking_signals,
)
from sora.cognition.vocabulary import (
    PREDICATES,
    UNRECORDED_PROTOTYPES,
    language_terms,
)
from sora.vector_math import cosine_similarity

if TYPE_CHECKING:
    from sora.cognition.store import Assertion

RetrievalTraceMode = Literal["persist", "ephemeral"]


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
#: 整句问句线索。唯一声明在 vocabulary 的 ``user_question_patterns``。
_USER_CUES = tuple(
    (re.compile(pattern), spec.id)
    for spec in PREDICATES
    for pattern in spec.user_question_patterns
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
# 吃/喝 + 点/些 + 什么/啥 is the bounded qualifier grammar. The lookahead
# keeps a real category (吃什么颜色的东西) out of the bare-slot promotion.
_QUALIFIER = re.compile(r"(?P<qualifier>吃|喝)(?:点|些)?(?:什么|啥)(?![\u4e00-\u9fff])")
# Attribute questions, not a phrase list. A bare verb plus a concrete object
# ("喜欢什么颜色") stays on the exact-object path and can abstain.
#: 属性问句。唯一声明在 vocabulary 的 ``question_patterns``。
#: 长模式先试："不喜欢的东西" 必须排在 "喜欢的东西" 之前，否则否定被正面的那条吃掉。
_ATTRIBUTE_QUESTIONS = tuple(
    (re.compile(pattern), spec.id)
    for pattern, spec in sorted(
        (
            (pattern, spec)
            for spec in PREDICATES
            for pattern in spec.question_patterns
        ),
        key=lambda item: len(item[0]),
        reverse=True,
    )
)
_SCOPED_ATTRIBUTE_QUESTIONS = (
    (re.compile(r"喜欢什么颜色"), "likes", "color"),
)
_SPLIT_QUESTION = re.compile(r"[，,]|还是|或者")
_REFERENCE = re.compile(r"这个人|那位|他|她")
_TIME_ORDER = re.compile(
    r"最早|以前|之前|从前|当初|当年|过去|原先|曾经|后来|现在|最新"
)
#: 时间线索。唯一声明在 vocabulary 模块的 language resources，这里只是派生视图。
_EARLIEST_TOKENS = language_terms("earliest_time")
_FOCUS_AFTER = re.compile(r"(?:什么|啥|哪些|哪个|哪样)([\u4e00-\u9fff]+)")
_FOCUS_BEFORE = re.compile(r"([\u4e00-\u9fff]{1,12})(?:什么|啥)$")
_COLLOQUIAL_FOCUS = re.compile(
    r"(?P<prefix>怕|爱喝|吃)(?P<object>[\u4e00-\u9fff]{1,12})(?:不|吗)$"
)
_EXPLICIT_OBJECT = re.compile(
    r"对(?P<object>[^，。！？?吗呢呀啊]{1,24}?)(?:的(?:态度|看法|反应)|敏感)"
)
# "对X是什么态度" names the object and the attitude word in the opposite order
# from _EXPLICIT_OBJECT. Both are grammar, not phrase lists; keeping them apart
# preserves the object instead of answering with every attitude fact on record.
_EXPLICIT_OBJECT_ALT = re.compile(
    r"对(?P<object>[^，。！？?吗呢呀啊]{1,24}?)是什么(?:态度|看法|反应)"
)
_OBJECT_SUFFIXES = ("的地方", "环境", "地方", "事物", "东西")
_GENERIC_SUBJECTS = {"user", "self", "world", "relation"}
_FOCUS_CONTEXT_WORDS = re.compile(
    r"这个人|那位|平常|平时|通常|她|他|我|你|比较|很|最爱|方面|来着|会让"
)
_FOCUS_CONTENT = re.compile(r"[\u4e00-\u9fff]")
#: 谓词中文标签。唯一声明在 vocabulary 模块，这里只是派生视图。
_PREDICATE_EMBED: dict[str, str] = {spec.id: spec.label for spec in PREDICATES}


def predicate_label(predicate: str) -> str:
    """谓词的中文说法（呈现用）；未收录的谓词原样返回。"""
    return _PREDICATE_EMBED.get(predicate, predicate)


_UNRECORDED_EMBED = (
    (re.compile(r"年龄|几岁|多大|岁数"), "年龄"),
)
_SCOPED_QUERY_EMBED = ((re.compile(r"喜欢什么颜色"), "颜色"),)
EMBED_TEXT_VERSION = "status-predicate-v3"
VECTOR_ABSTAIN_MIN_COSINE = 0.78
PROTOTYPE_REWRITE_MIN_COSINE = 0.5
PROTOTYPE_REWRITE_MARGIN = 0.04
_EVENT_TIME_ORDER = """
    COALESCE(
        julianday(source_event.occurred_at),
        julianday(source_event.recorded_at),
        julianday(a.created_at)
    )
"""
#: 窗口绑定用的事件时间：只认来源事件的时间（occurred_at 优先，
#: recorded_at 兜底），**不带**行创建时间兜底——它为 NULL 就表示这条
#: 事实没有事件时间，时间窗对它不生效（无来源事实不被窗口删除）。
_EVENT_TIME_BINDING = (
    "COALESCE(julianday(source_event.occurred_at), julianday(source_event.recorded_at))"
)
_COLUMNS = f"""
    a.id, a.subject, a.predicate, a.object, a.confidence, a.status,
    a.source_evidence_id, a.created_at, a.updated_at, a.superseded_by,
    COALESCE(sal.level, 0) AS importance_level,
    COALESCE(source_event.occurred_at, source_event.recorded_at, a.created_at) AS event_time,
    {_EVENT_TIME_ORDER} AS event_time_order,
    a.revision,
    CASE WHEN sal.assertion_id IS NULL THEN 0 ELSE 1 END AS salience_present,
    sal.basis AS salience_basis,
    sal.status AS salience_status,
    COALESCE(stats.selected_count, 0) AS selected_count,
    stats.last_selected_at AS last_selected_at
"""
_EVENT_JOIN = """
    LEFT JOIN evidence_events source_event
      ON source_event.id = a.source_evidence_id
"""
_SALIENCE_JOIN = """
    LEFT JOIN assertion_salience sal
      ON sal.assertion_id = a.id AND sal.status = 'active'
"""
_STATS_JOIN = """
    LEFT JOIN assertion_retrieval_stats stats
      ON stats.assertion_id = a.id
"""
_ANSWERABILITY_FILTERS = """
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
_ANSWERABLE = f"""
    a.status = 'active'
    {_ANSWERABILITY_FILTERS}
"""
_HISTORICAL = f"""
    a.status IN ('active', 'superseded')
    {_ANSWERABILITY_FILTERS}
"""
_SCOPE = """
    AND (:subject IS NULL OR (a.subject = :subject AND a.predicate = :predicate))
"""


def _julian_of(value: str, name: str) -> float:
    """Parse an ISO datetime into a julianday float, or raise naming the param.

    Offset-less input is read as UTC, the same convention SQLite's
    ``julianday()`` applies to the stored event timestamps: a date-only bound
    like ``2024-01-01`` must land on the same instant on every host, while
    ``astimezone()`` on a naive value would shift it by the machine's zone.
    The fraction keeps microseconds so a sub-second bound is not rounded down.
    """

    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an ISO 8601 datetime, got {value!r}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    aware = parsed.astimezone(UTC)
    proleptic = aware.toordinal() + 1721424.5
    fraction = (
        aware.hour * 3600 + aware.minute * 60 + aware.second + aware.microsecond / 1_000_000
    ) / 86400
    return proleptic + fraction


def _time_window_sql(
    *, time_since: str | None, time_until: str | None
) -> dict[str, float]:
    """Validated window bounds, or {} for no window.

    Validated HERE, at the boundary, so every caller gets the same
    fail-closed behavior: a malformed date raises instead of silently
    widening the read (a quietly-ignored filter is a filter that lies).
    Bounds are julianday floats comparable with the projection's
    event_time_order.
    """

    bounds: dict[str, float] = {}
    if time_since is not None:
        bounds["since_jd"] = _julian_of(time_since, "time_since")
    if time_until is not None:
        bounds["until_jd"] = _julian_of(time_until, "time_until")
    # 倒置的窗口在这里就地失败：窗口片段对「没有事件时间」的事实是留在窗口内，
    # 于是 since > until 不会得到空结果，而是只剩无来源事实的一个看似正常的答案。
    if "since_jd" in bounds and "until_jd" in bounds:
        if bounds["since_jd"] > bounds["until_jd"]:
            raise ValueError("time_since must not be later than time_until")
    return bounds


def _time_window_clause(time_window: dict[str, float] | None) -> tuple[str, dict[str, object]]:
    """The window as a shared WHERE fragment for every prefetch route.

    Pushed into the route SQL so ``LIMIT`` counts only in-window rows: a
    post-filter on the collected pool would let a route whose top-64 by
    salience all fall outside the window return nothing while in-window
    facts exist. Facts without a time stay IN -- excluding unsourced facts
    would make the window delete history the window was never about.

    「没有时间」指的是**没有事件时间**（无来源证据行）：窗口绑定
    ``_EVENT_TIME_BINDING``（occurred_at / recorded_at，都来自来源事件），
    而排序用的 ``_EVENT_TIME_ORDER`` 以断言行创建时间兜底、永远非 NULL——
    拿它判空会让「无来源事实不受窗口约束」变成死分支，窗口实际按行
    创建时间过滤，恰好是这里声明要避免的行为。
    """

    if not time_window:
        return "", {}
    parts: list[str] = []
    params: dict[str, object] = {}
    for bound, operator in (("since_jd", ">="), ("until_jd", "<=")):
        value = time_window.get(bound)
        if value is None:
            continue
        parts.append(
            f"({_EVENT_TIME_BINDING} IS NULL OR {_EVENT_TIME_BINDING} {operator} :{bound})"
        )
        params[bound] = value
    if not parts:
        return "", {}
    return "AND " + " AND ".join(parts), params


@dataclass(frozen=True, slots=True)
class PredicatePrototype:
    """Static query-to-predicate contract; unsupported fields must abstain."""

    id: str
    canonical_query: str
    predicate: str | None
    unrecorded: bool = False
    exemplars: tuple[str, ...] = ()
    focus_terms: tuple[str, ...] = ()
    object_scope: str | None = None

    def __post_init__(self) -> None:
        if not self.id.strip() or not self.canonical_query.strip():
            raise ValueError("predicate prototype id and canonical query must be non-empty")
        if self.unrecorded and self.predicate is not None:
            raise ValueError("unrecorded prototype cannot map a predicate")
        if not self.unrecorded and self.predicate is None:
            raise ValueError("recorded prototype must map a predicate or be explicitly unrecorded")
        if self.predicate is not None and self.predicate not in _PREDICATE_EMBED:
            raise ValueError(f"prototype predicate has no embedding label: {self.predicate}")
        if any(not exemplar.strip() for exemplar in self.exemplars):
            raise ValueError("predicate prototype exemplars must be non-empty")
        if any(not term.strip() for term in self.focus_terms):
            raise ValueError("predicate prototype focus terms must be non-empty")
        if self.object_scope is not None:
            if self.unrecorded or self.predicate is None:
                raise ValueError("object-scoped prototype must map a recorded predicate")
            if not self.object_scope.strip():
                raise ValueError("object scope must be non-empty")

    @property
    def embed_texts(self) -> tuple[str, ...]:
        texts: list[str] = []
        for item in (self.canonical_query, *self.exemplars):
            if item not in texts:
                texts.append(item)
        return tuple(texts)


@dataclass(frozen=True, slots=True)
class PrototypeMatch:
    """A bounded prototype decision with content-free confidence evidence."""

    prototype: PredicatePrototype
    score: float
    margin: float | None
    candidate_count: int


@dataclass(frozen=True, slots=True)
class PrototypeCandidate:
    """One focus-compatible prototype ranked by embedding similarity."""

    prototype: PredicatePrototype
    score: float


#: 问句原型。唯一声明在 vocabulary 模块，这里按声明顺序派生。
PREDICATE_PROTOTYPES = (
    *(
        PredicatePrototype(
            spec.id,
            spec.canonical_query,
            predicate.id,
            exemplars=spec.exemplars,
            focus_terms=spec.focus_terms,
            object_scope=spec.object_scope,
        )
        for predicate in PREDICATES
        for spec in predicate.prototypes
    ),
    *(
        PredicatePrototype(
            spec.id,
            spec.canonical_query,
            None,
            True,
            focus_terms=spec.focus_terms,
        )
        for spec in UNRECORDED_PROTOTYPES
    ),
)


@dataclass(frozen=True, slots=True)
class _Query:
    anchor: str
    subject: str | None = None
    predicate: str | None = None
    predicate_only: bool = False
    object_scope: str | None = None
    # Finest declared granularity level the question asks for (design:
    # object-scope-hierarchy-design-20261009). Query-side annotation only:
    # it never enters the eligibility gate, never touches the vector face,
    # and costs zero SQL.
    granularity: str | None = None
    # The eating/drinking qualifier the object slot names (吃什么 / 喝点什么).
    # Kept for diagnostics; the scope itself comes from the declared registry.
    qualifier: str | None = None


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
    route_ranks: dict[str, int] = field(default_factory=dict)
    fts_rank: float | None = None
    scores: dict[str, float] = field(default_factory=dict)
    eligible: bool = False
    rank_signals: dict[str, float] = field(default_factory=dict)
    salience_present: bool = False
    salience_basis: str | None = None
    salience_status: str | None = None

    @property
    def score(self) -> float:
        return sum(self.scores.values()) if self.eligible else 0.0


@dataclass(frozen=True, slots=True)
class RetrievalDiagnosis:
    """Content-free facts about one retrieval, used to choose the response.

    ``predicate_row_count`` counts candidate rows matching the reading's
    subject and predicate; ``answerable_row_count`` counts rows the reading
    itself accepts. ``qualifier_unverifiable`` marks a question whose
    eating/drinking qualifier cannot be checked against a complete scope.
    """

    predicate: str | None
    predicate_only: bool
    object_scope: str | None
    qualifier_present: bool
    predicate_row_count: int
    answerable_row_count: int
    qualifier_unverifiable: bool

    def as_trace(self) -> dict[str, object]:
        """Return the content-free diagnosis fields written to a trace."""

        return {
            "predicate": self.predicate,
            "predicate_only": self.predicate_only,
            "object_scope": self.object_scope,
            "qualifier_present": self.qualifier_present,
            "predicate_row_count": self.predicate_row_count,
            "answerable_row_count": self.answerable_row_count,
            "qualifier_unverifiable": self.qualifier_unverifiable,
        }


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    """Selected facts, their trace id, and the reading diagnosis."""

    selected: tuple[Assertion, ...]
    trace_id: str | None
    diagnosis: RetrievalDiagnosis


def _diagnosis_for(
    parsed: _Query,
    *,
    predicate_row_count: int = 0,
    answerable_row_count: int = 0,
) -> RetrievalDiagnosis:
    qualifier_present = parsed.qualifier is not None
    scope_incomplete = (
        parsed.object_scope is not None
        and not is_object_scope_complete(parsed.object_scope)
    )
    return RetrievalDiagnosis(
        predicate=parsed.predicate,
        predicate_only=parsed.predicate_only,
        object_scope=parsed.object_scope,
        qualifier_present=qualifier_present,
        predicate_row_count=predicate_row_count,
        answerable_row_count=answerable_row_count,
        qualifier_unverifiable=(
            scope_incomplete or (qualifier_present and parsed.object_scope is None)
        ),
    )


def _empty_result(trace_id: str | None) -> RetrievalResult:
    return RetrievalResult(
        selected=(), trace_id=trace_id, diagnosis=_diagnosis_for(_Query(""))
    )


def _normalize(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    value = " ".join(_WORDS.findall(value))
    return _CJK_SPACES.sub("", value)


def query_qualifier(query: str) -> str | None:
    """The eaten/drunk qualifier a question names, or None.

    Bounded grammar only: 吃/喝, optional 点/些, then 什么/啥. The qualifier
    stays out of the object anchor; it tells diagnostics which domain the
    user asked about without inventing a category the registry never declared.
    """

    match = _QUALIFIER.search(query)
    return None if match is None else match.group("qualifier")


def _build_predicate_prototype_index() -> dict[str, PredicatePrototype]:
    index: dict[str, PredicatePrototype] = {}
    prototype_ids: set[str] = set()
    for prototype in PREDICATE_PROTOTYPES:
        if prototype.id in prototype_ids:
            raise ValueError(f"duplicate predicate prototype id: {prototype.id}")
        prototype_ids.add(prototype.id)
        if prototype.predicate is None or prototype.unrecorded:
            continue
        key = _normalize(prototype.canonical_query)
        if key in index:
            raise ValueError(f"duplicate predicate prototype query: {prototype.canonical_query}")
        index[key] = prototype
    return index


_PREDICATE_PROTOTYPE_BY_QUERY = _build_predicate_prototype_index()


def _canonical_predicate_prototype(query: str) -> PredicatePrototype | None:
    return _PREDICATE_PROTOTYPE_BY_QUERY.get(_normalize(query))


def _prepare_query_text(query: str) -> str:
    """Normalize and drop courtesy prefixes, keeping sentence-final particles.

    Particles survive because the colloquial and elliptical grammars read them;
    the anchor used for FTS terms strips them separately.
    """

    prepared = _normalize(query)
    for _ in range(2):
        prepared = _PREFIX.sub("", prepared, count=1)
    return prepared


def _explicit_object_frame(query: str) -> ExplicitObject | None:
    """Extract a bounded ``对…敏感/态度`` object plus its predicate-bearing frame.

    This is a grammar-level constraint, not a list of user phrases. The frame
    keeps only the words that can name a predicate, so a concrete object such as
    noise or a crowded environment narrows the answer instead of being erased.
    """

    for pattern in (_EXPLICIT_OBJECT, _EXPLICIT_OBJECT_ALT):
        match = pattern.search(query)
        if match is None:
            continue
        raw = match.group("object")
        value = _normalize(raw)
        if not value or any(token in value for token in ("什么", "哪些", "某些")):
            continue
        return ExplicitObject(text=value, frame=match.group(0).replace(raw, "", 1))
    return None


def _interpretation_focus(query: str) -> str:
    """Focus for interpretation, which must not read an interrogative as an object.

    ``_query_category_focus`` reports ``@explicit:`` for any ``对…敏感/态度`` span,
    including ``对什么比较敏感`` where the object slot *is* the interrogative.
    Interpretation rejects that object, so it re-reads the plain interrogative
    focus instead of treating the question as uninterpretable. The embedding
    path keeps using ``_query_category_focus`` unchanged.

    A focus built only from closed-class words names no category either, and a
    non-empty focus is what makes ``PredicateLexiconInterpreter`` refuse the
    question outright: ``这位叫什么来着`` yields ``来着`` and ``爱喝点什么`` yields
    ``点``, so both were unreadable even though the declared terms explain them.
    Reporting no focus hands the whole sentence to the lexicon instead. This
    widens which questions get read, never how loosely a reading is accepted —
    the residual and unique-coverage rules still decide.
    """

    focus = _query_category_focus(query)
    if focus.startswith("@explicit:") and _explicit_object_frame(query) is None:
        stripped = query.strip()
        after = _FOCUS_AFTER.search(stripped)
        before = _FOCUS_BEFORE.search(stripped)
        if after:
            focus = after.group(1)
        elif before:
            focus = before.group(1)
        else:
            focus = ""
    if focus and not focus.startswith("@"):
        if not _FOCUS_CONTENT.search(strip_function_words(focus)):
            return ""
    return focus


@dataclass(frozen=True, slots=True)
class _RetrievalLexicon:
    """Declared predicate vocabulary exposed to the interpreter registry."""

    def prototypes(self) -> tuple[PredicatePrototypeSpec, ...]:
        return PREDICATE_PROTOTYPES

    def category_focus(self, query: str) -> str:
        return _interpretation_focus(query)

    def explicit_object(self, query: str) -> ExplicitObject | None:
        return _explicit_object_frame(query)


RETRIEVAL_LEXICON: PredicateLexicon = _RetrievalLexicon()


class LegacyPatternInterpreter:
    """The pre-registry cue patterns, unchanged and still consulted first.

    Returning ``None`` on the literal-anchor fallback is what lets the newer
    interpreters see the question at all; every branch that resolves something
    keeps its previous reading exactly.
    """

    name = "legacy_pattern"

    def interpret(
        self, query: str, *, lexicon: PredicateLexicon
    ) -> Interpretation | None:
        anchor = _SUFFIX.sub("", query)
        for pattern, predicate in _USER_CUES:
            if pattern.fullmatch(anchor):
                return Interpretation(
                    interpreter=self.name,
                    subject="user",
                    predicate=predicate,
                    predicate_only=True,
                    anchor="",
                )
        if _SPLIT_QUESTION.search(anchor) is None:
            for pattern, predicate, object_scope in _SCOPED_ATTRIBUTE_QUESTIONS:
                if pattern.search(anchor):
                    return Interpretation(
                        interpreter=self.name,
                        subject="user",
                        predicate=predicate,
                        predicate_only=True,
                        object_scope=object_scope,
                        anchor="",
                    )
            for pattern, predicate in _ATTRIBUTE_QUESTIONS:
                if pattern.search(anchor):
                    return Interpretation(
                        interpreter=self.name,
                        subject="user",
                        predicate=predicate,
                        predicate_only=True,
                        anchor="",
                    )
        prototype = _canonical_predicate_prototype(anchor)
        if prototype is not None:
            return Interpretation(
                interpreter=self.name,
                subject="user",
                predicate=prototype.predicate,
                predicate_only=True,
                object_scope=prototype.object_scope,
                anchor="",
            )
        colloquial = _COLLOQUIAL_FOCUS.fullmatch(anchor)
        if colloquial:
            prefix = colloquial.group("prefix")
            if prefix == "爱喝":
                return Interpretation(
                    interpreter=self.name,
                    subject="user",
                    predicate="likes",
                    anchor=colloquial.group("object"),
                )
            if prefix == "怕":
                return Interpretation(
                    interpreter=self.name,
                    subject="user",
                    predicate="sensitive_to",
                    anchor=colloquial.group("object"),
                )
        match = _SPECIFIC_FACT.fullmatch(anchor)
        if match:
            person, verb, target = match.groups()
            # A category question is not evidence that an arbitrary preference answers it.
            interrogative = _INTERROGATIVE.search(target) is not None
            bare = _INTERROGATIVE.fullmatch(target) is not None
            qualifier_slot = query_qualifier(target) is not None
            if interrogative:
                target = ""
            return Interpretation(
                interpreter=self.name,
                subject="user" if person == "我" else "self",
                predicate=_PREDICATES[verb],
                anchor=target,
                # An emptied slot asks for every fact of the predicate it rode on. Leaving
                # the reading as "match this object" hands an empty anchor to the object
                # gate, which no row can satisfy: 我不喜欢什么？ and 我讨厌什么？ resolved the
                # predicate correctly and then could never answer. A qualifier slot
                # (吃什么 / 喝点什么) is promoted the same way; a concrete category
                # (什么运动) stays on the exact-object path and still refuses.
                predicate_only=bare or qualifier_slot,
            )
        return None


DEFAULT_INTERPRETER_REGISTRY = InterpreterRegistry.from_interpreters(
    (
        SafetyGateInterpreter(),
        LegacyPatternInterpreter(),
        FocusCategoryInterpreter(),
        PredicateLexiconInterpreter(),
        EllipticalObjectInterpreter(),
    )
)


def _parse_query(
    query: str,
    *,
    interpreters: InterpreterRegistry = DEFAULT_INTERPRETER_REGISTRY,
) -> _Query:
    """First registered reading wins; no reading keeps the literal anchor."""

    prepared = _prepare_query_text(query)
    anchor = _SUFFIX.sub("", prepared)
    reading = interpreters.interpret(prepared, lexicon=RETRIEVAL_LEXICON)
    if reading is None:
        return _Query(anchor)
    if reading.abstain:
        return _Query("")
    object_scope = reading.object_scope
    if object_scope is None and reading.predicate_only and reading.predicate is not None:
        # A category question that explicitly names a declared domain (「她在吃的
        # 方面喜欢什么」) narrows to that domain's scope -- the same fill
        # ``QueryIntent.from_prototype`` already performs on the semantic path.
        # ``infer`` abstains on any ambiguity, and exact-object readings
        # (predicate_only=False) are deliberately untouched: their object gate
        # is equality, not domain.
        object_scope = infer_object_scope(prepared, reading.predicate)
    return _Query(
        anchor if reading.anchor is None else _normalize(reading.anchor),
        reading.subject,
        reading.predicate,
        predicate_only=reading.predicate_only,
        object_scope=object_scope,
        granularity=query_granularity(reading.predicate, prepared),
        qualifier=query_qualifier(prepared),
    )


def reading_can_answer(parsed: _Query) -> bool:
    """Whether one reading can form a slot some recorded fact could fill.

    A predicate-only reading asks for every fact of its predicate. An exact
    object reading needs a non-empty anchor: an empty anchor can never equal
    anything, so it is not an answerable reading even when the predicate is
    known.
    """

    if parsed.predicate is None:
        return False
    if parsed.predicate_only:
        return True
    return bool(parsed.anchor)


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


def _object_matches_query(value: str, phrase: str) -> bool:
    """Match a query phrase only when the stored object contains it.

    The direction is deliberate: a stored ``咖啡`` may answer a broader
    lexical query such as ``咖啡文化`` only when that phrase is actually
    present in the stored value, but a stored shorter value must not satisfy a
    more specific query such as ``拿铁咖啡`` or ``咖啡豆``.
    """

    value_forms = _object_forms(value)
    phrase_forms = _object_forms(phrase)
    return any(
        _contains_phrase(value_form, phrase_form)
        for value_form in value_forms
        for phrase_form in phrase_forms
    )


def _object_match_score(value: str, phrase: str) -> float:
    """Give exact object equality precedence over a longer lexical value."""

    normalized_value = _normalize(value)
    normalized_phrase = _normalize(phrase)
    if not normalized_phrase:
        return 0.0
    if normalized_value == normalized_phrase:
        return 100.0
    if any(
        value_form == phrase_form
        for value_form in _object_forms(value)
        for phrase_form in _object_forms(phrase)
    ):
        return 90.0
    if _object_matches_query(value, phrase):
        return 80.0
    return 0.0


def _object_forms(value: str) -> tuple[str, ...]:
    """Return bounded lexical forms for generic Chinese object suffixes."""

    normalized = _normalize(value)
    if not normalized:
        return ()
    forms = [normalized]
    for suffix in _OBJECT_SUFFIXES:
        if normalized.endswith(suffix) and len(normalized) > len(suffix):
            forms.append(normalized[: -len(suffix)])
    return tuple(dict.fromkeys(forms))


def _object_equals_query(value: str, phrase: str) -> bool:
    """Match an explicit fact query by equality, allowing only registered suffixes."""

    return any(
        value_form == phrase_form
        for value_form in _object_forms(value)
        for phrase_form in _object_forms(phrase)
    )


def _attribute_query(query: str) -> bool:
    anchor = _normalize(query)
    return _canonical_predicate_prototype(anchor) is not None or any(
        pattern.search(anchor) for pattern, _predicate in _ATTRIBUTE_QUESTIONS
    )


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
    if query.object_scope is not None and assertion.predicate == query.predicate:
        return "object_scope_mismatch"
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
    explicit = _EXPLICIT_OBJECT.search(stripped)
    if explicit:
        suffix = "态度" if "态度" in stripped else ""
        return "@explicit:" + explicit.group("object") + ":" + suffix
    after = _FOCUS_AFTER.search(stripped)
    if after:
        return after.group(1)
    before = _FOCUS_BEFORE.search(stripped)
    if before:
        return before.group(1)
    colloquial = _COLLOQUIAL_FOCUS.search(stripped)
    if colloquial:
        return (
            "@colloquial:"
            + colloquial.group("prefix")
            + ":"
            + colloquial.group("object")
        )
    return ""


def _prototype_covers_focus(proto: PredicatePrototype, focus: str) -> bool:
    if not focus:
        return True
    generic_object_query = focus.startswith(("@explicit:", "@colloquial:"))
    meaningful_focus = focus.split(":", 1)[1] if generic_object_query else focus
    if generic_object_query:
        parts = meaningful_focus.split(":")
        if focus.startswith("@explicit:"):
            object_text, suffix = parts[0], parts[1] if len(parts) > 1 else ""
            meaningful_focus = object_text + suffix
        else:
            prefix, object_text = parts[0], parts[1] if len(parts) > 1 else ""
            meaningful_focus = object_text
            if object_text:
                object_matches = {
                    item.id
                    for item in PREDICATE_PROTOTYPES
                    if any(term in object_text for term in item.focus_terms)
                }
                if object_matches:
                    return proto.id in object_matches
            if prefix == "怕":
                return proto.predicate == "sensitive_to"
            if prefix == "爱喝":
                return proto.predicate == "likes"
            if prefix == "吃":
                return proto.predicate in {"likes", "dislikes"}
        if focus.startswith("@explicit:") and "态度" in meaningful_focus:
            return proto.predicate == "dislikes"
        if proto.predicate in {"likes", "dislikes", "sensitive_to"}:
            return True
    meaningful_focus = _FOCUS_CONTEXT_WORDS.sub("", meaningful_focus)
    normalized_focus = _normalize(meaningful_focus)
    if any(term in normalized_focus for term in proto.focus_terms):
        return True
    blob = "".join((*proto.embed_texts, *proto.focus_terms))
    required_chars = [
        char for char in meaningful_focus if "\u4e00" <= char <= "\u9fff"
    ]
    # One shared filler character ("平常", for example) must not make an
    # unsupported category look covered by an otherwise similar prototype.
    return all(char in blob for char in required_chars)


def _explicit_query_object(query: str) -> str | None:
    """Extract a bounded object phrase from common ``对…敏感/态度`` grammar.

    This is a grammar-level constraint used only after a semantic predicate
    rewrite. It prevents a generic prototype from erasing a concrete object
    such as noise or a crowded environment; it is not a list of user phrases.
    """

    match = _EXPLICIT_OBJECT.search(query)
    if match is None:
        return None
    value = _normalize(match.group("object"))
    if not value or any(token in value for token in ("什么", "哪些", "某些")):
        return None
    return value


def query_object_hint(query: str) -> str | None:
    """Return a bounded object phrase from supported colloquial grammar."""

    explicit = _explicit_query_object(query)
    if explicit:
        return explicit
    colloquial = _COLLOQUIAL_FOCUS.search(query.strip())
    if colloquial:
        value = _normalize(colloquial.group("object"))
        if value and not any(token in value for token in ("什么", "哪些", "某些")):
            return value
    return None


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
    if (
        parsed.object_scope is not None
        and is_object_scope_complete(parsed.object_scope)
        and not matches_object_scope(parsed.object_scope, fact.object)
    ):
        return False
    scoped = parsed.subject is None or (
        subject == parsed.subject and predicate == parsed.predicate
    )
    object_exact = bool(parsed.anchor) and _object_matches_query(obj, parsed.anchor)
    explicit_object_match = bool(parsed.anchor) and _object_equals_query(
        obj, parsed.anchor
    )
    subject_exact = (
        bool(parsed.anchor) and subj == parsed.anchor and subject not in _GENERIC_SUBJECTS
    )
    lexical = _contains_phrase(obj, parsed.anchor) or (
        subject not in _GENERIC_SUBJECTS and _contains_phrase(subj, parsed.anchor)
    )
    if parsed.predicate_only:
        return scoped
    if parsed.subject is not None:
        return scoped and explicit_object_match
    return object_exact or subject_exact or lexical


def facts_for_query[T: QueryFact](query: str, facts: list[T]) -> list[T]:
    """Keep facts that may answer the query. Time words pick one row; else abstain.

    Cosine similarity is not consulted. Superseded facts answer only earliest /
    previous questions. A color or address question cannot be filled by a nearby
    like or name. Empty means refuse to invent.

    The safety gate is repeated here rather than inherited. Callers reach this
    function both from inside the already-gated prefetch policy and directly
    (``indexing.vector_candidates``), and the refusal it used to show on the
    direct path was emergent: an abstained reading yields an empty anchor, and
    ``_contains_phrase`` rejects an empty phrase. A security property that only
    holds because two unrelated helpers agree is one refactor away from not
    holding, so it is stated where it is enforced.
    """
    if not query.strip() or len(query) > _MAX_QUERY_CHARS:
        return []
    if classify_query_safety(query) is not None:
        return []
    parsed = _parse_query(query)
    time_scope = _time_scope(query)
    return _facts_for_parsed(parsed, time_scope, facts)


def _facts_for_parsed[T: QueryFact](
    parsed: _Query, time_scope: _TimeScope, facts: list[T]
) -> list[T]:
    """Apply one already-parsed reading and its time scope to a fact list."""

    matched = [fact for fact in facts if _fact_matches_parsed(parsed, time_scope, fact)]
    if time_scope.ordered and matched:
        matched = sorted(
            matched,
            key=lambda item: (
                getattr(item, "event_time_order", None)
                if getattr(item, "event_time_order", None) is not None
                else item.created_at,
                item.created_at,
                item.id,
            ),
        )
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


QUERY_EMBED_TEXT_VERSION = "query-words-v1"


def encode_query_for_embedding(query: str, *, predicate: str | None = None) -> str:
    """Encode a question as predicate label, time words and its own wording.

    The predicate label keeps the query comparable with fact text; the
    normalized question keeps what the label erases (吃 versus 喝). Passing
    ``predicate`` lets a semantic rewrite sort by the canonical predicate while
    the vector still sees the user's own words.
    """

    stripped = query.strip()
    parsed = _parse_query(stripped)
    pred_id = predicate if predicate is not None else parsed.predicate
    bits: list[str] = []
    if pred_id:
        pred = _PREDICATE_EMBED.get(pred_id, pred_id)
        bits.append(pred)
        if pred_id == "lives_in":
            bits.extend(["落脚地", "住址"])
        elif _earliest_query(stripped):
            bits.extend(["时效最早", "历史"])
            if pred_id == "name":
                bits.append("历史称呼")
        else:
            bits.extend(["时效现在", "当前"])
            if pred_id == "name":
                bits.append("当前称呼")
            elif pred_id == "likes":
                bits.append("当前喜欢")
            elif pred_id == "dislikes":
                bits.append("当前不喜欢")
    else:
        for pattern, label in (*_SCOPED_QUERY_EMBED, *_UNRECORDED_EMBED):
            if pattern.search(stripped):
                bits.append(label)
                break
        if _earliest_query(stripped):
            bits.extend(["时效最早", "历史"])
        else:
            bits.extend(["时效现在", "当前"])
    normalized = _normalize(stripped)
    if normalized:
        bits.append(normalized)
    return "query: " + "。".join(bits) + "。"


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
        ((cosine_similarity(query_vector, vector), label) for label, vector in vectors.items()),
        reverse=True,
    )
    score, label = ranked[0]
    if score < min_cosine:
        return "abstain", score
    return label, score


def query_needs_semantic_rewrite(query: str) -> bool:
    """True when the lexical reading cannot form an answerable slot.

    A predicate-only reading asks for the predicate's facts and is answerable;
    an exact-object reading is answerable only with a non-empty anchor. Age
    and other unrecorded attributes stay lexical so an empty selection does
    not call a provider.
    """
    if not query.strip() or len(query) > _MAX_QUERY_CHARS:
        return False
    if classify_query_safety(query) is not None:
        return False
    parsed = _parse_query(query)
    if reading_can_answer(parsed):
        return False
    if parsed.predicate is None and any(
        pattern.search(query) for pattern, _label in _UNRECORDED_EMBED
    ):
        return False
    return True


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
    return max(cosine_similarity(query_vector, vector) for vector in vectors)


def match_query_prototype(
    query_vector: list[float],
    prototype_vectors: dict[str, list[float] | list[list[float]]],
    *,
    query: str = "",
    min_cosine: float = PROTOTYPE_REWRITE_MIN_COSINE,
    margin: float = PROTOTYPE_REWRITE_MARGIN,
) -> PredicatePrototype | None:
    """Nearest bounded prototype. Tied or weak scores do not rewrite."""

    match = match_query_prototype_diagnostic(
        query_vector,
        prototype_vectors,
        query=query,
        min_cosine=min_cosine,
        margin=margin,
    )
    return match.prototype if match is not None else None


def rank_query_prototypes(
    query_vector: list[float],
    prototype_vectors: dict[str, list[float] | list[list[float]]],
    *,
    query: str = "",
) -> tuple[PrototypeCandidate, ...]:
    """Rank focus-compatible prototypes without applying acceptance gates."""

    if not query_vector or not prototype_vectors:
        return ()
    focus = _query_category_focus(query)
    ranked = sorted(
        (
            (_prototype_cosine(query_vector, vector), proto_id)
            for proto_id, vector in prototype_vectors.items()
        ),
        reverse=True,
    )
    candidates: list[PrototypeCandidate] = []
    for score, proto_id in ranked:
        proto = next((item for item in PREDICATE_PROTOTYPES if item.id == proto_id), None)
        if proto is not None and _prototype_covers_focus(proto, focus):
            candidates.append(PrototypeCandidate(prototype=proto, score=score))
    return tuple(candidates)


def match_query_prototype_diagnostic(
    query_vector: list[float],
    prototype_vectors: dict[str, list[float] | list[list[float]]],
    *,
    query: str = "",
    min_cosine: float = PROTOTYPE_REWRITE_MIN_COSINE,
    margin: float = PROTOTYPE_REWRITE_MARGIN,
) -> PrototypeMatch | None:
    """Return the accepted prototype plus content-free score diagnostics.

    Each prototype may have several exemplar vectors; the best cosine wins.
    A 什么-category in the query must share a character with that prototype's
    texts, so 听什么歌 cannot become a like. This classifies a paraphrase into
    the closed predicate set. It is not open-domain NLU and does not add a
    regex per phrase.
    """
    covered = rank_query_prototypes(query_vector, prototype_vectors, query=query)
    if not covered:
        return None
    best = covered[0]
    score = best.score
    grammar_confident = _query_category_focus(query).startswith("@") and len(covered) == 1
    if score < min_cosine and not grammar_confident:
        return None
    if len(covered) > 1 and score - covered[1].score < margin:
        return None
    return PrototypeMatch(
        prototype=best.prototype,
        score=score,
        margin=score - covered[1].score if len(covered) > 1 else None,
        candidate_count=len(covered),
    )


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


def _recency_key(candidate: _Candidate) -> tuple[int, float]:
    """Most recent source event first; a row with no event time sorts last.

    Score and confidence tie constantly once a predicate-only reading makes
    every fact with that predicate eligible. The remaining tie-break used to be
    the assertion UUID, so tied candidates were selected in a run-dependent
    order: the same question could surface different memories on different runs
    and the offline quality gate flapped. Event time is already read by the
    candidate query, so this adds no SQL.
    """

    order = candidate.assertion.event_time_order
    return (0 if order is not None else 1, -(order or 0.0))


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
    object_match_score = (
        _object_match_score(obj, query.anchor) if query.anchor else 0.0
    )
    subject_exact = (
        bool(query.anchor) and subject == query.anchor and subject not in _GENERIC_SUBJECTS
    )
    candidate.eligible = _fact_matches_parsed(query, time_scope, assertion)
    candidate.scores = {
        "entity_exact": (
            object_match_score
            if object_match_score
            else 70.0 if subject_exact else 0.0
        ),
        "lexical": round(20.0 * len(terms & field_terms) / max(1, len(terms)), 6),
        "user_predicate": 100.0 if query.predicate_only and scoped else 0.0,
        # Incomplete scopes only order facts; they never delete one. A fact
        # carrying the declared marker ranks above the same predicate's other
        # facts without making the marker table an eligibility gate.
        "object_scope": (
            30.0
            if query.object_scope is not None
            and assertion.predicate == query.predicate
            and not is_object_scope_complete(query.object_scope)
            and matches_object_scope(query.object_scope, assertion.object)
            else 0.0
        ),
    }


async def retrieve_assertions_with_diagnosis(
    engine: AsyncEngine,
    query: str,
    limit: int = 8,
    *,
    interpreted_as: str | None = None,
    object_hint: str | None = None,
    object_scope: str | None = None,
    ranking_signals: tuple[RankingSignal, ...] | None = None,
    trace_mode: RetrievalTraceMode = "persist",
    time_since: str | None = None,
    time_until: str | None = None,
) -> RetrievalResult:
    """Retrieve selected facts plus the reading diagnosis for one query.

    Production retrieval always uses the statically registered salience-aware
    SQL prefetch. Hard answerability and query-policy filters remain independent
    of the later RankingSignal ordering. The trace id identifies the exact
    trace row written by this call.

    time_since/time_until bound the fact's EVENT time (occurred_at /
    recorded_at -- when it was true or said), NOT the assertion row's
    revision timestamps (P0-3 second half). A malformed value raises:
    a silently ignored filter would turn "2024年的事" into "任何年代的事".
    """
    window = _time_window_sql(time_since=time_since, time_until=time_until)
    return await _retrieve_assertions_with_prefetch_policy_result(
        engine,
        query,
        limit,
        interpreted_as=interpreted_as,
        object_hint=object_hint,
        object_scope=object_scope,
        ranking_signals=ranking_signals,
        trace_mode=trace_mode,
        prefetch_policy=SALIENCE_AWARE_PREFETCH_POLICY,
        prefetch_registry=DEFAULT_PREFETCH_REGISTRY,
        time_window=window,
    )


async def retrieve_assertions(
    engine: AsyncEngine,
    query: str,
    limit: int = 8,
    *,
    interpreted_as: str | None = None,
    object_hint: str | None = None,
    object_scope: str | None = None,
    ranking_signals: tuple[RankingSignal, ...] | None = None,
    trace_mode: RetrievalTraceMode = "persist",
    time_since: str | None = None,
    time_until: str | None = None,
) -> tuple[list[Assertion], str | None]:
    """Selected facts and trace id; delegates to the diagnosis-returning read."""

    result = await retrieve_assertions_with_diagnosis(
        engine,
        query,
        limit,
        interpreted_as=interpreted_as,
        object_hint=object_hint,
        object_scope=object_scope,
        ranking_signals=ranking_signals,
        trace_mode=trace_mode,
        time_since=time_since,
        time_until=time_until,
    )
    return list(result.selected), result.trace_id


async def resolve_current_nickname(
    engine: AsyncEngine,
    fallback: str | None,
    *,
    ranking_signals: tuple[RankingSignal, ...] | None = None,
) -> str | None:
    """Resolve the current user nickname without building an ephemeral trace.

    ``prompt_nickname`` is an internal fixed ``name`` predicate read.  It still
    uses the production answerability filter, salience-aware prefetch order and
    registered ranking signals, but does not need route diagnostics, JSON trace
    materialization or generic query parsing.  The fallback check remains in
    the same writer-fenced transaction so forget/reset cannot race the read.
    """

    from sora.cognition.store import Assertion

    signals = (
        DEFAULT_RANKING_SIGNALS
        if ranking_signals is None
        else validate_ranking_signals(ranking_signals)
    )
    order = render_prefetch_order(
        SALIENCE_AWARE_PREFETCH_POLICY,
        "user_predicate",
        time_ordered=False,
        earliest=False,
    )

    async with engine.begin() as conn:
        await conn.execute(text("UPDATE memory_context_state SET revision=revision WHERE id=1"))
        rows = (
            (
                await conn.execute(
                    text(
                        f"""
                        SELECT {_COLUMNS} FROM assertions a
                        {_EVENT_JOIN}
                        {_SALIENCE_JOIN}
                        {_STATS_JOIN}
                        WHERE {_ANSWERABLE}
                          AND a.subject = 'user'
                          AND a.predicate = 'name'
                        ORDER BY {order}
                        LIMIT :lim
                        """
                    ),
                    {"lim": _ROUTE_LIMIT},
                )
            )
            .mappings()
            .all()
        )

        names: list[Assertion] = []
        for row in rows:
            values = dict(row)
            values.pop("salience_present", None)
            values.pop("salience_basis", None)
            values.pop("salience_status", None)
            values["confidence"] = float(values["confidence"])
            names.append(Assertion(**values))

        if names:
            ranked = sorted(
                names,
                key=lambda assertion: (
                    *(
                        -float(signal.score(assertion))
                        for signal in signals
                    ),
                    -assertion.confidence,
                    assertion.id,
                ),
            )
            if ranked[0].source_evidence_id:
                return ranked[0].object

        # There is no onboarding fallback to invalidate when the caller passed
        # None. Avoid a second assertion probe; a sourced active name already
        # returned above, and an empty/unsourced result resolves to None.
        if fallback is None:
            return None

        changed = (
            await conn.execute(
                text(
                    """
                    SELECT 1 FROM assertions WHERE subject = 'user'
                    AND (
                        (source_evidence_id IS NOT NULL
                         AND (predicate = 'name' OR (predicate = 'name_avoid' AND object = :name)))
                        OR (status = 'deleted' AND predicate IN ('name', 'name_avoid')
                            AND object = :name)
                    )
                    LIMIT 1
                    """
                ),
                {"name": fallback},
            )
        ).first()
    return None if changed else fallback


async def _retrieve_assertions_with_prefetch_policy_result(
    engine: AsyncEngine,
    query: str,
    limit: int = 8,
    *,
    interpreted_as: str | None = None,
    object_hint: str | None = None,
    object_scope: str | None = None,
    ranking_signals: tuple[RankingSignal, ...] | None = None,
    trace_mode: RetrievalTraceMode = "persist",
    prefetch_policy: CandidatePrefetchPolicy,
    prefetch_registry: CandidatePrefetchRegistry | None = None,
    time_window: dict[str, float] | None = None,
) -> RetrievalResult:
    """Run a registered candidate-prefetch policy and keep its diagnosis.

    Production callers use :func:`retrieve_assertions`; this narrower seam is
    used by deterministic evaluation to compare route-pool membership while
    keeping policy filters and in-pool ranking identical.
    """
    if trace_mode not in {"persist", "ephemeral"}:
        raise ValueError(f"unknown retrieval trace mode: {trace_mode}")
    registry = (
        EVALUATION_PREFETCH_REGISTRY
        if prefetch_registry is None
        else prefetch_registry
    )
    registered_policy = registry.select(prefetch_policy.name)
    if registered_policy is not prefetch_policy:
        raise ValueError("candidate prefetch policy is not registered")
    prefetch_policy = registered_policy

    # Hard answerability checks remain in SQL before route limits; the selected
    # policy controls only ORDER BY and leaves later RankingSignal sorting intact.
    from sora.cognition.store import PREPROCESS_VERSION, Assertion, preprocess_chinese

    signals = (
        DEFAULT_RANKING_SIGNALS
        if ranking_signals is None
        else validate_ranking_signals(ranking_signals)
    )
    if not query.strip():
        return _empty_result(None)
    safety_profile = classify_query_safety(query)
    if safety_profile is not None:
        if trace_mode == "ephemeral":
            return _empty_result(None)
        trace_id = str(uuid.uuid4())
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO memory_retrieval_traces
                        (id, query, purpose, candidates_json, selected_json, created_at)
                    VALUES (:id, :query, 'abstain', :candidates, '[]', :created_at)
                    """
                ),
                {
                    "id": trace_id,
                    "query": query[:_MAX_QUERY_CHARS],
                    "candidates": json.dumps(
                        [{"safety_profile": safety_profile}],
                        ensure_ascii=False,
                    ),
                    "created_at": datetime.now(UTC).isoformat(),
                },
            )
        return _empty_result(trace_id)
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
            if object_hint and parsed.subject is not None and parsed.predicate is not None:
                parsed = _Query(
                    anchor=_normalize(object_hint),
                    subject=parsed.subject,
                    predicate=parsed.predicate,
                    predicate_only=False,
                    object_scope=object_scope or parsed.object_scope,
                    granularity=parsed.granularity,
                    qualifier=parsed.qualifier,
                )
            object_hint = (
                _explicit_query_object(query)
                if interpreted_as and parsed.predicate_only
                else None
            )
            if object_hint is not None:
                parsed = _Query(
                    anchor=object_hint,
                    subject=parsed.subject,
                    predicate=parsed.predicate,
                    predicate_only=False,
                    object_scope=object_scope or parsed.object_scope,
                    granularity=parsed.granularity,
                    qualifier=parsed.qualifier,
                )
            elif object_scope is not None:
                parsed = _Query(
                    anchor=parsed.anchor,
                    subject=parsed.subject,
                    predicate=parsed.predicate,
                    predicate_only=parsed.predicate_only,
                    object_scope=object_scope,
                    granularity=parsed.granularity,
                    qualifier=parsed.qualifier,
                )
    terms = list(
        dict.fromkeys(
            _WORDS.findall(preprocess_chinese(parsed.anchor, version=PREPROCESS_VERSION))
        )
    )[:_MAX_TERMS]
    time_scope = _time_scope(policy_text)

    def order_for_route(route: CandidateRoute) -> str:
        return render_prefetch_order(
            prefetch_policy,
            route,
            time_ordered=time_scope.ordered,
            earliest=time_scope.earliest,
        )

    candidates: dict[str, _Candidate] = {}

    async with engine.begin() as conn:
        # Serialize candidate reads and trace writes with the forget transaction.
        await conn.execute(text("UPDATE memory_context_state SET revision=revision WHERE id=1"))
        routes: list[tuple[str, str, dict[str, object]]] = []
        window_clause, window_params = _time_window_clause(time_window)
        if parsed.anchor:
            routes.append(
                (
                    "entity_exact",
                    f"""
                    SELECT {_COLUMNS} FROM assertions a
                    {_EVENT_JOIN}
                    {_SALIENCE_JOIN}
                    {_STATS_JOIN}
                    WHERE {_ANSWERABLE} {_SCOPE}
                      AND (lower(a.object) = :anchor OR lower(a.subject) = :anchor)
                      {window_clause}
                    ORDER BY {order_for_route("entity_exact")}
                    LIMIT :lim
                    """,
                    {
                        "anchor": parsed.anchor,
                        "subject": parsed.subject,
                        "predicate": parsed.predicate,
                        "lim": _ROUTE_LIMIT,
                        **window_params,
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
                    {_EVENT_JOIN}
                    {_SALIENCE_JOIN}
                    {_STATS_JOIN}
                    WHERE assertion_search MATCH :q AND {_ANSWERABLE} {_SCOPE}
                      {window_clause}
                    ORDER BY {order_for_route("fts_literal")}
                    LIMIT :lim
                    """,
                    {
                        "q": literal_query,
                        "subject": parsed.subject,
                        "predicate": parsed.predicate,
                        "lim": _ROUTE_LIMIT,
                        **window_params,
                    },
                )
            )
        if parsed.predicate_only or (
            parsed.subject is not None and parsed.predicate is not None
        ):
            status_filter = _HISTORICAL if _TIME_ORDER.search(policy_text) else _ANSWERABLE
            routes.append(
                (
                    "user_predicate",
                    f"""
                    SELECT {_COLUMNS} FROM assertions a
                    {_EVENT_JOIN}
                    {_SALIENCE_JOIN}
                    {_STATS_JOIN}
                    WHERE {status_filter} AND a.subject = 'user' AND a.predicate = :predicate
                      {window_clause}
                    ORDER BY {order_for_route("user_predicate")}
                    LIMIT :lim
                    """,
                    {"predicate": parsed.predicate, "lim": _ROUTE_LIMIT, **window_params},
                )
            )
        for route, statement, params in routes:
            rows = (await conn.execute(text(statement), params)).mappings().all()
            for route_rank, row in enumerate(rows, start=1):
                values = dict(row)
                fts_rank = values.pop("fts_rank", None)
                candidate = candidates.get(row["id"])
                if candidate is None:
                    values["confidence"] = float(values["confidence"])
                    salience_present = bool(values.pop("salience_present", 0))
                    salience_basis = values.pop("salience_basis", None)
                    salience_status = values.pop("salience_status", None)
                    candidate = candidates[row["id"]] = _Candidate(
                        Assertion(**values),
                        salience_present=salience_present,
                        salience_basis=(
                            str(salience_basis) if salience_basis is not None else None
                        ),
                        salience_status=(
                            str(salience_status) if salience_status is not None else None
                        ),
                    )
                candidate.routes.add(route)
                candidate.route_ranks[route] = route_rank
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
            candidate.rank_signals = {
                signal.name: float(signal.score(assertion)) for signal in signals
            }
            if any(not math.isfinite(value) for value in candidate.rank_signals.values()):
                raise ValueError("ranking signals must return finite scores")
        base_ranked = sorted(
            candidates.values(),
            key=lambda candidate: (
                -candidate.score,
                -candidate.assertion.confidence,
                *_recency_key(candidate),
                candidate.assertion.id,
            ),
        )
        base_ranks = {
            candidate.assertion.id: rank for rank, candidate in enumerate(base_ranked, 1)
        }
        ranked = base_ranked
        signal_stage_ranks: dict[str, dict[str, int]] = {}
        prefix_signals: list[RankingSignal] = []
        for signal in signals:
            prefix_signals.append(signal)
            ranked = sorted(
                candidates.values(),
                key=lambda candidate: (
                    -candidate.score,
                    *(-candidate.rank_signals[item.name] for item in prefix_signals),
                    -candidate.assertion.confidence,
                    *_recency_key(candidate),
                    candidate.assertion.id,
                ),
            )
            signal_stage_ranks[signal.name] = {
                candidate.assertion.id: rank for rank, candidate in enumerate(ranked, 1)
            }
        eligible = [c.assertion for c in ranked if c.eligible]
        # Reuse the already-parsed reading: re-parsing policy_text here would
        # drop object_scope, granularity and qualifier the rewrite supplied.
        selected = _facts_for_parsed(parsed, time_scope, eligible)[:bounded_limit]
        diagnosis = _diagnosis_for(
            parsed,
            predicate_row_count=sum(
                1
                for candidate in candidates.values()
                if parsed.predicate is not None
                and candidate.assertion.predicate == parsed.predicate
                and (
                    parsed.subject is None
                    or candidate.assertion.subject == parsed.subject
                )
            ),
            answerable_row_count=sum(
                1 for candidate in candidates.values() if candidate.eligible
            ),
        )
        reranked_ranks = {
            candidate.assertion.id: rank for rank, candidate in enumerate(ranked, 1)
        }
        selected_ranks = {assertion.id: rank for rank, assertion in enumerate(selected, 1)}
        purpose = _trace_purpose(policy_text, parsed, selected)
        trace = [
            {
                "id": c.assertion.id,
                "source_evidence_id": c.assertion.source_evidence_id,
                "routes": sorted(c.routes),
                "stage_ranks": {
                    "routes": dict(c.route_ranks),
                    "baseline": base_ranks[c.assertion.id],
                    "signals": {
                        name: ranks[c.assertion.id]
                        for name, ranks in signal_stage_ranks.items()
                    },
                    "reranked": reranked_ranks[c.assertion.id],
                    "selected": selected_ranks.get(c.assertion.id),
                },
                "fts_rank": c.fts_rank,
                "scores": c.scores,
                "rank_signals": c.rank_signals,
                "event_time": c.assertion.event_time,
                "salience": {
                    "present": c.salience_present,
                    "level": c.assertion.importance_level,
                    "basis": c.salience_basis,
                    "status": c.salience_status,
                },
                "score": c.score,
                "eligible": c.eligible,
                "filter_reason": None if c.eligible else _filter_reason(c, parsed),
                "candidate_kind": "time" if _TIME_ORDER.search(policy_text) else "fact",
            }
            for c in ranked
        ]
        trace_id: str | None = None
        if trace_mode == "persist":
            trace_id = str(uuid.uuid4())
            selected_at = datetime.now(UTC).isoformat()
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
                    "created_at": selected_at,
                },
            )
            # 提取加固与痕迹同事务：只有真正选入上下文的断言计数，
            # 预览/评测（trace_mode 非 persist）不产生加固。
            for assertion in selected:
                await conn.execute(
                    text(
                        """
                        INSERT INTO assertion_retrieval_stats
                            (assertion_id, selected_count, last_selected_at)
                        VALUES (:id, 1, :at)
                        ON CONFLICT(assertion_id) DO UPDATE SET
                            selected_count = selected_count + 1,
                            last_selected_at = excluded.last_selected_at
                        """
                    ),
                    {"id": assertion.id, "at": selected_at},
                )
    # The runtime merges its context-candidate block into the trace this call
    # just wrote. Returning the id keeps that merge targeted instead of making
    # the caller re-discover "the newest trace" with an extra read-modify-write.
    return RetrievalResult(
        selected=tuple(selected), trace_id=trace_id, diagnosis=diagnosis
    )


async def _retrieve_assertions_with_prefetch_policy(
    engine: AsyncEngine,
    query: str,
    limit: int = 8,
    *,
    interpreted_as: str | None = None,
    object_hint: str | None = None,
    object_scope: str | None = None,
    ranking_signals: tuple[RankingSignal, ...] | None = None,
    trace_mode: RetrievalTraceMode = "persist",
    prefetch_policy: CandidatePrefetchPolicy,
    prefetch_registry: CandidatePrefetchRegistry | None = None,
    time_window: dict[str, float] | None = None,
) -> tuple[list[Assertion], str | None]:
    """Compatibility seam for deterministic route-pool comparisons."""

    result = await _retrieve_assertions_with_prefetch_policy_result(
        engine,
        query,
        limit,
        interpreted_as=interpreted_as,
        object_hint=object_hint,
        object_scope=object_scope,
        ranking_signals=ranking_signals,
        trace_mode=trace_mode,
        prefetch_policy=prefetch_policy,
        prefetch_registry=prefetch_registry,
        time_window=time_window,
    )
    return list(result.selected), result.trace_id
