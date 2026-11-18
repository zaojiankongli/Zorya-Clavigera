from __future__ import annotations

import math
from enum import StrEnum

_HISTORY_MARKERS = ("以前", "上次", "那天", "之前", "过去", "曾经")
_RELATIONSHIP_MARKERS = ("答应", "约定", "关系", "我们", "别告诉", "秘密")
_PLAN_MARKERS = ("明天", "后天", "下周", "计划", "打算", "要")
_FEELING_MARKERS = ("感觉", "难过", "开心", "累", "生气", "害怕", "委屈")
_FACT_MARKERS = ("是谁", "什么", "哪里", "哪一", "多少", "吗", "?")


class QueryIntent(StrEnum):
    FACT = "fact"
    HISTORY = "history"
    RELATIONSHIP = "relationship"
    PLAN = "plan"
    FEELING = "feeling"
    UNKNOWN = "unknown"


def classify_intent(text: str) -> str:
    body = text.strip()
    if not body:
        return QueryIntent.UNKNOWN.value
    if any(marker in body for marker in _HISTORY_MARKERS):
        return QueryIntent.HISTORY.value
    if any(marker in body for marker in _RELATIONSHIP_MARKERS):
        return QueryIntent.RELATIONSHIP.value
    if any(marker in body for marker in _PLAN_MARKERS):
        return QueryIntent.PLAN.value
    if any(marker in body for marker in _FEELING_MARKERS):
        return QueryIntent.FEELING.value
    if any(marker in body for marker in _FACT_MARKERS):
        return QueryIntent.FACT.value
    return QueryIntent.UNKNOWN.value


def _tokens(text: str) -> set[str]:
    lowered = text.lower()
    result: set[str] = set()
    for word in lowered.split():
        if word:
            result.add(word)
    chinese = [ch for ch in lowered if "\u4e00" <= ch <= "\u9fff"]
    for index in range(len(chinese) - 1):
        result.add(chinese[index] + chinese[index + 1])
    return result


def rerank(rows: list[dict], intent: str) -> list[dict]:
    intent_type = {
        QueryIntent.HISTORY.value: "episode",
        QueryIntent.RELATIONSHIP.value: "relationship",
        QueryIntent.PLAN.value: "plan",
        QueryIntent.FEELING.value: "emotion",
        QueryIntent.FACT.value: "fact",
    }.get(intent)
    for row in rows:
        bonus = 0.2 if intent_type and row["item"].get("type") == intent_type else 0.0
        row["score"] = float(row["score"]) + bonus
    ranked = sorted(rows, key=lambda entry: float(entry["score"]), reverse=True)
    return ranked


def mmr(rows: list[dict], *, budget: int, lambda_: float = 0.7) -> list[dict]:
    selected: list[dict] = []
    remaining = list(rows)
    while remaining and len(selected) < budget:
        if not selected:
            picked = remaining.pop(0)
            selected.append(picked)
            continue
        selected_tokens = set()
        for entry in selected:
            selected_tokens |= _tokens(str(entry["item"].get("narrative") or ""))
        best_index = -1
        best_value = -math.inf
        for index, entry in enumerate(remaining):
            relevance = float(entry["score"])
            candidate_tokens = _tokens(str(entry["item"].get("narrative") or ""))
            overlap = (
                len(candidate_tokens & selected_tokens) / max(1, len(candidate_tokens))
            )
            value = lambda_ * relevance - (1.0 - lambda_) * overlap
            if value > best_value:
                best_value = value
                best_index = index
        selected.append(remaining.pop(best_index))
    return selected


def allocate(rows: list[dict], *, budget: int) -> list[dict]:
    quotas = {"fact": 0.4, "episode": 0.3, "relationship": 0.2, "self": 0.1}
    selected: list[dict] = []
    used: dict[str, int] = {kind: 0 for kind in quotas}
    for kind, ratio in quotas.items():
        limit = max(1, int(round(budget * ratio)))
        for entry in rows:
            if len(selected) >= budget:
                return selected
            if entry["item"].get("type") != kind:
                continue
            if used[kind] >= limit:
                continue
            if entry in selected:
                continue
            selected.append(entry)
            used[kind] += 1
    for entry in rows:
        if len(selected) >= budget:
            break
        if entry not in selected:
            selected.append(entry)
    return selected[:budget]


def retrieve(rows: list[dict], query_text: str, *, budget: int) -> list[dict]:
    intent = classify_intent(query_text)
    ranked = rerank(rows, intent)
    diversified = mmr(ranked, budget=budget)
    return allocate(diversified, budget=budget)