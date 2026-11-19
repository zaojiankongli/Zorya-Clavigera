from __future__ import annotations

import re
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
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


_TEACHING = re.compile(
    r"(?:记住|记一下|记好|记着|这个知识点是|这个知识是)[：:，,\s]*(.{4,200})"
)


def extract_teaching_statements(text: str) -> list[str]:
    """只从明确教学句里取候选；普通陈述不进入知识候选。"""

    statements: list[str] = []
    for match in _TEACHING.finditer(text):
        statement = match.group(1).strip()
        statement = statement.rstrip("。.!！？?")
        if statement and statement not in statements:
            statements.append(statement)
    return statements


_CORRECTION = re.compile(
    r"(?:不对|不是这样|说错了|记错了|搞错了)[，,：:\s]*(?:是|应该是)?(.{2,60})"
)
#: 纠正句里常见的前缀，取不到主体时用它兜底。
_CORRECTION_STOP = ("这样", "的", "啊", "吧", "呢")


def extract_correction_targets(text: str) -> list[str]:
    """从「不对，X 是 Y」这类纠正句里取出要撤掉的说法。

    返回的是被纠正的那段文字，用来匹配已有知识；整句不进入候选。
    """

    targets: list[str] = []
    for match in _CORRECTION.finditer(text):
        statement = match.group(1).strip().rstrip("。.!！？?")
        if not statement or statement in _CORRECTION_STOP:
            continue
        if statement not in targets:
            targets.append(statement)
    return targets


