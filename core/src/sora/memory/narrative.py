from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class NarrativeRecord:
    theme: str
    summary: str
    item_ids: tuple[str, ...]


def build_narrative(
    theme: str, texts: list[str], item_ids: list[str]
) -> NarrativeRecord:
    joined = " / ".join(text for text in texts if text).strip()[:2000]
    return NarrativeRecord(
        theme=theme,
        summary=joined or "未命名情节",
        item_ids=tuple(item_ids),
    )
