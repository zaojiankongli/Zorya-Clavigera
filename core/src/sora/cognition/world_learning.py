from __future__ import annotations

import re
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.encoding import extract_user_assertions

_INTEREST = re.compile(
    r"(?:我(?:对|很感兴趣于)\s*([^，。,。！？!?很我]{1,24}?)(?:很感兴趣|感兴趣|有兴趣))"
)

_WORLD_CLAIM = re.compile(
    r"^([\u4e00-\u9fa5A-Za-z0-9_\-]{2,30})(?:是|指|叫|就是)(.{2,80})$"
)
_FIRST_PERSON = ("我", "你", "他", "她", "我们", "你们", "他们", "她们", "咱们")


def extract_world_claims(text: str) -> list[str]:
    """从一句群聊陈述里取出可以进入公开知识的说法。

    只认「X 是/指/叫/就是 Y」这类公开陈述；以第一、第二人称开头的句子
    属于私人对话，不做公开知识。
    """

    statement = text.strip()
    if "：" in statement:
        statement = statement.split("：", 1)[1].strip()
    statement = statement.rstrip("。.!！?？")
    if not statement or any(statement.startswith(prefix) for prefix in _FIRST_PERSON):
        return []
    match = _WORLD_CLAIM.match(statement)
    if match is None:
        return []
    return [f"{match.group(1)}{statement[len(match.group(1)):]}"]


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


async def add_interest_on(conn: Any, topic: str) -> dict[str, Any]:
    iid = str(uuid.uuid4())
    await conn.execute(
        text(
            """
            INSERT INTO interests (interest_id, topic, status, created_at)
            VALUES (:id, :t, 'active', :ts)
            """
        ),
        {"id": iid, "t": topic.strip(), "ts": _utc_now()},
    )
    return {"interest_id": iid, "topic": topic.strip(), "status": "active"}


class WorldLearningStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def add_interest(self, topic: str) -> dict[str, Any]:
        async with self._engine.begin() as conn:
            return await add_interest_on(conn, topic)

    async def list_interests(self) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT interest_id, topic, status FROM interests "
                        "WHERE status = 'active' ORDER BY created_at DESC"
                    )
                )
            ).all()
        return [{"interest_id": r[0], "topic": r[1], "status": r[2]} for r in rows]

    async def add_claim(
        self,
        *,
        claim: str,
        source_kind: str = "user",
        source_ref: str = "",
        confidence: float | None = None,
        valid_until: str | None = None,
    ) -> dict[str, Any]:
        cid = str(uuid.uuid4())
        conf = confidence
        if conf is None:
            conf = 0.9 if source_kind == "user" else 0.45 if source_kind == "system" else 0.35
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO world_claims
                        (claim_id, claim, source_ref, source_kind, confidence, status,
                         valid_until, created_at)
                    VALUES (:id, :c, :sr, :sk, :conf, 'active', :vu, :ts)
                    """
                ),
                {
                    "id": cid,
                    "c": claim.strip(),
                    "sr": source_ref,
                    "sk": source_kind,
                    "conf": max(0.0, min(1.0, conf)),
                    "vu": valid_until,
                    "ts": _utc_now(),
                },
            )
        return {
            "claim_id": cid,
            "claim": claim.strip(),
            "source_kind": source_kind,
            "confidence": conf,
            "status": "active",
        }

    async def expire_old_claims(self, *, now: str | None = None) -> list[str]:
        now = now or _utc_now()
        async with self._engine.begin() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT claim_id FROM world_claims "
                        "WHERE status = 'active' AND valid_until IS NOT NULL "
                        "AND valid_until < :now"
                    ),
                    {"now": now},
                )
            ).all()
            ids = [r[0] for r in rows]
            for cid in ids:
                await conn.execute(
                    text("UPDATE world_claims SET status = 'expired' WHERE claim_id = :id"),
                    {"id": cid},
                )
        return ids

    async def active_claims(self) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT claim_id, claim, source_kind, confidence, valid_until "
                        "FROM world_claims WHERE status = 'active' "
                        "ORDER BY created_at DESC LIMIT 30"
                    )
                )
            ).all()
        return [
            {
                "claim_id": r[0],
                "claim": r[1],
                "source_kind": r[2],
                "confidence": float(r[3]),
                "valid_until": r[4],
            }
            for r in rows
        ]

    async def add_viewpoint(
        self, *, topic: str, position: str, confidence: float = 0.4
    ) -> dict[str, Any]:
        vid = str(uuid.uuid4())
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO viewpoints
                        (viewpoint_id, topic, position, confidence, created_at)
                    VALUES (:id, :t, :p, :c, :ts)
                    """
                ),
                {
                    "id": vid,
                    "t": topic,
                    "p": position,
                    "c": max(0.0, min(1.0, confidence)),
                    "ts": _utc_now(),
                },
            )
        return {"viewpoint_id": vid, "topic": topic, "position": position}

    @staticmethod
    def extract_interest(
        text_in: str, *, accepted_facts: Sequence[Mapping[str, Any]] | None = None
    ) -> str | None:
        """Select an explicit interest only from the shared fact decision.

        The cue locates a topic; it does not decide whether the user asserted it.
        Runtime callers supply facts actually accepted by memory, including its
        conflict/evidence vetoes. An explicit empty sequence must stay a veto.
        Standalone callers share the standard assertion parser rather than a
        separate question/quote/uncertainty blacklist.
        """
        facts = extract_user_assertions(text_in) if accepted_facts is None else accepted_facts
        # Preserve the final accepted preference for an object within this turn:
        # a later dislike must not resurrect the earlier positive interest cue.
        preferences = {
            str(item["object"]): item["predicate"]
            for item in facts
            if item.get("subject") == "user" and item.get("predicate") in {"likes", "dislikes"}
        }
        for match in _INTEREST.finditer(text_in):
            topic = match.group(1).strip()
            if preferences.get(topic) == "likes":
                return topic
        return None
