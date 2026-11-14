"""Episode lifecycle: a committed stretch of shared experience (roadmap 11.3).

Episodes link raw evidence into a continuing/closed story with participants,
a subjective summary and an optional shared-activity id. Evidence references
must exist and not be tombstoned (typed source validation). Reopening a later
session continues the same episode so crossing days restarts the original
artifact and its next step, not a fresh anonymous unit.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from sora.cognition.sources import validate_refs

#: 一段对话在没有新证据之后多久算「不再继续」。两小时是声明的默认值，未经真实
#: 使用数据标定；调用方可以覆盖。关机期间不推进——它是按证据真实时间算的。
EPISODE_IDLE_CLOSE = timedelta(hours=2)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class EpisodeStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def create_episode(
        self,
        *,
        title: str,
        evidence_refs: list[str],
        summary: str = "",
        participants: list[str] | None = None,
        activity_id: str | None = None,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        async with self._engine.begin() as conn:
            return await create_episode_on(
                conn,
                title=title,
                evidence_refs=evidence_refs,
                summary=summary,
                participants=participants,
                activity_id=activity_id,
                conversation_id=conversation_id,
            )

    async def continue_episode(
        self, *, episode_id: str, evidence_refs: list[str]
    ) -> dict[str, Any] | None:
        async with self._engine.begin() as conn:
            return await continue_episode_on(conn, episode_id, evidence_refs)

    async def close_episode(self, *, episode_id: str) -> dict[str, Any] | None:
        async with self._engine.begin() as conn:
            return await close_episode_on(conn, episode_id)

    async def get_episode(self, *, episode_id: str) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            return await get_episode_conn(conn, episode_id)

    async def get_episode_by_activity(
        self, *, activity_id: str
    ) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT id FROM episodes "
                        "WHERE activity_id = :aid AND status = 'active' "
                        "ORDER BY started_at DESC LIMIT 1"
                    ),
                    {"aid": activity_id},
                )
            ).first()
            if row is None:
                return None
            return await get_episode_conn(conn, row[0])

    async def candidates_for(self, text_value: str, *, limit: int = 2) -> list[dict[str, str]]:
        """Episodes the question names, whether or not they were settled.

        Two deterministic routes, no embedding and no FTS over single characters:
        the whole title appears in the question, or -- only for an episode that has
        already stopped -- a run of at least four of its title characters appears in
        the question verbatim (共同故事 写到哪了 against the title 共同故事第三版).
        The run route is deliberately closed to still-open episodes: a conversation
        in progress shares four-character runs with every follow-up question about
        it, so admitting it would put the current stretch into the prompt once more
        under a second name and let it compete for the memory budget. Both routes
        require status='active'; closing an episode must not make it unanswerable,
        which is the point of reading past closure_state='open' here.
        """
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT id, title, subjective_summary, closure_state
                        FROM episodes
                        WHERE status = 'active'
                        ORDER BY started_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"lim": max(50, limit)},
                )
            ).mappings().all()
        found: list[dict[str, str]] = []
        for row in rows:
            if len(found) >= limit:
                break
            title = str(row["title"])
            route = ""
            if title and title in text_value:
                route = "title_named"
            elif str(row["closure_state"]) != "open" and _title_run_in_query(title, text_value):
                route = "title_run"
            if not route:
                continue
            found.append(
                {
                    "episode_id": str(row["id"]),
                    "title": title,
                    "summary": row["subjective_summary"] or "",
                    "route": route,
                }
            )
        return found

    async def record_turn(
        self,
        *,
        conversation_id: str,
        evidence_id: str,
        user_text: str,
        accepted_facts: list[dict[str, Any]],
        now: datetime,
    ) -> dict[str, Any] | None:
        async with self._engine.begin() as conn:
            return await record_turn_episode_on(
                conn,
                conversation_id=conversation_id,
                evidence_id=evidence_id,
                user_text=user_text,
                accepted_facts=accepted_facts,
                now=now,
            )

    async def close_idle(self, *, now: datetime) -> list[str]:
        async with self._engine.begin() as conn:
            return await close_idle_episodes_on(conn, now=now)

    async def list_echoable(self, *, limit: int = 10) -> list[dict[str, Any]]:
        """按开始时间倒序的经历，包含仍在进行与已经静置的两种。

        主动回响问的是「很久以前开始、至今没有聊完的话题」，静置（idle）恰好就是
        那个形态。只读 `open` 会让这个生产者永远看不到任何东西。

        每条带上它最早一条 evidence 的 id（子查询取 ORDER BY recorded_at 的第一
        条）：回响候选要携带谱系来源，逐条再调 `get_episode` 会变成 N+1，成熟库
        上一拍就是上百次单条查询。
        """
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT e.id, e.title, e.subjective_summary, e.closure_state,
                               e.started_at,
                               (
                                 SELECT ee.evidence_id
                                 FROM episode_evidence ee
                                 JOIN evidence_events ev ON ev.id = ee.evidence_id
                                 WHERE ee.episode_id = e.id
                                 ORDER BY ev.recorded_at
                                 LIMIT 1
                               ) AS first_evidence_id
                        FROM episodes e
                        WHERE e.status = 'active'
                          AND e.closure_state IN ('open', 'idle')
                        ORDER BY e.started_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"lim": limit},
                )
            ).mappings().all()
        return [
            {
                "episode_id": r["id"],
                "title": r["title"],
                "subjective_summary": r["subjective_summary"],
                "closure_state": r["closure_state"],
                "started_at": r["started_at"],
                "first_evidence_id": r["first_evidence_id"],
            }
            for r in rows
        ]

    async def list_open(self, *, limit: int = 10) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT id, title, subjective_summary, closure_state, started_at "
                        "FROM episodes WHERE status = 'active' AND closure_state = 'open' "
                        "ORDER BY started_at DESC LIMIT :lim"
                    ),
                    {"lim": limit},
                )
            ).mappings().all()
        return [
            {
                "episode_id": r["id"],
                "title": r["title"],
                "subjective_summary": r["subjective_summary"],
                "closure_state": r["closure_state"],
                "started_at": r["started_at"],
            }
            for r in rows
        ]


#: 标题与问题共享的连续汉字长度：4 个字是精确重叠的下界，短于它会把「好的」
#: 这类短标题挂到任何一句话上。
_TITLE_RUN_MIN = 4


def _title_run_in_query(title: str, query: str) -> bool:
    """Whether a run of at least _TITLE_RUN_MIN title characters appears in query."""

    if len(title) < _TITLE_RUN_MIN:
        return False
    longest = min(len(title), 12)
    for start in range(len(title) - _TITLE_RUN_MIN + 1):
        for length in range(longest, _TITLE_RUN_MIN - 1, -1):
            if start + length > len(title):
                continue
            if title[start : start + length] in query:
                return True
    return False


async def create_episode_on(
    conn: AsyncConnection,
    *,
    title: str,
    evidence_refs: list[str],
    summary: str = "",
    participants: list[str] | None = None,
    activity_id: str | None = None,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    title = title.strip()
    if not title:
        raise ValueError("episode requires a title")
    await validate_refs(conn, evidence_refs)
    eid = str(uuid.uuid4())
    now = _utc_now()
    await conn.execute(
        text(
            """
            INSERT INTO episodes
                (id, title, summary, conversation_id, started_at, status,
                 participants_json, activity_id, subjective_summary, closure_state)
            VALUES (:id, :title, :summary, :cid, :ts, 'active', :parts, :aid, :ss, 'open')
            """
        ),
        {
            "id": eid,
            "title": title,
            "summary": "",
            "cid": conversation_id,
            "ts": now,
            "parts": json.dumps(participants or [], ensure_ascii=False),
            "aid": activity_id,
            "ss": summary.strip(),
        },
    )
    await _link_evidence(conn, eid, evidence_refs)
    return await get_episode_conn(conn, eid)


def _episode_title(user_text: str) -> str:
    """一句话的前 24 个字做标题。

    不生成概括式标题：模板会造出「用户讨论了一次技术问题」这种谁都没说过的
    概括，而标题是要被读回提示词的。原文片段至少是用户真的说过的话。
    """

    head = user_text.strip().splitlines()[0] if user_text.strip() else ""
    head = head.strip("。.!！?？，,；;：: ")
    return head[:24] if head else "一段对话"


#: 经历摘要的上限。它会被读回提示词（open_episodes 只渲染前 60 个字），也会成为
#: 经历归纳的正文，所以长度与「不重复」都要有界。
_EPISODE_SUMMARY_MAX = 120


def _summary_bits(accepted_facts: list[dict[str, Any]]) -> list[str]:
    """One readable line per fact, using the declared Chinese label.

    摘要是要被读回提示词的，所以它不能带 predicate 的英文原名——那会在提示词里
    露出存储层的内部编码。
    """

    from sora.cognition.retrieval import _PREDICATE_EMBED  # noqa: SLF001

    return [
        f"{_PREDICATE_EMBED.get(str(item['predicate']), str(item['predicate']))}：{item['object']}"
        for item in accepted_facts[:4]
    ]


def _join_summary_bits(bits: list[str]) -> str:
    """Join whole bits, never cutting one in half mid-word."""

    joined = ""
    for bit in bits:
        candidate = f"{joined}；{bit}" if joined else bit
        if len(candidate) > _EPISODE_SUMMARY_MAX:
            break
        joined = candidate
    return joined


def _episode_summary(user_text: str, accepted_facts: list[dict[str, Any]]) -> str:
    """一段经历的摘要：没有事实时就是原话，有事实时按中文标签列出来。"""

    if not accepted_facts:
        return user_text.strip()[:80]
    return _join_summary_bits(_summary_bits(accepted_facts))


async def _merge_episode_summary_on(
    conn: AsyncConnection,
    *,
    episode_id: str,
    existing: str,
    accepted_facts: list[dict[str, Any]],
) -> None:
    """把这一轮的新事实并进经历摘要，已有的条目不再重复。"""

    bits = [bit for bit in existing.split("；") if bit.strip()]
    seen = set(bits)
    added = False
    for bit in _summary_bits(accepted_facts):
        if bit in seen:
            continue
        bits.append(bit)
        seen.add(bit)
        added = True
    if not added:
        return
    merged = _join_summary_bits(bits)
    # 一个 bit 就超限时 _join_summary_bits 返回空串：那是「这一条放不下」，不是
    # 「这段经历没有摘要」。空串写回去会把已有摘要整段抹掉。
    if not merged or merged == existing:
        return
    await conn.execute(
        text("UPDATE episodes SET subjective_summary = :s WHERE id = :id"),
        {"s": merged, "id": episode_id},
    )


async def record_turn_episode_on(
    conn: AsyncConnection,
    *,
    conversation_id: str,
    evidence_id: str,
    user_text: str,
    accepted_facts: list[dict[str, Any]],
    now: datetime,
) -> dict[str, Any] | None:
    """Continue this conversation's open episode, or open one when the turn earns it.

    A turn earns an episode when it produced a durable fact -- the same bar the rest
    of the memory pipeline uses, which keeps ordinary chatter from becoming a shelf
    of one-line experiences. Once an episode exists every following turn appends to
    it until the idle threshold passes; that threshold is what makes a conversation
    a bounded stretch instead of one episode per conversation forever.
    """

    await close_idle_episodes_on(conn, now=now, conversation_id=conversation_id)
    row = (
        await conn.execute(
            text(
                "SELECT id FROM episodes WHERE conversation_id = :cid "
                "AND status = 'active' AND closure_state = 'open' "
                "ORDER BY started_at DESC LIMIT 1"
            ),
            {"cid": conversation_id},
        )
    ).first()
    refs = [f"evidence:{evidence_id}"]
    if row is not None:
        episode = await continue_episode_on(conn, str(row[0]), refs)
        if episode is not None:
            if accepted_facts:
                # 续接的回合也要把新事实并进摘要，否则整段经历停在哪句话上，
                # 读回提示词与归纳时只看得见第一轮。
                await _merge_episode_summary_on(
                    conn,
                    episode_id=str(row[0]),
                    existing=str(episode.get("subjective_summary") or ""),
                    accepted_facts=accepted_facts,
                )
                episode = await get_episode_conn(conn, str(row[0])) or episode
            return episode
    if not accepted_facts:
        return None
    return await create_episode_on(
        conn,
        title=_episode_title(user_text),
        evidence_refs=refs,
        summary=_episode_summary(user_text, accepted_facts),
        participants=["user", "companion"],
        conversation_id=conversation_id,
    )


async def close_idle_episodes_on(
    conn: AsyncConnection,
    *,
    now: datetime,
    idle_threshold: timedelta = EPISODE_IDLE_CLOSE,
    conversation_id: str | None = None,
) -> list[str]:
    """Mark episodes with no new evidence for idle_threshold as idle.

    closure_state='idle' means "this stretch stopped, but the topic was never
    settled". It is deliberately NOT 'closed': a closed episode is one somebody
    declared finished, and nothing here knows that. The difference matters to the
    memory_echo producer, whose whole job is resurfacing the idle ones.
    """

    # 库里的 recorded_at / started_at 都是 UTC 字符串，字典序即时间序；调用方
    # 给的是哪个时区都先折成 UTC，否则带偏移的字符串会与它们比错。naive 时间没有
    # 时区可折，astimezone 会按本机时区猜——一个整段偏移几小时且不报错的截止点。
    if now.tzinfo is None:
        raise ValueError("close_idle_episodes_on needs a tz-aware instant")
    moment = now.astimezone(UTC)
    cutoff = (moment - idle_threshold).isoformat()
    params: dict[str, Any] = {"cutoff": cutoff, "ts": moment.isoformat()}
    scope = ""
    if conversation_id is not None:
        scope = " AND e.conversation_id = :cid"
        params["cid"] = conversation_id
    rows = (
        await conn.execute(
            text(
                f"""
                SELECT e.id FROM episodes e
                WHERE e.status = 'active' AND e.closure_state = 'open'
                  AND COALESCE(
                        (SELECT MAX(ev.recorded_at)
                         FROM episode_evidence ee
                         JOIN evidence_events ev ON ev.id = ee.evidence_id
                         WHERE ee.episode_id = e.id),
                        e.started_at
                      ) < :cutoff
                  {scope}
                """
            ),
            params,
        )
    ).scalars().all()
    ids = [str(item) for item in rows if item]
    if not ids:
        return []
    await conn.execute(
        text(
            "UPDATE episodes SET closure_state = 'idle', ended_at = :ts "
            "WHERE id IN :ids AND status = 'active' AND closure_state = 'open'"
        ).bindparams(bindparam("ids", expanding=True)),
        {"ts": moment.isoformat(), "ids": ids},
    )
    return ids


async def continue_episode_on(
    conn: AsyncConnection, episode_id: str, evidence_refs: list[str]
) -> dict[str, Any] | None:
    await validate_refs(conn, evidence_refs)
    row = (
        await conn.execute(
            text("SELECT status, closure_state FROM episodes WHERE id = :id"),
            {"id": episode_id},
        )
    ).first()
    if row is None:
        return None
    if row[0] != "active" or row[1] != "open":
        raise ValueError("episode is not open")
    await _link_evidence(conn, episode_id, evidence_refs)
    return await get_episode_conn(conn, episode_id)


async def close_episode_on(
    conn: AsyncConnection, episode_id: str
) -> dict[str, Any] | None:
    row = (
        await conn.execute(
            text("SELECT status FROM episodes WHERE id = :id"), {"id": episode_id}
        )
    ).first()
    if row is None:
        return None
    await conn.execute(
        text(
            """
            UPDATE episodes
            SET status = 'closed', closure_state = 'closed', ended_at = :ts
            WHERE id = :id
            """
        ),
        {"ts": _utc_now(), "id": episode_id},
    )
    return await get_episode_conn(conn, episode_id)


async def _link_evidence(conn: AsyncConnection, episode_id: str, refs: list[str]) -> None:
    for ref in refs:
        if ref.startswith("evidence:"):
            await conn.execute(
                text(
                    "INSERT OR IGNORE INTO episode_evidence (episode_id, evidence_id) "
                    "VALUES (:eid, :ev)"
                ),
                {"eid": episode_id, "ev": ref.split(":", 1)[-1]},
            )


async def get_episode_conn(conn: AsyncConnection, episode_id: str) -> dict[str, Any] | None:
    row = (
        await conn.execute(
            text(
                "SELECT id, title, summary, conversation_id, started_at, ended_at, status, "
                "participants_json, activity_id, subjective_summary, closure_state "
                "FROM episodes WHERE id = :id"
            ),
            {"id": episode_id},
        )
    ).first()
    if row is None:
        return None
    evidence = (
        await conn.execute(
            text(
                """
                SELECT e.id, e.kind, e.source, e.content, e.occurred_at
                FROM episode_evidence ee JOIN evidence_events e ON e.id = ee.evidence_id
                WHERE ee.episode_id = :id
                ORDER BY e.recorded_at
                """
            ),
            {"id": episode_id},
        )
    ).mappings().all()
    appraisals = (
        await conn.execute(
            text(
                """
                SELECT appraisal_id, event_ref, perspective, pleasantness,
                       goal_congruence, agency, controllability, certainty,
                       trust_implication, meaning, confidence, episode_id,
                       supersedes_id, status, revision, created_at
                FROM appraisals
                WHERE episode_id = :id AND status = 'active'
                ORDER BY created_at
                """
            ),
            {"id": episode_id},
        )
    ).mappings().all()
    return {
        "episode_id": row[0],
        "title": row[1],
        "summary": row[2],
        "conversation_id": row[3],
        "started_at": row[4],
        "ended_at": row[5],
        "status": row[6],
        "participants": json.loads(row[7] or "[]"),
        "activity_id": row[8],
        "subjective_summary": row[9],
        "closure_state": row[10],
        "evidence": [dict(e) for e in evidence],
        "appraisals": [dict(a) for a in appraisals],
    }