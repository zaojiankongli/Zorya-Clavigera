from __future__ import annotations

import contextlib
import json
import math
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from sora.cognition.encoding import extract_user_assertions  # noqa: F401
from sora.cognition.predicates import MULTI_VALUED_PREDICATES
from sora.cognition.ranking import (
    DEFAULT_RANKING_REGISTRY,
    RankingSignal,
    RankingSignalRegistry,
    fuse_ranked_assertions,
    validate_ranking_signals,
)
from sora.cognition.salience import ImportanceBasis, ImportanceLevel, ImportanceSignal

if TYPE_CHECKING:
    from sora.cognition.retrieval import RetrievalResult, RetrievalTraceMode


class AssertionStatus(StrEnum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    DELETED = "deleted"


_LAST_UTC_NOW: datetime | None = None


def _utc_now() -> str:
    """Return a process-local monotonic ISO timestamp for memory chronology.

    Windows clock resolution can return the same wall-clock value for several
    consecutive writes. Memory time queries use ``created_at`` as their first
    ordering key, so equal timestamps would let UUID ordering replace insertion
    order. A one-microsecond logical step preserves wall-clock meaning while
    making same-process evidence chronology deterministic.
    """

    global _LAST_UTC_NOW
    current = datetime.now(UTC)
    if _LAST_UTC_NOW is not None and current <= _LAST_UTC_NOW:
        current = _LAST_UTC_NOW + timedelta(microseconds=1)
    _LAST_UTC_NOW = current
    return current.isoformat()


PREPROCESS_VERSION = "cjk-space-v1"


# CJK Unified Ideographs (U+4E00-U+9FFF). Written as escapes so the range does
# not depend on how this file is encoded on disk.
_CJK_START = "\u4e00"
_CJK_END = "\u9fff"
_CJK_TABLE = {code: chr(code) + " " for code in range(0x4E00, 0xA000)}


def preprocess_chinese(s: str, *, version: str = PREPROCESS_VERSION) -> str:
    """Insert a space after each CJK ideograph so FTS5 unicode61 can tokenize.

    ``str.translate`` does the substitution in one C-level pass with no
    intermediate list, which matters because this runs once per FTS term and
    once per retrieved candidate on every turn. The mapping leaves every
    non-CJK character untouched, so the output is byte-identical to the
    previous per-character loop.
    """
    if version != PREPROCESS_VERSION:
        raise ValueError(f"unknown chinese preprocess version: {version}")
    return s.translate(_CJK_TABLE)


@dataclass(frozen=True, slots=True)
class Assertion:
    id: str
    subject: str
    predicate: str
    object: str
    confidence: float
    status: str
    source_evidence_id: str | None
    created_at: str
    updated_at: str
    importance_level: int = 0
    event_time: str | None = None
    event_time_order: float | None = None
    revision: int = 0
    #: The assertion that replaced this one, when status is 'superseded'.
    #: P0-3: recorded since the schema existed but never projected, so a
    #: historical answer could not say "后来改成了X". None for active facts.
    superseded_by: str | None = None
    #: 提取加固（0063）：被选入上下文的次数与最近一次时间。
    #: 只有检索路径会带上它们；其余读取方拿到默认值，语义是「未观测」。
    #: compare=False：使用统计不是事实内容，同一事实两次检索必须仍然相等。
    selected_count: int = field(default=0, compare=False)
    last_selected_at: str | None = field(default=None, compare=False)

    def display(self) -> str:
        return f"{self.subject}:{self.predicate}={self.object}"


class CognitionStore:
    def __init__(
        self,
        engine: AsyncEngine,
        *,
        ranking_signals: tuple[RankingSignal, ...] | None = None,
        ranking_registry: RankingSignalRegistry | None = None,
    ) -> None:
        self._engine = engine
        if ranking_signals is not None and ranking_registry is not None:
            raise ValueError("provide ranking_signals or ranking_registry, not both")
        if ranking_registry is not None:
            self._ranking_signals = ranking_registry.signals
        elif ranking_signals is None:
            self._ranking_signals = DEFAULT_RANKING_REGISTRY.signals
        else:
            self._ranking_signals = validate_ranking_signals(ranking_signals)

    @contextlib.asynccontextmanager
    async def _tx(self, conn: AsyncConnection | None):
        """Run on the caller's transaction when shared, else open a new one."""
        if conn is not None:
            yield conn
            return
        async with self._engine.begin() as own:
            yield own

    async def append_evidence(
        self,
        *,
        content: str,
        source: str,
        kind: str = "user_turn",
        conversation_id: str | None = None,
        run_id: str | None = None,
        occurred_at: str | None = None,
        message_id: str | None = None,
        _conn: AsyncConnection | None = None,
    ) -> str:
        eid = str(uuid.uuid4())
        ts = _utc_now()
        async with self._tx(_conn) as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO evidence_events
                        (id, conversation_id, run_id, kind, source, content,
                         occurred_at, recorded_at, message_id)
                    VALUES (:id, :cid, :rid, :kind, :src, :content, :occ, :rec, :mid)
                    """
                ),
                {
                    "id": eid,
                    "cid": conversation_id,
                    "rid": run_id,
                    "kind": kind,
                    "src": source,
                    "content": content,
                    "occ": occurred_at or ts,
                    "rec": ts,
                    "mid": message_id,
                },
            )
        return eid

    async def recent_citable_evidence(
        self, *, conversation_id: str, limit: int = 8
    ) -> list[dict[str, Any]]:
        """Sources a person or she may still cite, newest first (11.5 B4).

        Two deliberate exclusions:

        - **Tombstoned evidence is not offered.** The raw ledger keeps forgotten
          rows for management, but a row the user erased must not be pickable as
          the ground for new work -- that would let a forget be undone by the next
          citation of the same id.
        - **Scoped to one conversation.** `idx_evidence_conversation` covers
          (conversation_id, recorded_at), so this is an index range read; asking
          for "the most recent evidence anywhere" would be a scan and a sort over
          the whole ledger for a picker whose context is the conversation on screen.

        The snippet is short on purpose: enough to tell two sources apart, not a
        way to page through the ledger's contents over the IPC surface.
        """
        capped = max(1, min(int(limit), 50))
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT e.id, e.kind, e.source, substr(e.content, 1, 40),
                               e.occurred_at
                        FROM evidence_events e
                        WHERE e.conversation_id = :cid
                          AND NOT EXISTS (SELECT 1 FROM memory_tombstones t
                                          WHERE t.target_id = e.id)
                        ORDER BY e.recorded_at DESC, e.rowid DESC LIMIT :lim
                        """
                    ),
                    {"cid": conversation_id, "lim": capped},
                )
            ).all()
        return [
            {
                "evidence_id": r[0],
                "kind": r[1],
                "source": r[2],
                "snippet": str(r[3] or ""),
                "occurred_at": r[4],
            }
            for r in rows
        ]

    async def is_tombstoned(self, target_type: str, target_id: str) -> bool:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT 1 FROM memory_tombstones WHERE target_type = :t AND target_id = :i"
                    ),
                    {"t": target_type, "i": target_id},
                )
            ).first()
        return row is not None

    async def tombstone(self, target_type: str, target_id: str, reason: str = "") -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO memory_tombstones (target_type, target_id, reason, created_at)
                    VALUES (:t, :i, :r, :ts)
                    ON CONFLICT(target_id) DO UPDATE SET reason = excluded.reason
                    """
                ),
                {"t": target_type, "i": target_id, "r": reason, "ts": _utc_now()},
            )

    async def upsert_assertion(
        self,
        *,
        subject: str,
        predicate: str,
        object: str,
        source_evidence_id: str | None,
        confidence: float = 1.0,
        importance: ImportanceSignal | None = None,
        _conn: AsyncConnection | None = None,
    ) -> Assertion | None:
        """Commit sourced assertions, preserving independent preferences and revisions."""
        if not math.isfinite(confidence) or not 0 <= confidence <= 1:
            raise ValueError("confidence must be between 0 and 1")
        if not all(part.strip() for part in (subject, predicate, object)):
            raise ValueError("assertion fields must not be empty")
        if importance is not None:
            if source_evidence_id is None:
                raise ValueError("explicit importance requires source evidence")
            try:
                importance = ImportanceSignal(
                    level=ImportanceLevel(int(importance.level)),
                    basis=ImportanceBasis(str(importance.basis)),
                )
            except (AttributeError, TypeError, ValueError) as exc:
                raise ValueError("invalid explicit importance signal") from exc
        now = _utc_now()
        aid = str(uuid.uuid4())
        async with self._tx(_conn) as conn:
            # Acquire the SQLite writer before checking sources; forget and encoding
            # must not commit against different views of the tombstones.
            await conn.execute(
                text("UPDATE memory_context_state SET revision = revision WHERE id=1")
            )
            evidence_time = now
            evidence_occurred_at = now
            evidence_event_jd: float | None = None
            evidence_sequence = None
            if source_evidence_id is not None:
                # One read, three questions. The evidence row, whether its key is
                # tombstoned, and whether a non-active assertion already carries this
                # same (evidence, subject, predicate, object) all describe the same
                # incoming fact, and were three round trips. The outcomes stay
                # distinct and stay in order: no evidence row raises, a tombstone
                # returns None, a replay returns None.
                #
                # The replay probe selects 1 rather than a.status because the check
                # is "a such row exists"; the old `if replay:` on a status value was
                # accidentally reading the column as part of the test.
                evidence = (
                    await conn.execute(
                        text(
                            """
                            SELECT
                                ev.occurred_at,
                                ev.recorded_at,
                                ev.rowid,
                                COALESCE(
                                    julianday(ev.occurred_at),
                                    julianday(ev.recorded_at)
                                ) AS event_jd,
                                (
                                    SELECT 1 FROM memory_tombstones mt
                                    WHERE (mt.target_type = 'evidence'
                                           AND mt.target_id = :ev)
                                       OR (mt.target_type = 'assertion_key'
                                           AND mt.target_id = :key
                                           AND mt.created_at >= ev.recorded_at)
                                    LIMIT 1
                                ) AS blocked,
                                (
                                    SELECT 1
                                    FROM assertions a
                                    JOIN assertion_sources s ON s.assertion_id = a.id
                                    WHERE s.evidence_id = :ev AND a.subject = :s
                                      AND a.predicate = :p AND a.object = :o
                                      AND a.status != 'active'
                                    LIMIT 1
                                ) AS replayed
                            FROM evidence_events ev
                            WHERE ev.id = :ev
                            """
                        ),
                        {
                            "ev": source_evidence_id,
                            "key": f"{subject}:{predicate}",
                            "s": subject,
                            "p": predicate,
                            "o": object,
                        },
                    )
                ).first()
                if evidence is None:
                    raise ValueError("unknown source evidence")
                (
                    evidence_occurred_at_raw,
                    evidence_time,
                    evidence_sequence,
                    evidence_event_jd_raw,
                    blocked,
                    replayed,
                ) = evidence
                evidence_event_jd = (
                    float(evidence_event_jd_raw)
                    if evidence_event_jd_raw is not None
                    else None
                )
                evidence_occurred_at = (
                    evidence_occurred_at_raw
                    if evidence_event_jd is not None
                    else evidence_time
                )
                if blocked:
                    return None
                if replayed:
                    return None
            else:
                # Unsourced caller proposals are never treated as explicit user facts.
                confidence = min(confidence, 0.35)
            multi = predicate in MULTI_VALUED_PREDICATES
            opposite = {
                "likes": "dislikes",
                "dislikes": "likes",
                "name_avoid": "name",
                "name": "name_avoid",
            }.get(predicate, predicate)
            prior = (
                (
                    await conn.execute(
                        text("""
                        SELECT a.*, COALESCE(sal.level, 0) AS importance_level,
                               sal.basis AS importance_basis,
                               sal.source_evidence_id AS importance_source_evidence_id,
                               (
                                   SELECT COALESCE(
                                       julianday(se.occurred_at),
                                       julianday(se.recorded_at)
                                   )
                                   FROM evidence_events se
                                   WHERE se.id = sal.source_evidence_id
                               ) AS importance_event_jd,
                               COALESCE(
                                   (
                                       SELECT MAX(
                                            COALESCE(
                                                julianday(source_event.occurred_at),
                                                julianday(source_event.recorded_at)
                                            )
                                       )
                                       FROM assertion_sources source_link
                                       JOIN evidence_events source_event
                                         ON source_event.id = source_link.evidence_id
                                       WHERE source_link.assertion_id = a.id
                                         AND source_link.relation = 'supports'
                                   ),
                                   julianday(a.created_at)
                               ) AS assertion_event_jd
                        FROM assertions a
                        LEFT JOIN assertion_salience sal
                          ON sal.assertion_id = a.id AND sal.status = 'active'
                        WHERE a.subject = :s AND a.status = 'active'
                          AND ((a.predicate = :p AND (:multi = 0 OR a.object = :o))
                               OR (a.predicate = :opposite AND a.object = :o))
                        ORDER BY assertion_event_jd DESC, a.updated_at DESC, a.id ASC
                    """),
                        {
                            "s": subject,
                            "p": predicate,
                            "o": object,
                            "multi": int(multi),
                            "opposite": opposite,
                        },
                    )
                )
                .mappings()
                .all()
            )
            for row in prior:
                if row["predicate"] == predicate and row["object"] == object:
                    if source_evidence_id:
                        # Site 2 (assertion-revision-index spec §2.2): the fact's
                        # *support* changed, so the row's revision must move whether
                        # this evidence attaches for the first time or restates the
                        # slot with a NEW source. The old arm only bumped when
                        # source_evidence_id was NULL, so a restated fact kept its old
                        # revision and every cached vector for it looked current.
                        changed_support = row["source_evidence_id"] is None or str(
                            source_evidence_id
                        ) != str(row["source_evidence_id"])
                        await conn.execute(
                            text("""
                            INSERT OR IGNORE INTO assertion_sources
                                (assertion_id, evidence_id, created_at) VALUES (:a, :e, :ts)
                        """),
                            {"a": row["id"], "e": source_evidence_id, "ts": now},
                        )
                        if changed_support:
                            await conn.execute(
                                text("""
                                UPDATE assertions SET source_evidence_id = :ev, confidence = :c,
                                    revision = revision + 1,
                                    updated_at = :ts WHERE id = :id
                            """),
                                {
                                    "ev": source_evidence_id,
                                    "c": confidence,
                                    "ts": now,
                                    "id": row["id"],
                                },
                            )
                            row = {
                                **row,
                                "source_evidence_id": source_evidence_id,
                                "confidence": confidence,
                                "updated_at": now,
                                "revision": int(row["revision"]) + 1,
                            }
                    if importance is not None:
                        same_signal = (
                            int(row["importance_level"]) == int(importance.level)
                            and row["importance_basis"] == str(importance.basis)
                        )
                        importance_is_not_late = (
                            evidence_event_jd is None
                            or row["importance_event_jd"] is None
                            or evidence_event_jd >= float(row["importance_event_jd"])
                        )
                        if not same_signal and importance_is_not_late:
                            await _record_assertion_importance(
                                conn,
                                assertion_id=str(row["id"]),
                                source_evidence_id=source_evidence_id,
                                importance=importance,
                                created_at=now,
                            )
                            row = {**row, "importance_level": int(importance.level)}
                    return _assertion_from_row(row)
                latest_source = (
                    await conn.execute(
                        text("""
                    SELECT MAX(e.rowid)
                    FROM assertion_sources s
                    JOIN evidence_events e ON e.id = s.evidence_id
                    WHERE s.assertion_id = :id AND s.relation = 'supports'
                """),
                        {"id": row["id"]},
                    )
                ).scalar_one()
                if latest_source and (
                    evidence_sequence is None or latest_source > evidence_sequence
                ):
                    return None
            latest_prior = prior[0] if prior else None
            late_conflict = bool(
                latest_prior is not None
                and evidence_event_jd is not None
                and latest_prior["assertion_event_jd"] is not None
                and evidence_event_jd < float(latest_prior["assertion_event_jd"])
            )
            # `prior` is the slot's conflict set: the same predicate (plus, for a
            # multi-valued predicate, the same object) or the opposite predicate on the
            # same object. Only the opposite-predicate rows are a *contradiction*; a
            # same-predicate row is a revision, and revisions must keep working whatever
            # the confidences say -- someone who changes their name is not outranked by
            # their old one. Certainty therefore blocks a fuzzier contradiction only.
            contradicted = [
                row
                for row in prior
                if str(row["predicate"]) != predicate
                and float(row["confidence"] or 0.0) > confidence
            ]
            if contradicted:
                # A later, fuzzier proposal must not retire an earlier explicit statement:
                # likes/加班 stated by the user (confidence 1.0) used to be superseded by a
                # derived dislikes/加班 (0.7) merely because it arrived second. Refusing it
                # also stops both readings from staying active at once. Explicit
                # self-corrections still apply, since their confidences are equal.
                return None
            for row in (() if late_conflict else prior):
                await _retire_assertion(conn, str(row["id"]), replaced_by=aid, now=now)
            await conn.execute(
                text(
                    """
                    INSERT INTO assertions
                        (id, subject, predicate, object, confidence, status,
                         source_evidence_id, created_at, updated_at, superseded_by, revision)
                    VALUES
                        (:id, :s, :p, :o, :c, :st, :ev, :ts, :ts, :superseded_by, 1)
                    """
                ),
                {
                    "id": aid,
                    "s": subject,
                    "p": predicate,
                    "o": object,
                    "c": confidence,
                    "st": (
                        AssertionStatus.SUPERSEDED.value
                        if late_conflict
                        else AssertionStatus.ACTIVE.value
                    ),
                    "ev": source_evidence_id,
                    "ts": now,
                    "superseded_by": str(latest_prior["id"]) if late_conflict else None,
                },
            )
            if source_evidence_id:
                await conn.execute(
                    text("""
                    INSERT INTO assertion_sources (assertion_id, evidence_id, created_at)
                    VALUES (:a, :e, :ts)
                """),
                    {"a": aid, "e": source_evidence_id, "ts": now},
                )
            if importance is not None:
                await _record_assertion_importance(
                    conn,
                    assertion_id=aid,
                    source_evidence_id=str(source_evidence_id),
                    importance=importance,
                    created_at=now,
                )
            await conn.execute(
                text(
                    """
                    INSERT INTO assertion_search
                        (assertion_id, subject, predicate, object)
                    VALUES (:id, :s, :p, :o)
                    """
                ),
                {
                    "id": aid,
                    "s": preprocess_chinese(subject),
                    "p": preprocess_chinese(predicate),
                    "o": preprocess_chinese(object),
                },
            )
        return Assertion(
            id=aid,
            subject=subject,
            predicate=predicate,
            object=object,
            confidence=confidence,
            status=(
                AssertionStatus.SUPERSEDED.value
                if late_conflict
                else AssertionStatus.ACTIVE.value
            ),
            source_evidence_id=source_evidence_id,
            created_at=now,
            updated_at=now,
            importance_level=int(importance.level) if importance is not None else 0,
            event_time=evidence_occurred_at if source_evidence_id else now,
            event_time_order=evidence_event_jd,
            # Born at revision 1 (spec §2.2 site 1). The dataclass is the baseline
            # every later revision comparison reads; leaving the default 0 here
            # made freshly written facts look pre-migration stale.
            revision=1,
        )

    async def search_active(
        self,
        query: str,
        limit: int = 8,
        *,
        interpreted_as: str | None = None,
        object_hint: str | None = None,
        object_scope: str | None = None,
        time_since: str | None = None,
        time_until: str | None = None,
        trace_mode: RetrievalTraceMode = "persist",
    ) -> list[Assertion]:
        """Selected facts for a query.

        Callers that also need the retrieval trace id use
        ``search_active_with_trace``; this wrapper keeps the common call site
        free of an unused second return value. ``trace_mode="ephemeral"``
        skips the trace row AND the retrieval-strength reinforcement — a
        read-only consumer (the memory_expand tool) must not make「查得越多
        排得越高」的回路成立。
        """
        selected, _trace_id = await self.search_active_with_trace(
            query,
            limit,
            interpreted_as=interpreted_as,
            object_hint=object_hint,
            object_scope=object_scope,
            time_since=time_since,
            time_until=time_until,
            trace_mode=trace_mode,
        )
        return selected

    async def search_active_with_trace(
        self,
        query: str,
        limit: int = 8,
        *,
        interpreted_as: str | None = None,
        object_hint: str | None = None,
        object_scope: str | None = None,
        time_since: str | None = None,
        time_until: str | None = None,
        trace_mode: RetrievalTraceMode = "persist",
    ) -> tuple[list[Assertion], str | None]:
        """Selected facts plus the id of the retrieval trace row just written."""
        from sora.cognition.retrieval import retrieve_assertions

        return await retrieve_assertions(
            self._engine,
            query,
            limit,
            interpreted_as=interpreted_as,
            object_hint=object_hint,
            object_scope=object_scope,
            ranking_signals=self._ranking_signals,
            trace_mode=trace_mode,
            time_since=time_since,
            time_until=time_until,
        )

    async def search_active_with_diagnosis(
        self,
        query: str,
        limit: int = 8,
        *,
        interpreted_as: str | None = None,
        object_hint: str | None = None,
        object_scope: str | None = None,
        time_since: str | None = None,
        time_until: str | None = None,
        trace_mode: RetrievalTraceMode = "persist",
    ) -> RetrievalResult:
        """Selected facts, trace id and the reading diagnosis for this query."""
        from sora.cognition.retrieval import retrieve_assertions_with_diagnosis

        return await retrieve_assertions_with_diagnosis(
            self._engine,
            query,
            limit,
            interpreted_as=interpreted_as,
            object_hint=object_hint,
            object_scope=object_scope,
            ranking_signals=self._ranking_signals,
            trace_mode=trace_mode,
            time_since=time_since,
            time_until=time_until,
        )

    async def triggered_by_context(
        self,
        context_text: str,
        *,
        exclude_ids: set[str] | None = None,
        limit: int = 2,
    ) -> list[Assertion]:
        """最近对话内容被动触发的活动断言（触发式记忆通道）。"""
        from sora.cognition.triggers import triggered_assertions

        return await triggered_assertions(
            self._engine, context_text, exclude_ids=exclude_ids or set(), limit=limit
        )

    def fuse_ranked_candidates(
        self,
        primary: list[Assertion],
        secondary: list[Assertion],
        *,
        allow_secondary_only: bool = False,
    ) -> list[Assertion]:
        """Fuse a policy-approved list with a secondary ranker, e.g. local vectors."""
        return fuse_ranked_assertions(
            primary,
            secondary,
            ranking_signals=self._ranking_signals,
            allow_secondary_only=allow_secondary_only,
        )

    async def get_assertions(self, ids: list[str]) -> list[Assertion]:
        """Read assertions by id through the same projection the routes select with.

        One projection rather than a second hand-written column list: the vector
        fusion path reads through here, and the narrower list it used to have left
        those facts without event_time, without superseded_by and without strength
        counters -- fields the renderer and the ranking both read.

        The return value keeps the caller's order and repeats: one row per requested
        id, so a duplicated id yields the same assertion twice. A caller that wants
        distinct facts deduplicates its own list first.
        """

        if not ids:
            return []
        from sora.cognition.retrieval import (  # noqa: SLF001 - the shared projection
            _COLUMNS,
            _EVENT_JOIN,
            _SALIENCE_JOIN,
            _STATS_JOIN,
        )

        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        f"""
                        SELECT {_COLUMNS}
                        FROM assertions a
                        {_EVENT_JOIN}
                        {_SALIENCE_JOIN}
                        {_STATS_JOIN}
                        WHERE a.id IN :ids
                        """
                    ).bindparams(bindparam("ids", expanding=True)),
                    {"ids": list(dict.fromkeys(ids))},
                )
            ).mappings().all()
        found = {str(row["id"]): _assertion_from_row(row) for row in rows}
        return [found[item] for item in ids if item in found]

    async def reinforce_assertions(self, ids: list[str], *, at: str | None = None) -> int:
        """Count facts that reached the prompt through a channel outside the trace.

        The lexical route records its own selection inside the trace transaction.
        A fact the independent vector channel added was not part of that write, so
        without this it never gains strength and that channel can never teach the
        ranker anything. Only facts that actually shipped are passed here.
        """

        requested = [item for item in dict.fromkeys(ids) if item]
        if not requested:
            return 0
        stamp = at or _utc_now()
        async with self._engine.begin() as conn:
            # 只写库里真有的行：`assertion_id` 上有外键，一个已删除的 id 会让整批
            # INSERT 失败并抛错，而计数是强化排序的旁路记账，不该中断一轮回复。
            unique = [
                str(row[0])
                for row in (
                    await conn.execute(
                        text("SELECT id FROM assertions WHERE id IN :ids").bindparams(
                            bindparam("ids", expanding=True)
                        ),
                        {"ids": requested},
                    )
                ).all()
            ]
            if not unique:
                return 0
            await conn.execute(
                text(
                    """
                    INSERT INTO assertion_retrieval_stats
                        (assertion_id, selected_count, last_selected_at)
                    VALUES (:id, 1, :at)
                    ON CONFLICT(assertion_id) DO UPDATE SET
                        selected_count = selected_count + 1,
                        last_selected_at = excluded.last_selected_at
                    """
                ),
                [{"id": item, "at": stamp} for item in unique],
            )
        return len(unique)

    async def prompt_nickname(self, fallback: str | None) -> str | None:
        """Explicit name corrections outrank onboarding, including stale callers."""
        from sora.cognition.retrieval import resolve_current_nickname

        # This is an internal prompt read, not a user-visible memory query. It
        # uses the same answerability/prefetch/ranking contracts as production
        # retrieval, but skips generic query parsing and trace construction.
        return await resolve_current_nickname(
            self._engine,
            fallback,
            ranking_signals=self._ranking_signals,
        )

    async def critical_baseline_assertions(self, limit: int = 8) -> list[Assertion]:
        """Active assertions whose *active* salience row is CRITICAL (level=2).

        The frozen baseline (design: memory-frozen-baseline-20261010): explicit
        boundaries and user-declared importance must sit in every prompt turn
        regardless of query relevance -- retrieval routing decides what is
        *relevant*, this read decides what is *always present*. Re-read per
        turn, so forget/supersede/tombstone take effect on the next turn with
        assertion-level granularity and no invalidation events to enumerate.
        """
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT a.id, a.subject, a.predicate, a.object, a.confidence,
                               a.status, a.source_evidence_id, a.created_at, a.updated_at,
                               sal.level AS importance_level, sal.basis AS salience_basis,
                               a.revision AS revision
                        FROM assertions a
                        JOIN assertion_salience sal
                          ON sal.assertion_id = a.id AND sal.status = 'active'
                        WHERE a.status = :st AND sal.level = :critical
                        ORDER BY a.updated_at DESC
                        LIMIT :lim
                        """
                    ),
                    {
                        "st": AssertionStatus.ACTIVE.value,
                        "critical": int(ImportanceLevel.CRITICAL),
                        "lim": limit,
                    },
                )
            ).all()
        return [
            Assertion(
                id=r[0],
                subject=r[1],
                predicate=r[2],
                object=r[3],
                confidence=float(r[4]),
                status=r[5],
                source_evidence_id=r[6],
                created_at=r[7],
                updated_at=r[8],
                importance_level=int(r[9]),
                revision=int(r[11]),
            )
            for r in rows
        ]

    async def list_active_assertions(self, limit: int = 20) -> list[Assertion]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT a.id, a.subject, a.predicate, a.object, a.confidence, a.status,
                               a.source_evidence_id, a.created_at, a.updated_at,
                               COALESCE(sal.level, 0) AS importance_level, a.revision
                        FROM assertions a
                        LEFT JOIN assertion_salience sal
                          ON sal.assertion_id = a.id AND sal.status = 'active'
                        WHERE a.status = :st
                        ORDER BY updated_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"st": AssertionStatus.ACTIVE.value, "lim": limit},
                )
            ).all()
        return [
            Assertion(
                id=r[0],
                subject=r[1],
                predicate=r[2],
                object=r[3],
                confidence=float(r[4]),
                status=r[5],
                source_evidence_id=r[6],
                created_at=r[7],
                updated_at=r[8],
                importance_level=int(r[9]),
                revision=int(r[10]),
            )
            for r in rows
        ]

    async def forget_assertion(self, assertion_id: str, reason: str = "user_forget") -> bool:
        from sora.cognition.lifecycle import forget_assertion

        return await forget_assertion(self._engine, assertion_id, reason)

    async def retract_assertion(
        self,
        *,
        subject: str,
        predicate: str,
        object: str,
        source_evidence_id: str,
        _conn: AsyncConnection | None = None,
    ) -> Assertion | None:
        """Withdraw the active fact the user just negated, keeping it answerable as history.

        Superseded with no replacement row: the statement was true until they took it back,
        so an earlier/以前 question still answers it, and a later restatement creates a new
        active row (unlike ``forget_assertion``, which tombstones and blocks re-learning for
        privacy deletion). The negating message is not written as a supporting source --
        ``assertion_sources`` is read as support everywhere downstream -- it reaches the
        record through the caller's commit trace, and the retired row keeps its own
        original evidence.
        """
        now = _utc_now()
        async with self._tx(_conn) as conn:
            row = (
                (
                    await conn.execute(
                        text("""
                        SELECT * FROM assertions
                        WHERE subject = :s AND predicate = :p AND object = :o
                          AND status = :active
                        ORDER BY updated_at DESC, id ASC
                        LIMIT 1
                    """),
                        {
                            "s": subject,
                            "p": predicate,
                            "o": object,
                            "active": AssertionStatus.ACTIVE.value,
                        },
                    )
                )
                .mappings()
                .first()
            )
            if row is None:
                return None
            await _retire_assertion(conn, str(row["id"]), replaced_by=None, now=now)
            return _assertion_from_row(row)

    async def evidence_quotes_for(
        self, assertions: Sequence[Assertion]
    ) -> dict[str, str]:
        """Source-row wording per assertion id, for prompt citation anchors.

        One query for the whole selected page (design:
        evidence-citation-injection-20261010): the ids are the assertions'
        ``source_evidence_id`` values, deduplicated. Tombstoned evidence rows
        are filtered the same way ``explain`` filters its sources, so a
        forgotten source contributes no quote -- an active assertion whose
        source row is gone (e.g. partial legacy data) simply maps to nothing.
        Assertions without a source id map to nothing too; the renderer then
        omits ``q`` and the fact keeps its unsourced shape.
        """

        wanted: dict[str, str] = {}
        for assertion in assertions:
            if assertion.source_evidence_id:
                wanted[assertion.source_evidence_id] = assertion.id
        if not wanted:
            return {}
        async with self._engine.connect() as conn:
            rows = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT e.id, e.content
                            FROM evidence_events e
                            WHERE e.id IN :ids
                              AND NOT EXISTS (
                                  SELECT 1 FROM memory_tombstones t
                                  WHERE t.target_type = 'evidence' AND t.target_id = e.id
                              )
                            """
                        ).bindparams(bindparam("ids", expanding=True)),
                        {"ids": list(wanted)},
                    )
                )
                .all()
            )
        quotes: dict[str, str] = {}
        for evidence_id, content in rows:
            text_value = str(content or "").strip()
            if text_value:
                quotes[wanted[str(evidence_id)]] = text_value
        return quotes

    async def explain(self, assertion_id: str) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            row = (
                (
                    await conn.execute(
                        text("SELECT * FROM assertions WHERE id = :id"), {"id": assertion_id}
                    )
                )
                .mappings()
                .first()
            )
            if row is None or row["status"] == AssertionStatus.DELETED:
                return None
            importance = (
                (
                    await conn.execute(
                        text("""
                SELECT level, basis, source_evidence_id, created_at
                FROM assertion_salience
                WHERE assertion_id = :id AND status = 'active'
            """),
                        {"id": assertion_id},
                    )
                )
                .mappings()
                .first()
            )
            sources = (
                (
                    await conn.execute(
                        text("""
                SELECT e.id, e.kind, e.source, e.content, e.occurred_at,
                       e.conversation_id, e.message_id
                FROM assertion_sources s JOIN evidence_events e ON e.id = s.evidence_id
                WHERE s.assertion_id = :id
                  AND NOT EXISTS (SELECT 1 FROM memory_tombstones t
                                  WHERE t.target_type = 'evidence' AND t.target_id = e.id)
                ORDER BY e.recorded_at
            """),
                        {"id": assertion_id},
                    )
                )
                .mappings()
                .all()
            )
            revisions = (
                (
                    await conn.execute(
                        text("""
                SELECT id, predicate, object, status, created_at FROM assertions
                WHERE superseded_by = :id AND status != 'deleted'
                ORDER BY created_at
            """),
                        {"id": assertion_id},
                    )
                )
                .mappings()
                .all()
            )
        return {
            "assertion": dict(row),
            "importance": (
                {
                    "level": int(importance["level"]),
                    "basis": importance["basis"],
                    "source_evidence_id": importance["source_evidence_id"],
                    "created_at": importance["created_at"],
                }
                if importance is not None
                else None
            ),
            "sources": [dict(s) for s in sources],
            "previous_versions": [dict(r) for r in revisions],
            "epistemic_kind": "user_statement" if sources else "unsourced",
        }

    async def save_working_memory(
        self,
        *,
        conversation_id: str | None,
        retrieved: list[dict[str, Any]],
        recent: list[dict[str, Any]],
    ) -> None:
        now = _utc_now()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO working_memory
                        (id, conversation_id, retrieved_json, recent_json, updated_at)
                    VALUES (1, :cid, :ret, :rec, :ts)
                    ON CONFLICT(id) DO UPDATE SET
                        conversation_id = excluded.conversation_id,
                        retrieved_json = excluded.retrieved_json,
                        recent_json = excluded.recent_json,
                        updated_at = excluded.updated_at
                    """
                ),
                {
                    "cid": conversation_id,
                    "ret": json.dumps(retrieved, ensure_ascii=False),
                    "rec": json.dumps(recent, ensure_ascii=False),
                    "ts": now,
                },
            )

    async def load_working_memory(self) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT conversation_id, retrieved_json, recent_json, updated_at "
                        "FROM working_memory WHERE id = 1"
                    )
                )
            ).first()
        if row is None:
            return None
        return {
            "conversation_id": row[0],
            "retrieved": json.loads(row[1] or "[]"),
            "recent": json.loads(row[2] or "[]"),
            "updated_at": row[3],
        }

    async def user_model_facts(self, limit: int = 200) -> list[dict[str, Any]]:
        """Read-only UserModel facts view (C0): active user-subject assertions only.

        Bounded on purpose. This is a view for a snapshot/status payload, not the
        retrieval path, and it had no limit: on a database with 10000 facts it
        materialised and serialised every row, costing 53 ms and growing linearly.
        Callers that need everything should page explicitly.
        """
        try:
            bounded = max(1, min(2000, int(limit)))
        except (TypeError, ValueError, OverflowError):
            bounded = 200
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT a.id, a.subject, a.predicate, a.object, a.confidence,
                               a.updated_at, COALESCE(sal.level, 0) AS importance_level
                        FROM assertions a
                        LEFT JOIN assertion_salience sal
                          ON sal.assertion_id = a.id AND sal.status = 'active'
                        WHERE a.subject = 'user' AND a.status = :st
                        ORDER BY updated_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"st": AssertionStatus.ACTIVE.value, "lim": bounded},
                )
            ).all()
        return [
            {
                "id": r[0],
                "subject": r[1],
                "predicate": r[2],
                "object": r[3],
                "confidence": float(r[4]),
                "updated_at": r[5],
                "importance_level": int(r[6]),
            }
            for r in rows
        ]


