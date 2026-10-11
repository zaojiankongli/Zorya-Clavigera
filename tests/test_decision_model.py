"""System One decision-model port and the C2 query-intent wiring.

Design: docs/compose/spec/system-one-classifier-20261011.md. The port is
zero-provider by default (DisabledDecision returns None, every caller keeps
rule behavior); the Clef adapter activates only with SORA_DECISION_* settings.
The wiring is rules-first: the decision model is consulted only after lexical
parse AND prototype matching both declined the query.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.application.conversation import ConversationStore
from sora.cognition.query_intent import QueryIntent, time_scope_of
from sora.cognition.store import CognitionStore
from sora.ports.decision import (
    ClefDecision,
    DecisionQuestion,
    DisabledDecision,
    build_decision,
    decision_settings_from_env,
)
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

# ---------------------------------------------------------------------------
# Port: DisabledDecision and settings resolution
# ---------------------------------------------------------------------------


async def test_disabled_decision_returns_none() -> None:
    assert await DisabledDecision().decide("state", []) is None


def test_settings_absent_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "SORA_DECISION_PROFILE",
        "SORA_CLEF_ACCOUNT_ID",
        "SORA_CLEF_API_TOKEN",
        "SORA_CLEF_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)
    assert decision_settings_from_env() is None
    assert isinstance(build_decision(), DisabledDecision)


def test_settings_profile_without_token_stays_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SORA_DECISION_PROFILE", "clef-flash")
    monkeypatch.delenv("SORA_CLEF_ACCOUNT_ID", raising=False)
    monkeypatch.delenv("SORA_CLEF_API_TOKEN", raising=False)
    assert decision_settings_from_env() is None


def test_settings_complete_builds_clef(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SORA_DECISION_PROFILE", "clef-flash")
    monkeypatch.setenv("SORA_CLEF_ACCOUNT_ID", "acc")
    monkeypatch.setenv("SORA_CLEF_API_TOKEN", "tok")
    monkeypatch.delenv("SORA_CLEF_MODEL", raising=False)
    settings = decision_settings_from_env()
    assert settings is not None
    assert settings["model"] == "clef-flash"  # default model
    model = build_decision()
    assert isinstance(model, ClefDecision)


# ---------------------------------------------------------------------------
# Clef adapter: request shape, response parsing, failure fallback
# ---------------------------------------------------------------------------


def _transport(recorder: list[httpx.Request], response_json: Any) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        recorder.append(request)
        return httpx.Response(200, json=response_json)

    return httpx.MockTransport(handler)


def _choice() -> DecisionQuestion:
    return {
        "kind": "choice",
        "question": "哪类？",
        "options": ["likes", "none"],
        "description": "likes=喜欢",
    }


async def test_clef_request_shape_and_parse() -> None:
    requests: list[httpx.Request] = []
    transport = _transport(
        requests, {"result": [{"probabilities": [0.91, 0.09]}]}
    )
    model = ClefDecision(
        account_id="acc123", api_token="secret-token", transport=transport
    )
    answer = await model.decide("我平时爱来点什么喝的", [_choice()])
    assert answer == [[0.91, 0.09]]
    request = requests[0]
    # Token is a header, never a URL component.
    assert "secret-token" not in str(request.url)
    assert request.headers["Authorization"] == "Bearer secret-token"
    body = json.loads(request.content.decode("utf-8"))
    assert body["state"] == "我平时爱来点什么喝的"
    assert body["questions"][0]["options"] == ["likes", "none"]
    await model.aclose()


async def test_clef_accepts_option_keyed_response() -> None:
    requests: list[httpx.Request] = []
    transport = _transport(requests, [{"likes": 0.8, "none": 0.2}])
    model = ClefDecision(account_id="a", api_token="t", transport=transport)
    assert await model.decide("s", [_choice()]) == [[0.8, 0.2]]
    await model.aclose()


async def test_clef_http_failure_falls_back_to_none() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    model = ClefDecision(
        account_id="a", api_token="t", transport=httpx.MockTransport(handler)
    )
    assert await model.decide("s", [_choice()]) is None
    await model.aclose()


async def test_clef_unparseable_response_is_none_not_a_guess() -> None:
    requests: list[httpx.Request] = []
    transport = _transport(requests, {"result": [{"unexpected": 1}]})
    model = ClefDecision(account_id="a", api_token="t", transport=transport)
    assert await model.decide("s", [_choice()]) is None
    await model.aclose()


# ---------------------------------------------------------------------------
# Wiring: rules-first, byte-identical fallback, provider intent
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "state.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


class _Model:
    profile_id = "offline-v1"
    supports_tools = False

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def stream(self, *, system, history, user_text, tools=None):
        self.calls.append({"system": system})
        yield type("C", (), {"text": "好。", "done": True})()


class _CountingDecision:
    """Records every decide() call and returns a scripted answer."""

    profile_id = "counting"

    def __init__(self, answer: list[list[float]] | None) -> None:
        self.answer = answer
        self.calls: list[tuple[str, list[DecisionQuestion]]] = []

    async def decide(
        self, state: str, questions: list[DecisionQuestion]
    ) -> list[list[float]] | None:
        self.calls.append((state, questions))
        return self.answer


async def _make_runs(engine: AsyncEngine, decision: Any) -> RunController:
    store = ConversationStore(engine)
    await store.ensure_schema()
    return RunController(
        store, _Model(), _noop_emit, cognition=CognitionStore(engine), decision=decision
    )


async def _noop_emit(_kind: str, _payload: dict) -> None:
    return None


async def test_rules_resolved_query_never_calls_decision(engine: AsyncEngine) -> None:
    """A lexical hit must cost zero decision-model calls.

    「我喜欢咖啡吗」 carries the explicit 喜欢 cue, so the lexical parse
    resolves a predicate and the rewrite gate itself returns False -- the
    decision model is structurally unreachable for such queries.
    """
    decision = _CountingDecision(None)
    runs = await _make_runs(engine, decision)
    intent = await runs._rewrite_query("我喜欢咖啡吗", "disabled")
    assert intent is None, "lexical hit should decline the rewrite entirely"
    assert decision.calls == [], "rules-resolved query reached the decision model"


async def test_disabled_decision_is_byte_identical_with_no_intent(
    engine: AsyncEngine,
) -> None:
    """Model absent + rules decline: rewrite stays None (pre-port behavior)."""
    runs = await _make_runs(engine, DisabledDecision())
    assert await runs._rewrite_query("随便说说吧", "disabled") is None


async def test_low_probability_declines_rewrite(engine: AsyncEngine) -> None:
    """A weak GUESS must not drive retrieval: if the best non-none option is
    below the threshold, the rewrite stays None even though some option won.
    (Regression shape: an earlier version scripted none as the winner, which
    never reached the threshold check and let a threshold mutation survive.)"""
    decision = _CountingDecision(None)

    async def scripted(state: str, questions: list[DecisionQuestion]) -> Any:
        options = questions[0]["options"]
        probs = [0.01] * len(options)
        probs[options.index("likes")] = 0.3  # wins, but below 0.6
        return [probs]

    decision.decide = scripted  # type: ignore[method-assign]
    runs = await _make_runs(engine, decision)
    assert await runs._rewrite_query("平日里都好哪口", "disabled") is None


async def test_provider_intent_produced_with_prototype_canonical(
    engine: AsyncEngine,
) -> None:
    decision = _CountingDecision(None)
    # Script per-option probabilities for the real option list the wiring
    # builds: mark "likes" strongest, "none" not winning.
    async def scripted(state: str, questions: list[DecisionQuestion]) -> Any:
        options = questions[0]["options"]
        probs = [0.05] * len(options)
        probs[options.index("likes")] = 0.85
        return [probs]

    decision.decide = scripted  # type: ignore[method-assign]
    runs = await _make_runs(engine, decision)
    # No lexical cue and no prototype token: the exact long-tail shape the
    # fallback exists for.
    intent = await runs._rewrite_query("平日里都好哪口", "disabled")
    assert isinstance(intent, QueryIntent)
    assert intent.source == "provider"
    assert intent.predicate == "likes"
    assert intent.answerability == "candidate"
    assert intent.confidence == pytest.approx(0.85)
    # Canonical query is the prototype's stable text, never the raw query.
    assert intent.canonical_query == "喜欢的东西是什么"
    assert "喝的" not in (intent.canonical_query or "")


async def test_none_option_blocks_rewrite(engine: AsyncEngine) -> None:
    decision = _CountingDecision(None)

    async def scripted(state: str, questions: list[DecisionQuestion]) -> Any:
        options = questions[0]["options"]
        probs = [0.05] * len(options)
        probs[options.index("none")] = 0.9
        return [probs]

    decision.decide = scripted  # type: ignore[method-assign]
    runs = await _make_runs(engine, decision)
    assert await runs._rewrite_query("今天天气怎么样", "disabled") is None


def test_time_scope_of_matches_lexicon_semantics() -> None:
    assert time_scope_of("以前喜欢什么") == "earliest"
    assert time_scope_of("现在喜欢什么") == "current"
    assert time_scope_of("喜欢什么") == "any"
