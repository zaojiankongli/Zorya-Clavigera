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

from datetime import UTC, datetime, timedelta
from typing import Any

#: How long a pause has to stand before she asks about it. A pause in the last hour is
#: still "we talked about this"; a pause from three days ago is a loose end.
PAUSE_DAYS = 2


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

        open_rows = await self._curiosity.list_open(limit=50)
        seen = {str(row.get("text", "")).strip() for row in open_rows}
        added: list[dict[str, Any]] = []
        for text, source in [
            *(await self._from_paused_goals()),
            *(await self._from_missed_rituals()),
        ]:
            if text in seen:
                continue
            row = await self._curiosity.add(text_=text, source=source)
            seen.add(text)
            added.append(row)
        return added

    async def _from_paused_goals(self) -> list[tuple[str, str]]:
        if self._goals is None:
            return []
        try:
            rows = await self._goals.list_goals(status="paused")
        except Exception:  # noqa: BLE001 - a read failure means "nothing to ask"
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