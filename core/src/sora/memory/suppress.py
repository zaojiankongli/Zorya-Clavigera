from __future__ import annotations

SUPPRESS_MARKERS = ("不要再提", "别再提", "不要提", "别提了", "忘了这件事")


def suppression_topic(text: str) -> str | None:
    body = text.strip()
    for marker in SUPPRESS_MARKERS:
        index = body.find(marker)
        if index < 0:
            continue
        topic = body[index + len(marker) :].strip(" ，,。！!？?\t")
        return topic or body
    return None