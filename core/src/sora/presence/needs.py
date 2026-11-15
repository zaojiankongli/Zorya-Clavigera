"""NeedsStore: her internal regulation signals (goals-life §2).

Design: docs/compose/spec/needs-signal-slice-20261012.md. Eight named
signals held as levels in [0,1] with 0.5 neutral, moved only by REAL
events (contributors keep the ledger) and pulled back toward neutral by
the decay producer. Needs influence goal activation and the shape of
proactivity; they never generate lines or moods directly, and the display
vocabulary is tendency words only -- never biological appetite words.

Same no-body discipline as companion_life: the load signal is COGNITIVE
LOAD, never fatigue; a low connection level is a fact on a dashboard,
never a request for the user to respond.

Signal ids/labels/vocabulary live in needs_vocab.py. Every statement here
is an inline literal with bind parameters; the seeding DDL lives once in
store/db.py (ensure_needs_tables) and is shared with migration 0043.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.presence.needs_vocab import (
    NEED_IDS,
    NEED_LABELS,
    NEED_LINES,
    SIGNIFICANT_HIGH,
    SIGNIFICANT_LOW,
)

logger = logging.getLogger(__name__)


def band_of(level: float) -> str:
    if level >= SIGNIFICANT_HIGH:
        return "high"
    if level <= SIGNIFICANT_LOW:
        return "low"
    return "neutral"


def _clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


class NeedsStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._ensured = False

    async def ensure_schema(self) -> None:
        if self._ensured:
            return
        from sora.store.db import ensure_needs_tables

        async with self._engine.begin() as conn:
            await ensure_needs_tables(conn)
        self._ensured = True

    async def levels(self) -> dict[str, float]:
        await self.ensure_schema()
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text("SELECT need_id, level FROM companion_needs")
                )
            ).all()
        return {r[0]: float(r[1]) for r in rows}

    async def view(self) -> dict[str, Any]:
        """The IPC/prompt view: bands + trend + significant lines."""
        await self.ensure_schema()
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT need_id, level, trend, last_updated "
                        "FROM companion_needs"
                    )
                )
            ).all()
        needs = []
        lines: list[str] = []
        for need_id, level, trend, _ts in rows:
            band = band_of(level)
            needs.append(
                {
                    "need_id": need_id,
                    "label": NEED_LABELS.get(need_id, need_id),
                    "level_band": band,
                    "direction": "up" if trend > 0 else ("down" if trend < 0 else "flat"),
                }
            )
            if band != "neutral":
                line = NEED_LINES.get((need_id, band))
                if line:
                    lines.append(line)
        return {"needs": needs, "significant_lines": lines}

    async def _contributors_of(self, conn: Any, need_id: str) -> list[Any]:
        row = (
            await conn.execute(
                text("SELECT contributors FROM companion_needs WHERE need_id = :need"),
                {"need": need_id},
            )
        ).first()
        raw = row[0] if row is not None else "[]"
        try:
            ledger = json.loads(raw or "[]")
            if isinstance(ledger, list):
                return ledger
        except ValueError:
            # 贡献账本读不出来时，下一次写入会从空账本重新开始：那段贡献史
            # 静默消失，而趋势会凭新旧电平差照常算出来。
            logger.warning(
                "needs: contributor ledger for %r is unreadable; restarting it",
                need_id,
                exc_info=True,
            )
        return []

    async def apply_event(
        self,
        *,
        deltas: dict[str, float],
        source: str,
        now_iso: str,
    ) -> None:
        """Move signals by one real event; contributors keep the ledger.

        A single event moves at most a few signals by at most 0.06 each
        (spec discipline); the ledger entry is bounded to the last 20.
        """
        valid = {
            need_id: delta
            for need_id, delta in deltas.items()
            if need_id in NEED_IDS and delta
        }
        if not valid:
            return
        await self.ensure_schema()
        async with self._engine.begin() as conn:
            rows = (
                await conn.execute(
                    text("SELECT need_id, level FROM companion_needs")
                )
            ).all()
            current = {r[0]: float(r[1]) for r in rows}
            for need_id, delta in valid.items():
                level = current.get(need_id)
                if level is None:  # pragma: no cover - ensure seeds all
                    continue
                ledger = await self._contributors_of(conn, need_id)
                ledger.append({"source": source, "delta": delta, "at": now_iso})
                payload = json.dumps(ledger[-20:], ensure_ascii=False)
                await conn.execute(
                    text(
                        "UPDATE companion_needs SET level = :lvl, trend = :trend, "
                        "contributors = :ledger, last_updated = :ts "
                        "WHERE need_id = :need"
                    ),
                    {
                        "lvl": _clamp(level + delta),
                        "trend": delta,
                        "ledger": payload,
                        "ts": now_iso,
                        "need": need_id,
                    },
                )

    async def decay(self, *, now_iso: str, extra: dict[str, float] | None = None) -> None:
        """Pull every level toward 0.5; optional per-need extra drift.

        Called by the decay producer each tick: signals describe the
        RECENT window, not permanent personality. Extra drift covers
        context terms (e.g. the load signal drifting down while working).
        """
        await self.ensure_schema()
        extras = extra or {}
        async with self._engine.begin() as conn:
            rows = (
                await conn.execute(
                    text("SELECT need_id, level FROM companion_needs")
                )
            ).all()
            for need_id, level in rows:
                gap = float(level) - 0.5
                # Step toward neutral WITHOUT crossing it: landing exactly
                # on 0.5 lets the assert-then-rest semantics stay clean
                # (a 0.51 -> 0.599 overshoot would flip the direction
                # every other tick for no signal).
                step = 0.0
                if gap > 0:
                    step = -min(0.01, gap)
                elif gap < 0:
                    step = min(0.01, -gap)
                drift = extras.get(need_id, 0.0)
                await conn.execute(
                    text(
                        "UPDATE companion_needs SET level = :lvl, trend = :trend, "
                        "last_updated = :ts WHERE need_id = :need"
                    ),
                    {
                        "lvl": _clamp(float(level) + step + drift),
                        "trend": step + drift,
                        "ts": now_iso,
                        "need": need_id,
                    },
                )
