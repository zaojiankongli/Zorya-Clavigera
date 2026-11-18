from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class EpisodeDraft:
    scope: str
    title: str
    summary: str
    event_ids: tuple[str, ...]
    occurred_at: datetime
    event_count: int


def build_episode(
    events: list[dict],
    now: datetime,
    scope: str,
    *,
    max_summary_chars: int = 2000,
) -> EpisodeDraft | None:
    texts: list[str] = []
    event_ids: list[str] = []
    for event in events:
        event_ids.append(str(event.get("id") or ""))
        payload = event.get("payload")
        text = ""
        if isinstance(payload, dict):
            text = str(payload.get("text") or payload.get("content") or "").strip()
        elif isinstance(payload, str):
            import json

            try:
                data = json.loads(payload)
            except json.JSONDecodeError:
                data = {}
            text = str(data.get("text") or data.get("content") or "").strip()
        if text:
            texts.append(text)
    if not texts:
        return None
    summary = " / ".join(texts)[:max_summary_chars]
    title = texts[0][:30]
    return EpisodeDraft(
        scope=scope,
        title=title,
        summary=summary,
        event_ids=tuple(event_ids),
        occurred_at=now,
        event_count=len(event_ids),
    )


def should_promote(*, occurrences: int, confidence: float, source_reliable: bool) -> bool:
    if occurrences >= 2 and source_reliable:
        return True
    return confidence >= 0.9 and source_reliable


def build_reflection(episodes: list[dict], *, max_chars: int = 500) -> str:
    titles = [str(item.get("title") or "").strip() for item in episodes]
    titles = [title for title in titles if title]
    if not titles:
        return ""
    return ("最近反复出现的事：" + "、".join(titles[:8]))[:max_chars]