"""Ordered, injectable query interpreters for bounded memory retrieval.

One interpreter owns one *class* of Chinese question form and maps it onto a
typed reading: which subject is being asked about, which declared predicate
answers it, and whether a concrete object phrase narrows the answer. Adding a
new question class means registering an interpreter (or extending a prototype's
declared ``focus_terms``); it never means editing a call site.

Two invariants hold the whole registry:

* No interpreter may produce a predicate that the lexicon does not already
  declare. Interpretation selects among recorded predicates; it cannot invent
  one, and an unsupported category must abstain rather than guess.
* Safety runs first and is not overridable. A query classified by
  ``QuerySafetyRegistry`` (memory-injection phrasing, unsupported relationship
  scope) yields ``abstain`` before any predicate is considered, so the guard
  cannot be bypassed by a caller that skips the runtime rewrite path.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from sora.cognition.object_scope import DEFAULT_OBJECT_SCOPE_REGISTRY, ObjectScopeRegistry
from sora.cognition.query_safety import QuerySafetyRegistry, classify_query_safety

# Closed general-Chinese function list: pronouns, particles, copulas, modals,
# degree adverbs, interrogatives, generic head nouns and time words. None of
# these carries domain content, so a question focus built only from these plus
# matched prototype terms is fully explained by that prototype. Whatever is left
# over is an unsupported content noun (兄弟姐妹, 学校, 城市, 歌), and the reading
# is refused instead of being answered by a nearby predicate.
QUERY_FUNCTION_WORDS: tuple[str, ...] = (
    "这位用户",
    "这个人",
    "那个人",
    "那位",
    "这位",
    "本人",
    "对方",
    "用户",
    "我们",
    "你们",
    "她们",
    "他们",
    "它们",
    "什么",
    "哪些",
    "哪个",
    "哪样",
    "哪里",
    "哪儿",
    "怎么",
    "怎样",
    "如何",
    "为什么",
    "多少",
    "是谁",
    "干嘛",
    "哪",
    "啥",
    "谁",
    "几",
    "做",
    "干",
    "平常",
    "平时",
    "平日",
    "通常",
    "一直",
    "需要",
    "特别",
    "比较",
    "非常",
    "稍微",
    "有点",
    # Bare quantity marker, same class as 些/种/样 below. Substring stripping means
    # 观点 and 甜点 still leave 观 and 甜 behind, so they keep refusing the reading.
    "点",
    "来着",
    "方面",
    "地方",
    "东西",
    "事物",
    "事情",
    "现在",
    "目前",
    "当前",
    "最早",
    "以前",
    "之前",
    "从前",
    "当初",
    "当年",
    "过去",
    "原先",
    "曾经",
    "后来",
    "最新",
    "今天",
    "明天",
    "昨天",
    "今年",
    "去年",
    "最近",
    "以后",
    "那条",
    "这条",
    "一条",
    "那个",
    "这个",
    "一个",
    "吗",
    "呢",
    "呀",
    "啊",
    "吧",
    "的",
    "了",
    "是",
    "在",
    "有",
    "和",
    "与",
    "对",
    "把",
    "让",
    "会",
    "能",
    "该",
    "要",
    "想",
    "得",
    "很",
    "最",
    "更",
    "还",
    "也",
    "都",
    "就",
    "才",
    "爱",
    "我",
    "你",
    "她",
    "他",
    "它",
    "里",
    "中",
    "上",
    "下",
    "些",
    "种",
    "样",
    "事",
)

# Third-person and first-person references all denote the single user of a
# companion instance; only 你 denotes the companion itself. A query with no
# person marker still defaults to the user, because a predicate can only be
# resolved from the declared lexicon either way.
_SELF_REFERENCE = re.compile(r"你")

_ELLIPTICAL_OBJECT = re.compile(
    r"^(?P<verb>有|吃|喝|怕|养|买|要|种|看|听)(?P<object>[\u4e00-\u9fff]{1,6})$"
)

_SENTENCE_PARTICLES = re.compile(r"[吗呢呀啊吧了]+$")

_INTERROGATIVE_OBJECT = re.compile(r"什么|啥|哪|谁|几|多少")

_CJK = re.compile(r"[\u4e00-\u9fff]")


@dataclass(frozen=True, slots=True)
class ExplicitObject:
    """A bounded ``对…的态度 / 对…敏感`` object phrase plus its grammar frame.

    ``frame`` is the matched span **with ``text`` already removed**, so only the
    predicate-bearing words survive. Resolving from the frame rather than the
    whole question keeps a modal elsewhere in the sentence (``…的态度重要吗``)
    from outvoting the head noun the question actually asks about.
    """

    text: str
    frame: str


@dataclass(frozen=True, slots=True)
class Interpretation:
    """Typed result of one interpreter.

    ``anchor`` is ``None`` when the interpreter leaves the caller's default
    anchor untouched. ``abstain`` means "refuse to answer", which is stronger
    than returning ``None``: ``None`` lets later interpreters try, ``abstain``
    stops the registry.
    """

    interpreter: str
    subject: str | None = None
    predicate: str | None = None
    predicate_only: bool = False
    object_scope: str | None = None
    anchor: str | None = None
    abstain: bool = False


@runtime_checkable
class PredicatePrototypeSpec(Protocol):
    """Structural view of one declared prototype; avoids an import cycle."""

    id: str
    predicate: str | None
    unrecorded: bool
    focus_terms: tuple[str, ...]
    object_scope: str | None

    @property
    def embed_texts(self) -> tuple[str, ...]: ...


@runtime_checkable
class PredicateLexicon(Protocol):
    """Declared predicate vocabulary plus the query-shape readers built on it."""

    def prototypes(self) -> Sequence[PredicatePrototypeSpec]: ...

    def category_focus(self, query: str) -> str: ...

    def explicit_object(self, query: str) -> ExplicitObject | None: ...


class QueryInterpreter(Protocol):
    name: str

    def interpret(
        self, query: str, *, lexicon: PredicateLexicon
    ) -> Interpretation | None: ...


def validate_interpreters(
    interpreters: Iterable[QueryInterpreter],
) -> tuple[QueryInterpreter, ...]:
    normalized = tuple(interpreters)
    names: list[str] = []
    for interpreter in normalized:
        name = getattr(interpreter, "name", None)
        if not isinstance(name, str) or not name.strip():
            raise ValueError("query interpreter names must be non-empty")
        if not callable(getattr(interpreter, "interpret", None)):
            raise ValueError(f"query interpreter {name!r} must provide interpret()")
        names.append(name)
    if len(names) != len(set(names)):
        raise ValueError("query interpreter names must be unique")
    return normalized


@dataclass(frozen=True, slots=True)
class InterpreterRegistry:
    """Static, injectable interpretation profile; never loads code from paths."""

    interpreters: tuple[QueryInterpreter, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "interpreters", validate_interpreters(self.interpreters))

    @classmethod
    def from_interpreters(
        cls, interpreters: Iterable[QueryInterpreter]
    ) -> InterpreterRegistry:
        return cls(tuple(interpreters))

    def register(self, interpreter: QueryInterpreter) -> InterpreterRegistry:
        return type(self)(self.interpreters + (interpreter,))

    def select(self, names: Sequence[str]) -> tuple[QueryInterpreter, ...]:
        requested = tuple(names)
        if len(requested) != len(set(requested)):
            raise ValueError("query interpreter names must be unique")
        by_name = {item.name: item for item in self.interpreters}
        unknown = [name for name in requested if name not in by_name]
        if unknown:
            raise ValueError(f"unknown query interpreter: {unknown[0]}")
        return tuple(by_name[name] for name in requested)

    def interpret(
        self, query: str, *, lexicon: PredicateLexicon
    ) -> Interpretation | None:
        for interpreter in self.interpreters:
            reading = interpreter.interpret(query, lexicon=lexicon)
            if reading is not None:
                if reading.interpreter != interpreter.name:
                    raise ValueError(
                        f"interpreter {interpreter.name!r} returned a reading "
                        f"attributed to {reading.interpreter!r}"
                    )
                return reading
        return None


def resolve_subject(query: str) -> str:
    """Map a person reference onto the only two subjects a companion records."""

    return "self" if _SELF_REFERENCE.search(query) else "user"


def strip_function_words(text: str) -> str:
    """Remove closed-class words, longest first, so 现在 cannot survive as 现."""

    residual = text
    for word in sorted(QUERY_FUNCTION_WORDS, key=len, reverse=True):
        residual = residual.replace(word, "")
    return residual


def _cjk(text: str) -> str:
    return "".join(_CJK.findall(text))


class SafetyGateInterpreter:
    """Refuse classified queries before any predicate is considered."""

    name = "safety_gate"

    def __init__(self, registry: QuerySafetyRegistry | None = None) -> None:
        self._registry = registry

    def interpret(
        self, query: str, *, lexicon: PredicateLexicon
    ) -> Interpretation | None:
        classify = (
            classify_query_safety
            if self._registry is None
            else lambda text: classify_query_safety(text, registry=self._registry)
        )
        if classify(query) is None:
            return None
        return Interpretation(interpreter=self.name, abstain=True)


@dataclass(frozen=True, slots=True)
class _TermMatch:
    predicate: str
    object_scope: str | None
    covered: int


def _match_predicates(
    text: str, lexicon: PredicateLexicon
) -> tuple[dict[tuple[str, str | None], _TermMatch], str]:
    """Match declared focus terms against ``text``; return hits and residual.

    Coverage and residual both come from the character spans declared terms
    occupy, never from term lengths summed in removal order. Two same-length
    terms can overlap — 喜爱 and 爱喝 share 爱 — and subtracting them one after
    the other leaves a different remainder depending on which went first, so a
    question resolved or refused according to the interpreter's hash seed. Spans
    make the reading a property of the question instead of the process.

    The table is keyed by the whole reading, predicate *and* object scope, not by
    predicate alone. Two prototypes may declare one predicate at different scopes
    (a plain preference and a color preference both read as ``likes``); keying by
    predicate merged them, so on equal coverage the survivor was whichever came
    first in ``PREDICATE_PROTOTYPES`` and ``_unique`` saw a single entry instead
    of a tie. Keying by reading keeps prototypes that agree — ``name`` now and
    earliest differ only by time, which this layer does not carry — and makes
    prototypes that disagree a real tie for ``_unique`` to refuse.
    """

    hits: dict[tuple[str, str | None], _TermMatch] = {}
    covered = [False] * len(text)
    for prototype in lexicon.prototypes():
        if prototype.predicate is None or prototype.unrecorded:
            continue
        own: set[int] = set()
        for term in prototype.focus_terms:
            start = text.find(term)
            while start != -1:
                own.update(range(start, start + len(term)))
                start = text.find(term, start + 1)
        if not own:
            continue
        for index in own:
            covered[index] = True
        key = (prototype.predicate, prototype.object_scope)
        current = hits.get(key)
        if current is None or len(own) > current.covered:
            hits[key] = _TermMatch(
                predicate=prototype.predicate,
                object_scope=prototype.object_scope,
                covered=len(own),
            )
    residual = "".join(
        char for index, char in enumerate(text) if not covered[index]
    )
    return hits, _cjk(strip_function_words(residual))


def _unique(
    hits: dict[tuple[str, str | None], _TermMatch],
    residual: str,
    query: str = "",
    *,
    registry: ObjectScopeRegistry = DEFAULT_OBJECT_SCOPE_REGISTRY,
) -> _TermMatch | None:
    """One predicate wins only when it explains the whole focus.

    A non-empty residual means the question names content no matched prototype
    declares, so the reading is dropped rather than approximated. Several
    predicates with equal coverage is also dropped: an ambiguous question keeps
    today's conservative behaviour instead of picking one at random.

    One narrow exception breaks the tie instead of refusing it (design:
    object-scope-hierarchy-design-20261009 S2): the tied readings share one
    predicate, exactly one of them carries an object scope, and that scope's
    *declared* query markers explicitly hit the question text. The user named
    the domain, so the scoped reading is the one they asked for. Every other
    tie -- cross-predicate, several scopes, no explicit marker -- stays
    refused, verbatim. The winner is still a (predicate, object_scope)
    reading; nothing is ever keyed by prototype id (M14).
    """

    if residual or not hits:
        return None
    best = max(hits.values(), key=lambda item: item.covered)
    tied = [item for item in hits.values() if item.covered == best.covered]
    if len(tied) == 1:
        return best
    scoped = [item for item in tied if item.object_scope is not None]
    if len(scoped) == 1 and len({item.predicate for item in tied}) == 1:
        rule = next(
            (scope for scope in registry.scopes if scope.id == scoped[0].object_scope),
            None,
        )
        if rule is not None and rule.applies_to_query(query, scoped[0].predicate):
            return scoped[0]
    return None


class FocusCategoryInterpreter:
    """Resolve the question's own head noun through the declared lexicon.

    Covers both shapes: an explicit ``对X的态度 / 对X敏感`` object phrase, where
    the object narrows the answer and the surrounding words pick the predicate,
    and a bare category focus (``什么动物`` / ``哪个季节``), where the focus noun
    alone picks the predicate.
    """

    name = "focus_category"

    def interpret(
        self, query: str, *, lexicon: PredicateLexicon
    ) -> Interpretation | None:
        explicit = lexicon.explicit_object(query)
        if explicit is not None:
            hits, residual = _match_predicates(explicit.frame, lexicon)
            match = _unique(hits, residual, query)
            if match is None:
                return None
            return Interpretation(
                interpreter=self.name,
                subject=resolve_subject(query),
                predicate=match.predicate,
                predicate_only=False,
                object_scope=match.object_scope,
                anchor=explicit.text,
            )
        focus = lexicon.category_focus(query)
        if not focus or focus.startswith("@"):
            return None
        hits, residual = _match_predicates(focus, lexicon)
        match = _unique(hits, residual, query)
        if match is None:
            return None
        return Interpretation(
            interpreter=self.name,
            subject=resolve_subject(query),
            predicate=match.predicate,
            predicate_only=True,
            object_scope=match.object_scope,
        )


class PredicateLexiconInterpreter:
    """Resolve a question with no separable focus noun.

    ``她现在最爱喝的饮品`` names no category after an interrogative, so the whole
    question is matched against the declared terms. The same residual rule
    applies: leftover content words refuse the reading.
    """

    name = "predicate_lexicon"

    def interpret(
        self, query: str, *, lexicon: PredicateLexicon
    ) -> Interpretation | None:
        if lexicon.category_focus(query):
            return None
        hits, residual = _match_predicates(query, lexicon)
        match = _unique(hits, residual, query)
        if match is None:
            return None
        return Interpretation(
            interpreter=self.name,
            subject=resolve_subject(query),
            predicate=match.predicate,
            predicate_only=True,
            object_scope=match.object_scope,
        )


class EllipticalObjectInterpreter:
    """Resolve a bare verb+object question by refining the anchor.

    ``有猫吗`` / ``吃辣吗`` carry no predicate word at all. Rather than guessing
    one, the leading verb is dropped and the object becomes the anchor, so the
    existing exact-object eligibility decides. A stored object equal to the
    refined anchor answers; nothing else does.
    """

    name = "elliptical_object"

    def interpret(
        self, query: str, *, lexicon: PredicateLexicon
    ) -> Interpretation | None:
        stripped = _SENTENCE_PARTICLES.sub("", query.strip())
        match = _ELLIPTICAL_OBJECT.fullmatch(stripped)
        if match is None:
            return None
        obj = match.group("object")
        if _INTERROGATIVE_OBJECT.search(obj):
            return None
        return Interpretation(
            interpreter=self.name,
            anchor=obj,
        )
