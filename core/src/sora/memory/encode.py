from __future__ import annotations

import re

from sora.cognition.vocabulary import language_terms
from sora.memory.contract import MemoryCandidate, MemoryEvent

_FACT_PATTERNS: tuple[tuple[str, str], ...] = (
    ("喜欢", "喜欢"),
    ("讨厌", "讨厌"),
    ("爱吃", "喜欢"),
    ("不吃", "不吃"),
    ("习惯", "习惯"),
)
#: 情绪线索。唯一声明在 vocabulary 模块的 language resources。
_EMOTION_MARKERS = language_terms("emotion")
_PLAN_MARKERS = ("明天", "后天", "下周", "以后", "计划", "打算", "要")
_RELATIONSHIP_MARKERS = ("答应", "约定", "说好", "以后", "别告诉", "秘密")


def encode_text(event: MemoryEvent) -> list[MemoryCandidate]:
    text = str(event.payload.get("text") or "").strip()
    if not text:
        return []
    candidates: list[MemoryCandidate] = []
    for marker, predicate in _FACT_PATTERNS:
        match = re.search(rf"{marker}(.+)$", text)
        if match:
            candidates.append(
                MemoryCandidate(
                    type="fact",
                    scope=event.scope,
                    privacy=event.privacy,
                    claim={
                        "subject": str(event.payload.get("subject") or "用户"),
                        "predicate": predicate,
                        "object": match.group(1).strip(),
                        "value": match.group(1).strip(),
                    },
                    narrative=text,
                    source=event.source,
                    confidence=0.9,
                    decay_profile="fact",
                    extra={"rule": marker},
                )
            )
            break
    if any(marker in text for marker in _EMOTION_MARKERS):
        candidates.append(
            MemoryCandidate(
                type="emotion",
                scope=event.scope,
                privacy=event.privacy,
                claim={
                    "subject": str(event.payload.get("subject") or "用户"),
                    "predicate": "感受",
                    "object": text,
                    "value": text,
                },
                narrative=text,
                source=event.source,
                confidence=0.7,
                decay_profile="emotion",
                extra={"rule": "emotion"},
            )
        )
    if any(marker in text for marker in _PLAN_MARKERS):
        candidates.append(
            MemoryCandidate(
                type="plan",
                scope=event.scope,
                privacy=event.privacy,
                claim={
                    "subject": str(event.payload.get("subject") or "用户"),
                    "predicate": "计划",
                    "object": text,
                    "value": text,
                },
                narrative=text,
                source=event.source,
                confidence=0.7,
                decay_profile="plan",
                extra={"rule": "plan"},
            )
        )
    if any(marker in text for marker in _RELATIONSHIP_MARKERS):
        candidates.append(
            MemoryCandidate(
                type="relationship",
                scope=event.scope,
                privacy=event.privacy,
                claim={
                    "subject": "关系",
                    "predicate": "约定",
                    "object": text,
                    "value": text,
                },
                narrative=text,
                source=event.source,
                confidence=0.8,
                decay_profile="relationship",
                extra={"rule": "relationship"},
            )
        )
    return candidates