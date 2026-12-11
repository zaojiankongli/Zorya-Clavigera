from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

logger = logging.getLogger(__name__)

_THANKS = re.compile(r"(?:谢谢|感谢|多谢)")
_COMPLAIN = re.compile(r"(?:你很烦|别这样|我很失望|你让我生气)")
_BOUNDARY = re.compile(r"(?:别叫我|不要叫我|请不要|以后别)")
_APOLOGY = re.compile(r"(?:对不起|抱歉|我错了)")
_ACCEPT_REPAIR = re.compile(r"(?:没关系|好的谢谢|理解)")

DEFAULT_STANCE = "我是早空：重视连续性、诚实与边界；不假装记得未发生的事，不为了讨好改写核心立场。"

# Stage derivation (companion-life-slice §2): the numeric pair becomes one
# named stage the prompt, the TTS temperature and the shell quote -- three
# consumers, one function, so they cannot disagree about "what we are".
# Thresholds are monotone in both dimensions and start at FRIENDLY: the row's
# own initial values (trust 0.5, familiarity 0.1) must land on 朋友, because
# the product promise is "we begin as friends".
STAGE_ACQUAINTANCE = "新识"
STAGE_FRIEND = "朋友"
STAGE_CLOSE = "挚友"
STAGE_RAPPORT = "默契"


def relationship_stage(trust: float, familiarity: float) -> str:
    if trust >= 0.75 and familiarity >= 0.5:
        return STAGE_RAPPORT
    if trust >= 0.6 and familiarity >= 0.3:
        return STAGE_CLOSE
    if trust >= 0.45:
        return STAGE_FRIEND
    return STAGE_ACQUAINTANCE


# How ordinary time together moves familiarity (audit G-03, step 2):
# 「阶段由三个可数指标推进：有效互动轮次 + 相处天数 + 共同完成事项数」.
#
# The ruler's limit (product spec §92) is that these numbers shape EXPRESSION,
# never permissions. So they do not touch trust at all -- trust still moves only
# on real signals (thanks/complaint/boundary/apology) -- and they only raise a
# CEILING on familiarity: days and turns set how familiar a relationship CAN
# become, and each ordinary turn adds one small step toward that ceiling.
# Without this, a thousand ordinary turns left familiarity at 0.1 forever.
ORDINARY_TURN_FAMILIARITY = 0.0005
FAMILIARITY_CEILING_BASE = 0.10
FAMILIARITY_DAYS_WEIGHT = 0.003
FAMILIARITY_DAYS_CAP = 0.20
FAMILIARITY_TURNS_WEIGHT = 0.0005
FAMILIARITY_TURNS_CAP = 0.20
FAMILIARITY_SHARED_WEIGHT = 0.02
FAMILIARITY_SHARED_CAP = 0.20
FAMILIARITY_CEILING_MAX = 0.90


def familiarity_ceiling(
    *, days_known: int, effective_turns: int, shared_done: int
) -> float:
    """How far time together may carry familiarity (the measured ceiling)."""

    ceiling = (
        FAMILIARITY_CEILING_BASE
        + min(FAMILIARITY_DAYS_CAP, max(0, days_known) * FAMILIARITY_DAYS_WEIGHT)
        + min(FAMILIARITY_TURNS_CAP, max(0, effective_turns) * FAMILIARITY_TURNS_WEIGHT)
        + min(FAMILIARITY_SHARED_CAP, max(0, shared_done) * FAMILIARITY_SHARED_WEIGHT)
    )
    return min(FAMILIARITY_CEILING_MAX, ceiling)


# One line of how the stage should sound, per band -- wording, not a score.
_STAGE_VOICE = {
    STAGE_ACQUAINTANCE: "关系阶段：刚认识——克制、礼貌，不主动涉入对方的事。",
    STAGE_FRIEND: "关系阶段：朋友——自然相处，聊项目和日常都可以。",
    STAGE_CLOSE: "关系阶段：挚友——可以主动关心、替对方留意没做完的事。",
    STAGE_RAPPORT: "关系阶段：默契——很多话不用解释，直接搭手。",
}


