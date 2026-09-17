from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

_POS = re.compile(r"(?:开心|高兴|喜欢|太好了|不错|舒服|满意)")
_NEG = re.compile(r"(?:难过|伤心|生气|讨厌|烦|失望|累|疼)")
_ANGER = re.compile(r"(?:生气|愤怒|讨厌|气死)")
_SAD = re.compile(r"(?:难过|伤心|失落|想哭)")
_JOY = re.compile(r"(?:开心|高兴|喜欢|太好了)")


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _clamp(x: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


class AppraisalEmotionStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def record_user_affect_statement(
        self, *, content: str, event_ref: str
    ) -> dict[str, Any] | None:
        """Rule-based appraisal of explicit user affect words only."""
        text_in = content.strip()
        if not text_in:
            return None
        pos = bool(_POS.search(text_in))
        neg = bool(_NEG.search(text_in))
        if not pos and not neg:
            return None
        pleasant = 0.7 if pos and not neg else -0.7 if neg and not pos else 0.0
        meaning = "用户明确表达了正/负感受" if pos != neg else "用户表达的感受有矛盾"
        appraisal_id = await self.insert_appraisal(
            event_ref=event_ref,
            perspective="explicit_user",
            pleasantness=pleasant,
            goal_congruence=pleasant * 0.5,
            agency="user",
            controllability=0.8,
            certainty=0.9,
            meaning=meaning,
            confidence=0.85,
        )
        emotion = await self.spawn_emotion_from_appraisal(appraisal_id, text_in)
        await self.update_mood(valence=emotion["valence"], arousal=emotion["arousal"])
        return {"appraisal_id": appraisal_id, "emotion": emotion}

    async def record_tool_outcome(
        self, *, tool_name: str, ok: bool, error: str | None = None
    ) -> dict[str, Any]:
        pleasant = 0.4 if ok else -0.5
        appraisal_id = await self.insert_appraisal(
            event_ref=f"tool:{tool_name}",
            perspective="companion",
            pleasantness=pleasant,
            agency="circumstance" if not ok else "companion",
            controllability=0.3 if not ok else 0.8,
            certainty=0.95,
            meaning="工具成功" if ok else f"工具失败：{error or tool_name}",
            confidence=0.9,
        )
        labels = {"joy": 0.6} if ok else {"sadness": 0.4, "surprise": 0.2}
        emotion = await self._insert_emotion(
            labels=labels,
            valence=pleasant,
            arousal=0.5,
            trigger_appraisal_id=appraisal_id,
        )
        await self.update_mood(valence=emotion["valence"], arousal=emotion["arousal"])
        return {"appraisal_id": appraisal_id, "emotion": emotion}

    async def insert_appraisal(
        self,
        *,
        event_ref: str,
        perspective: str,
        pleasantness: float,
        goal_congruence: float = 0.0,
        agency: str = "unknown",
        controllability: float = 0.5,
        certainty: float = 0.5,
        meaning: str = "",
        confidence: float = 0.5,
        trust_implication: float = 0.0,
        novelty: float = 0.5,
    ) -> str:
        aid = str(uuid.uuid4())
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO appraisals
                        (appraisal_id, event_ref, perspective, novelty, pleasantness,
                         goal_congruence, agency, controllability, certainty,
                         trust_implication, meaning, confidence, created_at)
                    VALUES (:id, :ev, :pers, :nov, :ple, :gc, :ag, :ctrl, :cert,
                            :trust, :meaning, :conf, :ts)
                    """
                ),
                {
                    "id": aid,
                    "ev": event_ref,
                    "pers": perspective,
                    "nov": novelty,
                    "ple": _clamp(pleasantness),
                    "gc": _clamp(goal_congruence),
                    "ag": agency,
                    "ctrl": max(0.0, min(1.0, controllability)),
                    "cert": max(0.0, min(1.0, certainty)),
                    "trust": _clamp(trust_implication),
                    "meaning": meaning,
                    "conf": max(0.0, min(1.0, confidence)),
                    "ts": _utc_now(),
                },
            )
        return aid

    async def spawn_emotion_from_appraisal(self, appraisal_id: str, content: str) -> dict[str, Any]:
        labels: dict[str, float] = {}
        if _JOY.search(content):
            labels["joy"] = 0.75
        if _SAD.search(content):
            labels["sadness"] = 0.7
        if _ANGER.search(content):
            labels["anger"] = 0.65
        if "惊喜" in content or "意外" in content:
            labels["surprise"] = 0.5
        if not labels:
            labels["neutral"] = 0.4
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT pleasantness FROM appraisals WHERE appraisal_id = :id"),
                    {"id": appraisal_id},
                )
            ).first()
        valence = float(row[0]) if row else 0.0
        arousal = min(1.0, 0.35 + abs(valence) * 0.5)
        return await self._insert_emotion(
            labels=labels,
            valence=valence,
            arousal=arousal,
            trigger_appraisal_id=appraisal_id,
        )

    async def _insert_emotion(
        self,
        *,
        labels: dict[str, float],
        valence: float,
        arousal: float,
        trigger_appraisal_id: str | None,
    ) -> dict[str, Any]:
        eid = str(uuid.uuid4())
        now = _utc_now()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO emotion_episodes
                        (emotion_id, labels_json, valence, arousal, dominance,
                         trigger_appraisal_id, started_at, status)
                    VALUES (:id, :labs, :v, :a, 0.5, :trig, :ts, 'active')
                    """
                ),
                {
                    "id": eid,
                    "labs": json.dumps(labels, ensure_ascii=False),
                    "v": _clamp(valence),
                    "a": max(0.0, min(1.0, arousal)),
                    "trig": trigger_appraisal_id,
                    "ts": now,
                },
            )
        return {
            "emotion_id": eid,
            "labels": labels,
            "valence": _clamp(valence),
            "arousal": max(0.0, min(1.0, arousal)),
            "trigger_appraisal_id": trigger_appraisal_id,
        }

    async def update_mood(
        self, *, valence: float, arousal: float, alpha: float = 0.25
    ) -> dict[str, float]:
        now = _utc_now()
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(text("SELECT valence, arousal FROM mood_state WHERE id = 1"))
            ).first()
            if row is None:
                nv, na = valence, arousal
                await conn.execute(
                    text(
                        """
                        INSERT INTO mood_state (id, valence, arousal, updated_at)
                        VALUES (1, :v, :a, :ts)
                        """
                    ),
                    {"v": _clamp(nv), "a": max(0.0, min(1.0, na)), "ts": now},
                )
            else:
                nv = float(row[0]) * (1 - alpha) + valence * alpha
                na = float(row[1]) * (1 - alpha) + arousal * alpha
                await conn.execute(
                    text(
                        "UPDATE mood_state SET valence = :v, arousal = :a, updated_at = :ts "
                        "WHERE id = 1"
                    ),
                    {"v": _clamp(nv), "a": max(0.0, min(1.0, na)), "ts": now},
                )
        return {"valence": _clamp(nv), "arousal": max(0.0, min(1.0, na))}

    async def current_mood(self) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT valence, arousal, updated_at FROM mood_state WHERE id = 1")
                )
            ).first()
        if row is None:
            return None
        return {"valence": float(row[0]), "arousal": float(row[1]), "updated_at": row[2]}

    async def recent_emotions(self, limit: int = 5) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT emotion_id, labels_json, valence, arousal,
                               trigger_appraisal_id, started_at
                        FROM emotion_episodes
                        ORDER BY started_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"lim": limit},
                )
            ).all()
        return [
            {
                "emotion_id": r[0],
                "labels": json.loads(r[1]),
                "valence": float(r[2]),
                "arousal": float(r[3]),
                "trigger_appraisal_id": r[4],
                "started_at": r[5],
            }
            for r in rows
        ]


def presentation_from_mood(mood: dict[str, float] | None) -> str | None:
    """Limited mapping to semantic presentation emotion (not a replacement for user set)."""
    if mood is None:
        return None
    v = mood["valence"]
    if v >= 0.35:
        return "happy"
    if v <= -0.35:
        return "sad"
    if mood.get("arousal", 0) >= 0.7:
        return "surprised"
    return "neutral"
