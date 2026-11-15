from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def _as_float(value: Any) -> float:
    """把一个可能为空、可能是字符串的数值读成浮点数；读不出来就是 0。"""

    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


async def tts_style_line(emotion: Any, relationship: Any) -> str | None:
    """How she should sound right now, as one compact line; None = no opinion.

    Two readers use it: the IPC ``voice.speak`` handler (a person pressed play)
    and the runtime's streaming speech pipeline (R1: she speaks as her own text
    arrives). Both must produce the SAME line -- a second copy here is how the
    manual path and the live path start sounding like two people.

    Reads are best-effort: style is an enrichment, never a dependency, so any
    failure yields None and synthesis proceeds exactly as before.
    """

    mood = None
    pair = None
    try:
        if emotion is not None:
            # The style line describes how she sounds RIGHT NOW, so an old row must
            # not colour it (P-338): three days away and the first sentence would be
            # spoken in a tone from three days ago.
            from sora.presence.mood_vocab import mood_if_current

            mood = mood_if_current(await emotion.current_mood())
    except Exception:  # noqa: BLE001 - one prompt line never breaks speech
        logger.warning("voice style: mood unavailable", exc_info=True)
        mood = None
    try:
        if relationship is not None:
            pair = await relationship.relationship()
    except Exception:  # noqa: BLE001 - one prompt line never breaks speech
        logger.warning("voice style: relationship unavailable", exc_info=True)
        pair = None
    parts: list[str] = []
    if isinstance(mood, dict):
        valence = _as_float(mood.get("valence"))
        arousal = _as_float(mood.get("arousal"))
        tone = "平静"
        if valence > 0.2:
            tone = "偏愉快"
        elif valence < -0.2:
            tone = "偏低落"
        if arousal > 0.4:
            tone += "、有活力"
        elif arousal < -0.4:
            tone += "、放松"
        parts.append(f"此刻情绪：{tone}")
    if isinstance(pair, dict):
        # relationship() 的真实字段是 trust / familiarity / stage；这里用
        # familiarity 做亲疏判断。曾经读的是一个不存在的 temperature 键，
        # 于是「关系：亲近/自然」在生产路径上永远拼不出来。
        familiarity = pair.get("familiarity")
        if isinstance(familiarity, (int, float)):
            warmth = "亲近" if float(familiarity) >= 0.5 else "自然"
            parts.append(f"关系：{warmth}")
    if not parts:
        return None
    return "语音风格参考（不改动台词本身）：" + "；".join(parts)
