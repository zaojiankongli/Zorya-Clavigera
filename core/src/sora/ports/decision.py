"""System One decision-model port: fast calibrated classification.

Design: docs/compose/spec/system-one-classifier-20261011.md. The companion's
main ConversationModel is System 2 (slow, generative); a decision model is
System One in the Kahneman sense promoted by Typesafe AI's "System One Model"
category (Jev) and Cloudflare's Clef decision-model family: state in, one
calibrated probability per option out, no free text. Sora uses it strictly as
a fallback after deterministic rules fail -- rules decide what they can, the
decision model only catches the Chinese-colloquial long tail rules cannot
enumerate (the Hermes 21 reading's "never hand the deterministic to a model",
inverted only where determinism is already lost).

Zero-provider discipline: the default implementation never connects; the Clef
adapter exists only when ``SORA_DECISION_*`` env/provider-env settings are
present. Keys ride the existing DPAPI provider-env allowlist and never enter
URLs or logs.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Literal, Protocol, TypedDict

import httpx

from sora.config import provider_env_file_settings

logger = logging.getLogger(__name__)

DecisionQuestionKind = Literal["choice", "score"]


class DecisionQuestion(TypedDict, total=False):
    """One typed question, aligned with the System One API shape.

    ``kind`` defaults to "choice": a closed option set with one probability
    per option. "score" asks for a scalar in [0, 1]. Questions are data, not
    prompts: the model sees the option strings and descriptions verbatim.
    """

    kind: DecisionQuestionKind
    question: str
    options: list[str]
    description: str


class DecisionModel(Protocol):
    """Fast calibrated classifier for bounded questions.

    ``decide`` returns, per question, a list of probabilities aligned with
    ``options`` (or a single-element list for scores), or ``None`` when no
    usable decider is available -- callers fall back to rules on ``None``,
    which is the honest offline shape, not an error.
    """

    profile_id: str

    async def decide(
        self, state: str, questions: list[DecisionQuestion]
    ) -> list[list[float]] | None: ...


class DisabledDecision:
    """Zero-provider default: no decider, callers keep rule behavior."""

    profile_id = "disabled"

    async def decide(
        self, _state: str, _questions: list[DecisionQuestion]
    ) -> list[list[float]] | None:
        return None


def decision_settings_from_env() -> dict[str, str] | None:
    """Resolve optional decision-model settings (env > provider-env file).

    Mirrors :func:`sora.ports.embedding.embedding_settings_from_env` so keys
    never have to live in the registry and the settings page / provider-env
    pipeline works unchanged for this provider class.
    """

    file_settings = provider_env_file_settings()

    def pick(name: str) -> str:
        return os.environ.get(name, "") or file_settings.get(name, "")

    profile = pick("SORA_DECISION_PROFILE")
    if profile in ("", "disabled"):
        return None
    account = pick("SORA_CLEF_ACCOUNT_ID")
    token = pick("SORA_CLEF_API_TOKEN")
    model = pick("SORA_CLEF_MODEL") or "clef-flash"
    if not account or not token:
        logger.info(
            "decision profile %r set but Clef account/token missing; "
            "decision model stays disabled",
            profile,
        )
        return None
    return {
        "profile": profile,
        "account_id": account,
        "api_token": token,
        "model": model,
    }


class ClefDecision:
    """Cloudflare Workers AI decision model (Clef family).

    Request shape (Workers AI REST): ``{"state": ..., "questions": [...]}``
    where each question carries its options; the response returns a typed
    result per question with calibrated probabilities. The token is a bearer
    header value -- never logged, never in the URL.
    """

    def __init__(
        self,
        *,
        account_id: str,
        api_token: str,
        model: str = "clef-flash",
        base_url: str = "https://api.cloudflare.com/client/v4",
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_s: float = 5.0,
    ) -> None:
        self._account_id = account_id
        self._api_token = api_token
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._transport = transport
        self._timeout_s = timeout_s
        self._client: httpx.AsyncClient | None = None
        self.profile_id = f"clef:{model}"

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            # trust_env=False：与 media_fetch/recognizer 同一纪律。
            kwargs: dict[str, Any] = {"timeout": self._timeout_s, "trust_env": False}
            if self._transport is not None:
                kwargs["transport"] = self._transport
            self._client = httpx.AsyncClient(**kwargs)
        return self._client

    async def decide(
        self, state: str, questions: list[DecisionQuestion]
    ) -> list[list[float]] | None:
        payload_questions = []
        for question in questions:
            entry: dict[str, Any] = {
                "kind": question.get("kind", "choice"),
                "question": question.get("question", ""),
            }
            if "options" in question:
                entry["options"] = list(question["options"])
            if "description" in question:
                entry["description"] = question["description"]
            payload_questions.append(entry)
        request_body = {"state": state, "questions": payload_questions}
        try:
            client = await self._get_client()
            response = await client.post(
                f"{self._base_url}/accounts/{self._account_id}/ai/run/@cf/cloudflare/{self._model}",
                headers={
                    "Authorization": f"Bearer {self._api_token}",
                    "Content-Type": "application/json",
                },
                content=json.dumps(request_body, ensure_ascii=False),
            )
            response.raise_for_status()
            data = response.json()
        except Exception:  # noqa: BLE001 - decision failure is rule fallback
            logger.warning(
                "decision model call failed; falling back to rules",
                exc_info=True,
            )
            return None
        return self._parse_response(data, questions)

    @staticmethod
    def _parse_response(
        data: Any, questions: list[DecisionQuestion]
    ) -> list[list[float]] | None:
        """Extract per-question probability lists from a Clef response.

        The exact response envelope differs across API revisions; accept both
        a bare list-of-results and the ``{"result": ...}`` wrapper, and both
        ``probabilities`` rows and option-keyed maps. Anything unrecognized is
        a ``None`` fallback rather than a guess -- a mis-parsed probability is
        worse than no probability.
        """

        results = data.get("result") if isinstance(data, dict) else data
        if not isinstance(results, list) or len(results) != len(questions):
            return None
        out: list[list[float]] = []
        for question, item in zip(questions, results, strict=True):
            if not isinstance(item, dict):
                return None
            probs = item.get("probabilities")
            if isinstance(probs, list) and all(
                isinstance(p, (int, float)) for p in probs
            ):
                out.append([float(p) for p in probs])
                continue
            options = question.get("options")
            if options and all(option in item for option in options):
                try:
                    out.append([float(item[option]) for option in options])
                except (TypeError, ValueError):
                    return None
                continue
            answer = item.get("answer") or item.get("value")
            if question.get("kind", "choice") == "score" and isinstance(
                answer, (int, float)
            ):
                out.append([float(answer)])
                continue
            return None
        return out

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None


def build_decision(
    *, transport: httpx.AsyncBaseTransport | None = None
) -> DecisionModel:
    """Assemble the active decision model; Disabled when unconfigured."""
    settings = decision_settings_from_env()
    if settings is None:
        return DisabledDecision()
    return ClefDecision(
        account_id=settings["account_id"],
        api_token=settings["api_token"],
        model=settings["model"],
        transport=transport,
    )