@dataclass(frozen=True, slots=True)
class RelationshipPromptView:
    """Consistent, minimal relationship view used by prompt assembly."""

    core_stance: str
    trust: float
    familiarity: float
    boundaries: dict[str, Any]
    memory_revision: int


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


class SelfRelationshipStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._ensured = False

    async def ensure_row(self) -> None:
        if self._ensured:
            return
        now = _utc_now()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO self_identity (id, core_stance, version, updated_at)
                    VALUES (1, :s, 1, :ts)
                    ON CONFLICT(id) DO NOTHING
                    """
                ),
                {"s": DEFAULT_STANCE, "ts": now},
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO relationship_state
                        (id, trust, familiarity, boundary_json, last_repair_at, updated_at)
                    VALUES (1, 0.5, 0.1, '{}', NULL, :ts)
                    ON CONFLICT(id) DO NOTHING
                    """
                ),
                {"ts": now},
            )
        self._ensured = True

    async def identity(self) -> dict[str, Any]:
        await self.ensure_row()
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT core_stance, version, updated_at FROM self_identity WHERE id = 1")
                )
            ).first()
        return {
            "core_stance": row[0],
            "version": int(row[1]),
            "updated_at": row[2],
        }

    async def relationship(self) -> dict[str, Any]:
        await self.ensure_row()
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT trust, familiarity, boundary_json, last_repair_at, updated_at
                        FROM relationship_state WHERE id = 1
                        """
                    )
                )
            ).first()
            events = (
                await conn.execute(
                    text(
                        """
                        SELECT id, kind, trust_delta, reason, created_at
                        FROM relationship_events
                        ORDER BY created_at DESC LIMIT 10
                        """
                    )
                )
            ).all()
        return {
            "trust": float(row[0]),
            "familiarity": float(row[1]),
            "stage": relationship_stage(float(row[0]), float(row[1])),
            "boundaries": json.loads(row[2] or "{}"),
            "last_repair_at": row[3],
            "updated_at": row[4],
            "recent_events": [
                {
                    "id": e[0],
                    "kind": e[1],
                    "trust_delta": float(e[2]),
                    "reason": e[3],
                    "created_at": e[4],
                }
                for e in events
            ],
        }

    async def _apply_trust(
        self, *, kind: str, delta: float, reason: str, repair: bool = False
    ) -> dict[str, Any]:
        await self.ensure_row()
        async with self._engine.begin() as conn:
            await _apply_trust_on(conn, kind=kind, delta=delta, reason=reason, repair=repair)
        return await self.relationship()

    async def ingest_user_signal(self, content: str) -> dict[str, Any] | None:
        """Explicit social signals only."""
        await self.ensure_row()
        async with self._engine.begin() as conn:
            return await ingest_user_signal_on(conn, content)

    async def note_absence(self, *, gap_days: int) -> dict[str, Any] | None:
        """Let a long silence cool the relationship (audit G-03, reverse half).

        character.md: 「反向也要能发生：长期冷落、被敷衍、发生冲突，亲密度会掉。
        她会察觉并且说出来。」 The engine only had the explicit signals (complaint
        / boundary / apology), so a user who simply stopped coming back left
        trust and familiarity frozen -- the relationship could only ever go up.

        One call per returning turn (the caller measures the gap from the
        previous message). Below the grace window nothing happens: three quiet
        days are a pause, not neglect. Both deltas are bounded per episode, so
        one long silence cools the relationship instead of erasing it.

        Returns the new trust/familiarity and the recorded deltas, or None when
        the gap was too short.
        """

        days = int(gap_days)
        if days <= ABSENCE_DECAY_AFTER_DAYS:
            return None
        beyond = days - ABSENCE_DECAY_AFTER_DAYS
        trust_delta = -min(ABSENCE_TRUST_CAP, ABSENCE_TRUST_PER_DAY * beyond)
        fam_delta = -min(ABSENCE_FAMILIARITY_CAP, ABSENCE_FAMILIARITY_PER_DAY * beyond)
        await self.ensure_row()
        async with self._engine.begin() as conn:
            result = await _apply_trust_on(
                conn,
                kind="absence",
                delta=trust_delta,
                reason=f"{days} 天没说话",
                familiarity_delta=fam_delta,
            )
        return {
            **result,
            "gap_days": days,
            "trust_delta": round(trust_delta, 4),
            "familiarity_delta": round(fam_delta, 4),
        }

    def trust_band(self, trust: float) -> str:
        if trust >= 0.75:
            return "high"
        if trust >= 0.45:
            return "medium"
        return "low"

    async def prompt_snippet(self) -> str:
        view = await self.prompt_view()
        stage = relationship_stage(view.trust, view.familiarity)
        bounds = view.boundaries.get("items") or []
        epochs = view.boundaries.get("item_revisions") or [0] * len(bounds)
        bounds = [
            bound
            for bound, epoch in zip(bounds, epochs, strict=True)
            if epoch == view.memory_revision
        ]
        parts = [view.core_stance, _STAGE_VOICE[stage]]
        if bounds:
            parts.append("用户边界：" + "；".join(bounds[-5:]))
        return "\n".join(parts)

    async def activity_metrics(self, *, now: datetime | None = None) -> dict[str, Any]:
        """The three countable things the persona ruler names (audit G-03).

        character.md: 「阶段由三个可数指标推进：有效互动轮次 + 相处天数 +
        共同完成事项数」. Two of the three had no implementation at all, and the
        stage only moves on five regex hits -- an ordinary thousand-turn
        conversation leaves trust/familiarity untouched.

        This reads them from rows that ALREADY exist (no new table, nothing to
        backfill, nothing fabricated):

        * 有效互动轮次 -- completed USER messages (a parked/deferred row is not
          counted until it is delivered and marked complete);
        * 相处天数 -- since the first message row in the store, so "day 1" is
          the day she first spoke to you (not an install timestamp that a fresh
          profile would reset);
        * 共同完成事项数 -- shared projects whose status is `done»
          (active / paused / invalidated do not count).

        Read-only: this method never writes, and it never derives permissions
        (product spec §92: stages may shape expression, not unlock behaviour).
        """

        moment = now or datetime.now(UTC)
        async with self._engine.connect() as conn:
            first = (
                await conn.execute(
                    text("SELECT MIN(created_at) FROM messages WHERE turn_origin IS NULL")
                )
            ).scalar()
            turns = (
                await conn.execute(
                    text(
                        "SELECT COUNT(*) FROM messages "
                        "WHERE role = 'user' AND status = 'complete' "
                        "AND turn_origin IS NULL"
                    )
                )
            ).scalar()
            shared = (
                await conn.execute(
                    text("SELECT COUNT(*) FROM shared_projects WHERE status = 'done'")
                )
            ).scalar()
        days = 0
        first_at = str(first) if first else None
        if first_at:
            try:
                started = datetime.fromisoformat(first_at)
            except ValueError:
                # 首条消息的时间戳读不出来，相处天数会算成 0：界面上像「刚认识」。
                # 数字照旧给 0（stage 的读数不因此崩），但这里要留一条警告。
                logger.warning(
                    "relationship: first message timestamp unreadable; days_known reported as 0",
                    exc_info=True,
                )
                started = None
            if started is not None:
                if started.tzinfo is None:
                    started = started.replace(tzinfo=UTC)
                days = max(0, (moment - started).days)
        return {
            "first_met_at": first_at,
            "days_known": days,
            "effective_turns": int(turns or 0),
            "shared_done": int(shared or 0),
        }

    async def grow_familiarity(self, *, now: datetime | None = None) -> dict[str, Any]:
        """One ordinary turn moves familiarity a little, up to the measured ceiling.

        This is the "关系会长" leg of audit G-03. Three things are true at once:

        * **ordinary talk counts** -- one user turn is one small step
          (ORDINARY_TURN_FAMILIARITY), so a long conversation is not stuck at
          0.1 forever;
        * **time is a ceiling, not a gift** -- days/turns/shared raise how far
          familiarity may go (familiarity_ceiling), and the step stops there;
        * **trust is untouched** -- permissions are still earned only by real
          signals, per product spec §92. A thousand ordinary turns cannot make
          her trust you more; they can only make her *used* to you.
        """

        metrics = await self.activity_metrics(now=now)
        ceiling = familiarity_ceiling(
            days_known=int(metrics["days_known"]),
            effective_turns=int(metrics["effective_turns"]),
            shared_done=int(metrics["shared_done"]),
        )
        await self.ensure_row()
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text("SELECT familiarity FROM relationship_state WHERE id = 1")
                )
            ).first()
            current = float(row[0]) if row is not None else 0.0
            raised = min(ceiling, current + ORDINARY_TURN_FAMILIARITY)
            grew = raised > current + 1e-12
            if grew:
                await conn.execute(
                    text(
                        "UPDATE relationship_state SET familiarity = :f, "
                        "updated_at = :ts WHERE id = 1"
                    ),
                    {"f": _clamp(raised), "ts": (now or datetime.now(UTC)).isoformat()},
                )
        return {
            "grew": grew,
            "familiarity": _clamp(raised),
            "ceiling": ceiling,
            "metrics": metrics,
        }

    async def prompt_view(self) -> RelationshipPromptView:
        """Read the prompt-owned relationship state in one consistent query."""

        await self.ensure_row()
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT si.core_stance,
                               rs.trust,
                               rs.familiarity,
                               rs.boundary_json,
                               mcs.revision
                        FROM self_identity AS si
                        CROSS JOIN relationship_state AS rs
                        CROSS JOIN memory_context_state AS mcs
                        WHERE si.id = 1 AND rs.id = 1 AND mcs.id = 1
                        """
                    )
                )
            ).first()
        if row is None:
            raise RuntimeError("relationship prompt view rows are missing")
        return RelationshipPromptView(
            core_stance=str(row[0]),
            trust=float(row[1]),
            familiarity=float(row[2]),
            boundaries=json.loads(row[3] or "{}"),
            memory_revision=int(row[4]),
        )


#: How to ADDRESS the person at each stage (character.md's 称呼 column).
#: The ruler's stage table says 陌生 → 你, 熟悉 → 昵称, 好友 → 昵称/偶尔带尾音,
#: 亲密 → 自定义称呼, and until this slice the engine had exactly one address
#: sentence that ignored the stage -- she called a stranger and a close friend
#: by the same manner. Declared as words, not a score: the contributor ships
#: them verbatim, so a test can compare the table with the ruler.
STAGE_ADDRESS_MANNER: dict[str, str] = {
    STAGE_ACQUAINTANCE: "你们刚认识：称呼保持一点距离，先别用昵称或亲昵的叫法。",
    STAGE_FRIEND: "你们已经熟了：用昵称，可以偶尔开个小玩笑。",
    STAGE_CLOSE: "你们很熟：昵称就好，偶尔带一点尾音也可以，也可以直接吐槽对方。",
    STAGE_RAPPORT: "你们很近：不叫名字直接说话也可以，允许只说半句。",
}


def stage_address_manner(stage: str) -> str | None:
    """The address manner for one engine stage, or None for an unknown stage."""

    return STAGE_ADDRESS_MANNER.get(stage)


#: A silence shorter than this is an ordinary pause, not neglect.
ABSENCE_DECAY_AFTER_DAYS = 3
#: Per-day decay after the grace, and the caps for one absence episode.
#: Bounded on purpose: one long silence may cool the relationship, it must not
#: wipe it out -- and the ruler's reverse mechanism is 「亲密度会掉」, not 「清零」.
ABSENCE_TRUST_PER_DAY = 0.01
ABSENCE_FAMILIARITY_PER_DAY = 0.005
ABSENCE_TRUST_CAP = 0.15
ABSENCE_FAMILIARITY_CAP = 0.10


async def _apply_trust_on(
    conn: Any,
    *,
    kind: str,
    delta: float,
    reason: str,
    repair: bool = False,
    familiarity_delta: float = 0.01,
) -> dict[str, Any]:
    now = _utc_now()
    eid = str(uuid.uuid4())
    row = (
        await conn.execute(text("SELECT trust, familiarity FROM relationship_state WHERE id = 1"))
    ).first()
    if row is None:
        raise RuntimeError("relationship_state row missing; ensure_row before commit")
    trust = _clamp(float(row[0]) + delta)
    fam = _clamp(float(row[1]) + familiarity_delta)
    if repair:
        await conn.execute(
            text(
                """
                UPDATE relationship_state
                SET trust = :t, familiarity = :f, last_repair_at = :ts, updated_at = :ts
                WHERE id = 1
                """
            ),
            {"t": trust, "f": fam, "ts": now},
        )
    else:
        await conn.execute(
            text(
                """
                UPDATE relationship_state
                SET trust = :t, familiarity = :f, updated_at = :ts
                WHERE id = 1
                """
            ),
            {"t": trust, "f": fam, "ts": now},
        )
    await conn.execute(
        text(
            """
            INSERT INTO relationship_events
                (id, kind, trust_delta, reason, created_at)
            VALUES (:id, :kind, :d, :r, :ts)
            """
        ),
        {"id": eid, "kind": kind, "d": delta, "r": reason, "ts": now},
    )
    return {"trust": trust, "familiarity": fam, "kind": kind, "reason": reason}


async def _ensure_rows_on(conn: Any) -> None:
    """Idempotent singleton rows on the caller's transaction (11.2)."""
    await conn.execute(
        text(
            """
            INSERT INTO self_identity (id, core_stance, version, updated_at)
            VALUES (1, :s, 1, :ts)
            ON CONFLICT(id) DO NOTHING
            """
        ),
        {"s": DEFAULT_STANCE, "ts": _utc_now()},
    )
    await conn.execute(
        text(
            """
            INSERT INTO relationship_state
                (id, trust, familiarity, boundary_json, last_repair_at, updated_at)
            VALUES (1, 0.5, 0.1, '{}', NULL, :ts)
            ON CONFLICT(id) DO NOTHING
            """
        ),
        {"ts": _utc_now()},
    )


async def ingest_user_signal_on(
    conn: Any,
    content: str,
    *,
    ensure_rows: bool = True,
) -> dict[str, Any] | None:
    """Explicit social signals only; shares the caller's transaction."""
    t = content.strip()
    if not t:
        return None
    if ensure_rows:
        await _ensure_rows_on(conn)
    if _BOUNDARY.search(t):
        # record boundary key, do not punish trust for setting a boundary
        key = t[:40]
        row = (
            await conn.execute(
                text("SELECT boundary_json FROM relationship_state WHERE id = 1")
            )
        ).first()
        if row is None:
            raise RuntimeError("relationship_state row missing; ensure_row before commit")
        b = json.loads(row[0] or "{}")
        revision = (
            await conn.execute(text("SELECT revision FROM memory_context_state WHERE id=1"))
        ).scalar_one()
        epochs = b.setdefault("item_revisions", [0] * len(b.get("items", [])))
        epochs.append(revision)
        b["item_revisions"] = epochs[-20:]
        b.setdefault("items", []).append(key)
        b["items"] = b["items"][-20:]
        await conn.execute(
            text(
                "UPDATE relationship_state SET boundary_json = :j, updated_at = :ts "
                "WHERE id = 1"
            ),
            {"j": json.dumps(b, ensure_ascii=False), "ts": _utc_now()},
        )
        return await _apply_trust_on(conn, kind="boundary", delta=0.0, reason="user set boundary")
    if _APOLOGY.search(t) or _ACCEPT_REPAIR.search(t):
        return await _apply_trust_on(
            conn, kind="repair", delta=0.04, reason="repair accepted", repair=True
        )
    if _THANKS.search(t):
        return await _apply_trust_on(conn, kind="positive", delta=0.03, reason="user thanks")
    if _COMPLAIN.search(t):
        return await _apply_trust_on(conn, kind="negative", delta=-0.06, reason="user complaint")
    return None