async def _retire_assertion(
    conn: AsyncConnection, assertion_id: str, *, replaced_by: str | None, now: str
) -> None:
    """Take one fact out of every channel that can still answer it.

    The contradiction/revision path and the retraction path need the same four writes; a
    second copy of them is how a retired fact keeps answering through a stale index.
    """
    await conn.execute(
        text("""
            UPDATE assertions
            SET status = :st, superseded_by = :new, revision = revision + 1, updated_at = :ts
            WHERE id = :id
        """),
        {"st": AssertionStatus.SUPERSEDED.value, "new": replaced_by, "ts": now, "id": assertion_id},
    )
    await conn.execute(
        text("DELETE FROM assertion_search WHERE assertion_id = :id"), {"id": assertion_id}
    )
    await conn.execute(
        text("DELETE FROM embedding_cache WHERE target_id = :id"), {"id": assertion_id}
    )
    await conn.execute(
        text("""
            UPDATE index_outbox SET state = 'dropped', payload = NULL
            WHERE target_id = :id AND state = 'pending'
        """),
        {"id": assertion_id},
    )


def _assertion_from_row(row: Any) -> Assertion:
    values = {
        name: row[name]
        for name in Assertion.__dataclass_fields__
        if name in row
    }
    values.setdefault("importance_level", 0)
    return Assertion(**values)


async def _record_assertion_importance(
    conn: AsyncConnection,
    *,
    assertion_id: str,
    source_evidence_id: str,
    importance: ImportanceSignal,
    created_at: str,
) -> None:
    await conn.execute(
        text("""
            UPDATE assertion_salience
            SET status = 'superseded'
            WHERE assertion_id = :assertion_id AND status = 'active'
        """),
        {"assertion_id": assertion_id},
    )
    await conn.execute(
        text("""
            INSERT INTO assertion_salience
                (salience_id, assertion_id, level, basis, source_evidence_id, status, created_at)
            VALUES (:id, :assertion_id, :level, :basis, :evidence_id, 'active', :created_at)
        """),
        {
            "id": str(uuid.uuid4()),
            "assertion_id": assertion_id,
            "level": int(importance.level),
            "basis": str(importance.basis),
            "evidence_id": source_evidence_id,
            "created_at": created_at,
        },
    )
