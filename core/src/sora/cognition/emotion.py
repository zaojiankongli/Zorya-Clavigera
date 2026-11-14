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
        async with self._engine.begin() as conn:
            return await record_user_affect_statement_on(conn, content=content, event_ref=event_ref)

    async def record_tool_outcome(
        self, *, tool_name: str, ok: bool, error: str | None = None
    ) -> dict[str, Any]:
        async with self._engine.begin() as conn:
            return await record_tool_outcome_on(
                conn, tool_name=tool_name, ok=ok, error=error
            )

    async def recent_user_affect(
        self, *, since: datetime, limit: int = 5
    ) -> list[dict[str, Any]]:
        """The person's own affect statements after ``since``, newest first.

        Only ``perspective = 'explicit_user'`` rows: those are recorded from words
        the person actually used (``record_user_affect_statement_on``), not from a
        model's guess about their mood. A proactive line built on this can say
        "you said you were unhappy" without inventing the feeling -- the
        difference between noticing and mind-reading (P-130).
        """

        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT appraisal_id, pleasantness, meaning, created_at "
                        "FROM appraisals "
                        "WHERE perspective = 'explicit_user' AND created_at >= :since "
                        # rowid, not appraisal_id: the id is a uuid, so it is
                        # non-monotonic with insertion. Two statements recorded in
                        # the same clock tick would then come back in an arbitrary
                        # order, and "the newest statement" is the one this read
                        # exists to find (the sweep in
                        # tests/test_order_by_tiebreak_sweep.py asks for exactly
                        # this fix instead of an allowlist entry).
                        "ORDER BY created_at DESC, rowid DESC LIMIT :lim"
                    ),
                    # Stored stamps are UTC. A local-offset bound compares as
                    # TEXT by its digits, not by the instant it names -- the same
                    # trap energy.py documents -- so the bound is normalised first.
                    {"since": since.astimezone(UTC).isoformat(), "lim": max(1, min(limit, 50))},
                )
            ).all()
        return [
            {
                "appraisal_id": r[0],
                "pleasantness": float(r[1]),
                "meaning": r[2],
                "created_at": r[3],
            }
            for r in rows
        ]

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
        async with self._engine.begin() as conn:
            return await insert_appraisal_on(
                conn,
                event_ref=event_ref,
                perspective=perspective,
                pleasantness=pleasantness,
                goal_congruence=goal_congruence,
                agency=agency,
                controllability=controllability,
                certainty=certainty,
                meaning=meaning,
                confidence=confidence,
                trust_implication=trust_implication,
                novelty=novelty,
            )

    async def spawn_emotion_from_appraisal(self, appraisal_id: str, content: str) -> dict[str, Any]:
        async with self._engine.begin() as conn:
            return await spawn_emotion_from_appraisal_on(conn, appraisal_id, content)

    async def update_mood(
        self, *, valence: float, arousal: float, alpha: float = 0.25
    ) -> dict[str, float]:
        async with self._engine.begin() as conn:
            return await update_mood_on(conn, valence=valence, arousal=arousal, alpha=alpha)

    async def _insert_emotion(
        self,
        *,
        labels: dict[str, float],
        valence: float,
        arousal: float,
        trigger_appraisal_id: str | None,
    ) -> dict[str, Any]:
        async with self._engine.begin() as conn:
            return await insert_emotion_on(
                conn,
                labels=labels,
                valence=valence,
                arousal=arousal,
                trigger_appraisal_id=trigger_appraisal_id,
            )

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

    async def add_episode_appraisal(
        self,
        *,
        episode_id: str,
        perspective: str,
        pleasantness: float,
        meaning: str = "",
        confidence: float = 0.5,
        supersedes_id: str | None = None,
        trust_implication: float = 0.0,
    ) -> dict[str, Any]:
        async with self._engine.begin() as conn:
            return await add_episode_appraisal_on(
                conn,
                episode_id=episode_id,
                perspective=perspective,
                pleasantness=pleasantness,
                meaning=meaning,
                confidence=confidence,
                supersedes_id=supersedes_id,
                trust_implication=trust_implication,
            )

    async def add_episode_appraisals(
        self,
        *,
        episode_id: str,
        entries: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        async with self._engine.begin() as conn:
            return await add_episode_appraisals_on(
                conn,
                episode_id=episode_id,
                entries=entries,
            )

    async def list_episode_appraisals(
        self, *, episode_id: str, include_invalidated: bool = False
    ) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            q = (
                """
                SELECT appraisal_id, event_ref, perspective, pleasantness,
                       meaning, confidence, supersedes_id, status, revision, created_at
                FROM appraisals WHERE episode_id = :id
                """
                + ("" if include_invalidated else " AND status = 'active'")
                + " ORDER BY created_at"
            )
            rows = (
                await conn.execute(text(q), {"id": episode_id})
            ).mappings().all()
        return [dict(r) for r in rows]


async def insert_appraisal_on(
    conn: Any,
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


async def spawn_emotion_from_appraisal_on(
    conn: Any, appraisal_id: str, content: str
) -> dict[str, Any]:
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
    row = (
        await conn.execute(
            text("SELECT pleasantness FROM appraisals WHERE appraisal_id = :id"),
            {"id": appraisal_id},
        )
    ).first()
    valence = float(row[0]) if row else 0.0
    arousal = min(1.0, 0.35 + abs(valence) * 0.5)
    return await insert_emotion_on(
        conn,
        labels=labels,
        valence=valence,
        arousal=arousal,
        trigger_appraisal_id=appraisal_id,
    )


async def insert_emotion_on(
    conn: Any,
    *,
    labels: dict[str, float],
    valence: float,
    arousal: float,
    trigger_appraisal_id: str | None,
) -> dict[str, Any]:
    eid = str(uuid.uuid4())
    now = _utc_now()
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


async def update_mood_on(
    conn: Any, *, valence: float, arousal: float, alpha: float = 0.25
) -> dict[str, float]:
    now = _utc_now()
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


async def record_user_affect_statement_on(
    conn: Any, *, content: str, event_ref: str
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
    appraisal_id = await insert_appraisal_on(
        conn,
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
    emotion = await spawn_emotion_from_appraisal_on(conn, appraisal_id, text_in)
    await update_mood_on(conn, valence=emotion["valence"], arousal=emotion["arousal"])
    return {"appraisal_id": appraisal_id, "emotion": emotion}


async def record_tool_outcome_on(
    conn: Any, *, tool_name: str, ok: bool, error: str | None = None
) -> dict[str, Any]:
    pleasant = 0.4 if ok else -0.5
    appraisal_id = await insert_appraisal_on(
        conn,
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
    emotion = await insert_emotion_on(
        conn,
        labels=labels,
        valence=pleasant,
        arousal=0.5,
        trigger_appraisal_id=appraisal_id,
    )
    await update_mood_on(conn, valence=emotion["valence"], arousal=emotion["arousal"])
    return {"appraisal_id": appraisal_id, "emotion": emotion}


async def add_episode_appraisals_on(
    conn: Any,
    *,
    episode_id: str,
    entries: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Append-only batched multi-perspective appraisal for one episode (11.3).

    Static seam for per-turn appraisers: a caller registers a list of
    perspective entries and the whole batch shares one episode-existence check,
    one grouped MAX(revision) read and one multi-row INSERT — the three
    standard per-turn perspectives drop from 9 statements to 3. A re-appraisal
    keeps the superseded row intact and writes a new row with the next
    revision, so later reinterpretation never overwrites earlier judgement.
    Plain entries sharing a perspective still get distinct sequential
    revisions. The episode must exist in the current transaction (created just
    before in a unified commit).
    """
    if not entries:
        raise ValueError("add_episode_appraisals_on requires at least one entry")
    row = (
        await conn.execute(
            text("SELECT status FROM episodes WHERE id = :id"), {"id": episode_id}
        )
    ).first()
    if row is None:
        raise ValueError(f"unknown episode: {episode_id}")
    if row[0] != "active":
        raise ValueError(f"episode not active: {row[0]}")
    for entry in entries:
        if entry.get("perspective") not in {
            "companion",
            "inferred_user",
            "relationship",
        }:
            raise ValueError(f"invalid perspective: {entry.get('perspective')}")

    # One grouped read covers every plain entry; supersede targets keep their
    # own targeted SELECT because their base revision is that specific row's.
    # Perspective is a validated three-value allowlist, so the IN clause is a
    # fixed three-placeholder literal — no SQL is ever assembled from values.
    plain = [e for e in entries if e.get("supersedes_id") is None]
    bases: dict[str, int] = {}
    if plain:
        perspectives = sorted({str(e["perspective"]) for e in plain})
        slots = (perspectives + [perspectives[0]] * 3)[:3]
        rows = (
            await conn.execute(
                text(
                    """
                    SELECT perspective, COALESCE(MAX(revision), 0) AS base
                    FROM appraisals
                    WHERE episode_id = :id
                      AND perspective IN (:p0, :p1, :p2)
                      AND status = 'active'
                    GROUP BY perspective
                    """
                ),
                {"id": episode_id, "p0": slots[0], "p1": slots[1], "p2": slots[2]},
            )
        ).all()
        bases = {str(r[0]): int(r[1]) for r in rows}
    used: dict[str, int] = {}
    now = _utc_now()
    out: list[dict[str, Any]] = []
    insert_params: list[dict[str, Any]] = []
    for entry in entries:
        perspective = str(entry["perspective"])
        supersedes_id = entry.get("supersedes_id")
        if supersedes_id is not None:
            prior = (
                await conn.execute(
                    text(
                        "SELECT revision FROM appraisals WHERE appraisal_id = :id "
                        "AND status = 'active'"
                    ),
                    {"id": supersedes_id},
                )
            ).first()
            if prior is None:
                raise ValueError(f"supersedes target not active: {supersedes_id}")
            base = int(prior[0])
        else:
            base = bases.get(perspective, 0)
            used[perspective] = used.get(perspective, 0) + 1
            base += used[perspective] - 1
        aid = str(uuid.uuid4())
        insert_params.append(
            {
                "id": aid,
                "ev": f"episode:{episode_id}",
                "pers": perspective,
                "ple": _clamp(float(entry.get("pleasantness", 0.0))),
                "trust": _clamp(float(entry.get("trust_implication", 0.0)), -1.0, 1.0),
                "meaning": str(entry.get("meaning", "")),
                "conf": max(0.0, min(1.0, float(entry.get("confidence", 0.5)))),
                "ts": now,
                "eid": episode_id,
                "super": supersedes_id,
                "rev": base + 1,
            }
        )
        out.append(
            {
                "appraisal_id": aid,
                "episode_id": episode_id,
                "perspective": perspective,
                "pleasantness": _clamp(float(entry.get("pleasantness", 0.0))),
                "revision": base + 1,
                "supersedes_id": supersedes_id,
                "status": "active",
            }
        )
    # One executemany call: one statement for the whole batch, each dict binds
    # one row of the single-VALUES INSERT. Statement text is a full literal —
    # every varying value travels as a bound parameter.
    await conn.execute(
        text(
            "INSERT INTO appraisals "
            "(appraisal_id, event_ref, perspective, pleasantness, agency, "
            "controllability, certainty, trust_implication, meaning, confidence, "
            "created_at, episode_id, supersedes_id, status, revision) VALUES "
            "(:id, :ev, :pers, :ple, 'mixed', 0.5, 0.8, :trust, :meaning, :conf, "
            ":ts, :eid, :super, 'active', :rev)"
        ),
        insert_params,
    )
    return out


async def add_episode_appraisal_on(
    conn: Any,
    *,
    episode_id: str,
    perspective: str,
    pleasantness: float,
    meaning: str = "",
    confidence: float = 0.5,
    supersedes_id: str | None = None,
    trust_implication: float = 0.0,
) -> dict[str, Any]:
    """Single-perspective form; the batched seam covers the per-turn path."""

    results = await add_episode_appraisals_on(
        conn,
        episode_id=episode_id,
        entries=[
            {
                "perspective": perspective,
                "pleasantness": pleasantness,
                "meaning": meaning,
                "confidence": confidence,
                "supersedes_id": supersedes_id,
                "trust_implication": trust_implication,
            }
        ],
    )
    return results[0]


def presentation_from_mood(mood: dict[str, float] | None) -> str | None:
    """把此刻的心情换成语义情绪（G8）。

    情绪是两个维度的产物，不是一条从高到低的线：愉悦度说好不好，唤醒度说激不激动。
    只看愉悦度会让「兴奋」与「满足」都变成 happy，让「窘迫」与「难过」都变成 sad——
    而 R6 加的那四个词正是为了把这些区分开。

    | 愉悦度 | 唤醒度 | 语义情绪 |
    |---|---|---|
    | 高 | 高 | excited |
    | 高 | 低 | happy |
    | 中 | 高 | amused |
    | 中 | 中 | neutral |
    | 低 | 高 | confused |
    | 低 | 中 | embarrassed |
    | 低 | 低 | sad |

    返回 None 表示没有心情可读，调用方保持当前表现。
    """

    if mood is None:
        return None
    v = float(mood["valence"])
    arousal = float(mood.get("arousal", 0.0))
    if v >= 0.35:
        return "excited" if arousal >= 0.62 else "happy"
    if v <= -0.35:
        if arousal >= 0.62:
            # 不高兴又激动：这是困惑，不是难过。两者在脸上差得很远。
            return "confused"
        return "embarrassed" if v > -0.6 else "sad"
    if arousal >= 0.62:
        return "amused"
    return "neutral"
