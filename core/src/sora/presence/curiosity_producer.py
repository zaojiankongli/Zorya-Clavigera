"""The producer behind 她想知道的事 (P-204).

P-203 built the queue and the surfaces but left the producer empty: nothing ever put a
question in it. This is that producer, and it invents nothing -- every question is a
**template over a row that already exists**:

- `goal_paused`: a goal the person herself put on hold, still paused after a couple of
  days. She is owed an answer to "shall we pick it up".
- `ritual_missed`: an active ritual whose most recent occurrence was missed. §13 is
  explicit that a missed ritual is a fact, not a debt -- so the question is a plain
  offer to move it, never a reproach.

Two rules keep it honest:

1. **No duplicates.** A question whose text is already open is not added again, so a
   sweep that runs every few minutes cannot pile up the same line.
2. **Nothing without a row.** With no paused goal and no missed ritual the sweep adds
   nothing at all; an empty queue means "she has nothing to ask", not "the producer
   has not run".
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

logger = logging.getLogger(__name__)

#: How long a pause has to stand before she asks about it. A pause in the last hour is
#: still "we talked about this"; a pause from three days ago is a loose end.
PAUSE_DAYS = 2

#: How long an ASKED question stays quiet. The person said "ask it" (or she did), so the
#: topic is settled for a while -- but a paused goal that stays paused for a month is a
#: live loose end again, so this is a delay, not a veto.
REASK_DAYS = 7


def _parse(stamp: Any) -> datetime | None:
    if not stamp:
        return None
    try:
        parsed = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


class CuriosityProducer:
    """Derive questions from rows that already exist, and never invent one."""

    def __init__(
        self,
        curiosity: Any,
        *,
        goals: Any | None = None,
        rituals: Any | None = None,
        clock: Any | None = None,
    ) -> None:
        self._curiosity = curiosity
        self._goals = goals
        self._rituals = rituals
        self._clock = clock

    def _now(self) -> datetime:
        if self._clock is not None and hasattr(self._clock, "now"):
            return self._clock.now()
        return datetime.now(UTC)

    async def sweep(self) -> list[dict[str, Any]]:
        """Add the questions this moment justifies. Returns only what was ADDDED."""

        rows = await self._curiosity.list_open(limit=50)
        seen = {str(row.get("text", "")).strip() for row in rows}
        # P-205: a decided question is remembered. "The person said not now" is final;
        # "it was asked" only buys quiet for REASK_DAYS, because a loose end that stays
        # loose for a month deserves to be raised again.
        decided = await self._decided()
        if decided is None:
            return []
        dropped, asked_at = decided
        added: list[dict[str, Any]] = []
        for text, source in [
            *(await self._from_paused_goals()),
            *(await self._from_missed_rituals()),
        ]:
            if text in seen or text in dropped:
                continue
            asked_when = asked_at.get(text)
            if asked_when is not None and self._now() - asked_when < timedelta(days=REASK_DAYS):
                continue
            row = await self._curiosity.add(
            text_=text, source=source, origin_kind="her"
        )
            seen.add(text)
            added.append(row)
        return added

    async def _decided(self) -> tuple[set[str], dict[str, datetime]] | None:
        """The decided texts: dropped ones (final) and asked ones with their time.

        None on a failed read: without the history the producer cannot tell a settled
        question from a new one, and asking twice is worse than staying quiet.
        """

        try:
            rows = await self._curiosity.list_decided(limit=200)
        except Exception:  # noqa: BLE001 - see the docstring: silence beats repetition
            logger.warning("curiosity: decided-history read failed", exc_info=True)
            return None
        dropped: set[str] = set()
        asked: dict[str, datetime] = {}
        for row in rows:
            text = str(row.get("text", "")).strip()
            if not text:
                continue
            if row.get("status") == "dropped":
                dropped.add(text)
                continue
            stamp = _parse(row.get("decided_at"))
            if stamp is not None:
                asked[text] = stamp
        return dropped, asked


    async def _from_paused_goals(self) -> list[tuple[str, str]]:
        if self._goals is None:
            return []
        try:
            rows = await self._goals.list_goals(status="paused")
        except Exception:  # noqa: BLE001 - a read failure means "nothing to ask"
            logger.warning("curiosity: paused goal read failed", exc_info=True)
            return []
        cutoff = self._now() - timedelta(days=PAUSE_DAYS)
        out: list[tuple[str, str]] = []
        for row in rows:
            stamp = _parse(row.get("updated_at"))
            if stamp is None or stamp > cutoff:
                continue
            title = str(row.get("title", "")).strip()
            if not title:
                continue
            out.append((f"「{title}」要不要接着做？", "derived:goal_paused"))
        return out

    async def _from_missed_rituals(self) -> list[tuple[str, str]]:
        if self._rituals is None:
            return []
        try:
            rows = await self._rituals.ritual_overview()
        except Exception:  # noqa: BLE001 - same rule: a failed read asks nothing
            logger.warning("curiosity: ritual overview read failed", exc_info=True)
            return []
        out: list[tuple[str, str]] = []
        for row in rows:
            if not row.get("missed"):
                continue
            title = str(row.get("title", "")).strip()
            if not title:
                continue
            out.append((f"「{title}」上次没做，要不要挪个时间？", "derived:ritual_missed"))
        return out