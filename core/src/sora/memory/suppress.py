from __future__ import annotations

SUPPRESS_MARKERS = ("不要再提", "别再提", "不要提", "别提了", "忘了这件事")
#: 句末语气词：主题提取后剥掉，否则「那件事了」这种主题只能匹配整串。
TAIL_PARTICLES = ("了", "吧", "啊", "呢", "嘛", "哦", "呀")
STRIP_CHARS = " ，,。！!？?\t"


def suppression_topic(text: str) -> str | None:
    body = text.strip()
    for marker in SUPPRESS_MARKERS:
        index = body.find(marker)
        if index < 0:
            continue
        topic = body[index + len(marker) :].strip(STRIP_CHARS)
        for particle in TAIL_PARTICLES:
            if topic.endswith(particle) and len(topic) > len(particle):
                topic = topic[: -len(particle)].strip(STRIP_CHARS)
                break
        return topic or body
    return None