def claim_subject(text: str) -> str:
    """取「X 是/指/叫 Y」里的 X；取不到就返回整句。"""

    needle = text.strip()
    for marker in ("是指", "是", "指", "叫", "就是"):
        head, found, _tail = needle.partition(marker)
        if found and len(head.strip()) >= 1:
            return head.strip()
    return needle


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

    async def ensure_schema(self) -> None:
        """知识候选表的 store 入口；迁移轨道与这里共用同一份建表语句。"""

        from sora.store.db import ensure_knowledge_candidate_tables

        async with self._engine.begin() as conn:
            await ensure_knowledge_candidate_tables(conn)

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

    async def add_candidate(
        self,
        *,
        claim: str,
        evidence: str,
        source_kind: str,
        source_ref: str = "",
        conversation_id: str = "",
        speaker_id: str = "",
        speaker_name: str = "",
        visibility: str = "private",
        confidence: float = 0.5,
        reason: str = "",
        status: str = "candidate",
    ) -> dict[str, Any]:
        cid = str(uuid.uuid4())
        identity = speaker_name or source_ref or conversation_id
        async with self._engine.begin() as conn:
            if identity:
                if speaker_name:
                    existing = (
                        await conn.execute(
                            text(
                                "SELECT candidate_id FROM knowledge_candidates "
                                "WHERE status = 'candidate' AND claim = :claim "
                                "AND speaker_name = :speaker LIMIT 1"
                            ),
                            {"claim": claim.strip(), "speaker": speaker_name},
                        )
                    ).first()
                else:
                    existing = (
                        await conn.execute(
                            text(
                                "SELECT candidate_id FROM knowledge_candidates "
                                "WHERE status = 'candidate' AND claim = :claim "
                                "AND source_ref = :ref LIMIT 1"
                            ),
                            {"claim": claim.strip(), "ref": source_ref},
                        )
                    ).first()
                if existing is not None:
                    return {
                        "candidate_id": str(existing[0]),
                        "claim": claim.strip(),
                        "status": "candidate",
                        "visibility": visibility,
                    }
            conflict = (
                await conn.execute(
                    text(
                        "SELECT claim FROM world_claims WHERE status = 'active' "
                        "AND claim LIKE :subject AND claim != :claim LIMIT 1"
                    ),
                    {
                        "subject": f"{claim_subject(claim)}%",
                        "claim": claim.strip(),
                    },
                )
            ).first()
            if conflict is not None:
                reason = "conflict"
            await conn.execute(
                text(
                    """
                    INSERT INTO knowledge_candidates
                        (candidate_id, claim, evidence, source_kind, source_ref,
                         conversation_id, speaker_id, speaker_name, visibility,
                         confidence, status, reason, created_at)
                    VALUES
                        (:id, :claim, :evidence, :sk, :sr, :cid, :sid, :sname,
                         :vis, :conf, :status, :reason, :ts)
                    """
                ),
                {
                    "id": cid,
                    "claim": claim.strip(),
                    "evidence": evidence.strip(),
                    "sk": source_kind,
                    "sr": source_ref,
                    "cid": conversation_id,
                    "sid": speaker_id,
                    "sname": speaker_name,
                    "vis": visibility,
                    "conf": max(0.0, min(1.0, confidence)),
                    "status": status,
                    "reason": reason,
                    "ts": _utc_now(),
                },
            )
        return {
            "candidate_id": cid,
            "claim": claim.strip(),
            "status": status,
            "visibility": visibility,
            "reason": reason,
        }

    async def count_candidates(self, *, status: str = "candidate") -> int:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM knowledge_candidates WHERE status = :status"
                    ),
                    {"status": status},
                )
            ).one()
        return int(row[0])

    async def list_candidates(
        self,
        *,
        status: str = "candidate",
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT candidate_id, claim, evidence, source_kind, source_ref,
                               conversation_id, speaker_id, speaker_name, visibility,
                               confidence, status, reason, created_at, reviewed_at
                        FROM knowledge_candidates
                        WHERE status = :status
                        ORDER BY created_at DESC LIMIT :limit OFFSET :offset
                        """
                    ),
                    {
                        "status": status,
                        "limit": max(1, min(200, limit)),
                        "offset": max(0, offset),
                    },
                )
            ).all()
        return [
            {
                "candidate_id": row[0],
                "claim": row[1],
                "evidence": row[2],
                "source_kind": row[3],
                "source_ref": row[4],
                "conversation_id": row[5],
                "speaker_id": row[6],
                "speaker_name": row[7],
                "visibility": row[8],
                "confidence": float(row[9]),
                "status": row[10],
                "reason": row[11],
                "created_at": row[12],
                "reviewed_at": row[13],
            }
            for row in rows
        ]

    async def pending_candidate_count(self) -> int:
        return await self.count_candidates(status="candidate")

    async def promote_corroborated_candidates(self, *, min_sources: int = 2) -> list[str]:
        """多个独立来源说过同一条候选时自动通过，少一条就继续等审核。"""

        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT claim, count(DISTINCT COALESCE(NULLIF(speaker_name, ''), "
                        "source_ref)) AS sources FROM knowledge_candidates "
                        "WHERE status = 'candidate' GROUP BY claim "
                        "HAVING sources >= :min_sources"
                    ),
                    {"min_sources": max(2, min_sources)},
                )
            ).all()
        approved: list[str] = []
        for claim, _sources in rows:
            async with self._engine.connect() as conn:
                ids = (
                    await conn.execute(
                        text(
                            "SELECT candidate_id FROM knowledge_candidates "
                            "WHERE status = 'candidate' AND claim = :claim"
                        ),
                        {"claim": str(claim)},
                    )
                ).all()
            for index, (candidate_id,) in enumerate(ids):
                if index == 0:
                    result = await self.review_candidate(
                        str(candidate_id), status="approved", reason="corroborated"
                    )
                    if result is not None:
                        approved.append(str(candidate_id))
                else:
                    await self.review_candidate(
                        str(candidate_id), status="rejected", reason="duplicate"
                    )
        return approved

    async def expire_stale_candidates(self, *, days: int = 30) -> int:
        """超过期限仍未审核的候选自动过期，不留在待审列表里。"""

        cutoff = (datetime.now(UTC) - timedelta(days=max(0, days))).isoformat()
        async with self._engine.begin() as conn:
            result = await conn.execute(
                text(
                    "UPDATE knowledge_candidates SET status = 'expired', "
                    "reason = CASE WHEN reason = '' THEN 'stale' ELSE reason END "
                    "WHERE status = 'candidate' AND created_at < :cutoff"
                ),
                {"cutoff": cutoff},
            )
        return int(result.rowcount or 0)

    async def review_candidate(
        self, candidate_id: str, *, status: str, reason: str = ""
    ) -> dict[str, Any] | None:
        if status not in {"approved", "rejected", "retracted"}:
            raise ValueError("unsupported candidate status")
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT claim, source_kind, source_ref, confidence
                        FROM knowledge_candidates WHERE candidate_id = :id
                        """
                    ),
                    {"id": candidate_id},
                )
            ).one_or_none()
            if row is None:
                return None
            await conn.execute(
                text(
                    "UPDATE knowledge_candidates SET status = :status, "
                    "reason = CASE WHEN :reason = '' THEN reason ELSE :reason END, "
                    "reviewed_at = :ts WHERE candidate_id = :id"
                ),
                {"id": candidate_id, "status": status, "reason": reason, "ts": _utc_now()},
            )
        if status != "approved":
            return {"candidate_id": candidate_id, "status": status}
        claim = await self.add_claim(
            claim=str(row[0]),
            source_kind=str(row[1]),
            source_ref=str(row[2]),
            confidence=float(row[3]),
        )
        return {**claim, "candidate_id": candidate_id, "status": status}

    async def retract_claims_matching(self, text_in: str) -> list[str]:
        """用户说「不对」时撤掉同一主体的世界知识，不覆盖成新说法。

        纠正句给出的是新说法（「曼波是翻车鱼」），要撤的是旧说法
        （「曼波是曼波鱼」）；两句话只共享主体，所以按主体前缀匹配。
        """

        needle = text_in.strip()
        if not needle:
            return []
        subject = claim_subject(needle)
        async with self._engine.begin() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT claim_id FROM world_claims "
                        "WHERE status = 'active' "
                        "AND (claim LIKE :needle OR claim LIKE :subject)"
                    ),
                    {"needle": f"%{needle}%", "subject": f"{subject}%"},
                )
            ).all()
            ids = [str(row[0]) for row in rows]
            for claim_id in ids:
                await conn.execute(
                    text(
                        "UPDATE world_claims SET status = 'retracted' "
                        "WHERE claim_id = :id"
                    ),
                    {"id": claim_id},
                )
        return ids

    async def retract_all_for_subject(self, subject: str) -> int:
        """按主体整段撤回公开知识：用于「不要再提 X」这类要求。"""

        needle = subject.strip()
        if not needle:
            return 0
        async with self._engine.begin() as conn:
            result = await conn.execute(
                text(
                    "UPDATE world_claims SET status = 'retracted' "
                    "WHERE status = 'active' AND claim LIKE :subject"
                ),
                {"subject": f"{needle}%"},
            )
        return int(result.rowcount or 0)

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
