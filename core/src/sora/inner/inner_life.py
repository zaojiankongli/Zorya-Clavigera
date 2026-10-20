from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

#: Cues that SHE is holding something back. They are first-person phrases, so
#: they belong to what SHE said -- never to what the user said (see
#: :meth:`InnerLifeStore.capture_private_thought`).
_PRIVATE_CUE = re.compile(r"(?:我先记一下|默默记下|先不说|心里想)")

#: A private thought is a LINE, not a whole reply: the sentence she said that
#: holds something back.
_SENTENCE_SPLIT = re.compile(r"[。！？!?\n]+")


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


async def add_thought_on(
    conn: Any, *, content: str, kind: str = "note", visibility: str = "private"
) -> dict[str, Any]:
    tid = str(uuid.uuid4())
    await conn.execute(
        text(
            """
            INSERT INTO inner_thoughts
                (thought_id, kind, content, visibility, status, created_at)
            VALUES (:id, :k, :c, :v, 'open', :ts)
            """
        ),
        {"id": tid, "k": kind, "c": content.strip(), "v": visibility, "ts": _utc_now()},
    )
    return {
        "thought_id": tid,
        "kind": kind,
        "content": content.strip(),
        "visibility": visibility,
        "status": "open",
    }


class InnerLifeStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def add_thought(
        self, *, content: str, kind: str = "note", visibility: str = "private"
    ) -> dict[str, Any]:
        async with self._engine.begin() as conn:
            return await add_thought_on(
                conn, content=content, kind=kind, visibility=visibility
            )

    async def list_private(self, limit: int = 20) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT thought_id, kind, content, visibility, status, created_at
                        FROM inner_thoughts
                        WHERE visibility = 'private' AND status = 'open'
                        ORDER BY created_at DESC LIMIT :lim
                        """
                    ),
                    {"lim": limit},
                )
            ).all()
        return [
            {
                "thought_id": r[0],
                "kind": r[1],
                "content": r[2],
                "visibility": r[3],
                "status": r[4],
                "created_at": r[5],
            }
            for r in rows
        ]

    async def decide_share(
        self, thought_id: str, *, share: bool, reason: str = ""
    ) -> dict[str, Any]:
        decided = "share" if share else "hide"
        async with self._engine.begin() as conn:
            await conn.execute(
                text("UPDATE inner_thoughts SET visibility = :v WHERE thought_id = :id"),
                {"v": "shared" if share else "private", "id": thought_id},
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO share_decisions
                        (decision_id, thought_id, decided, reason, created_at)
                    VALUES (:d, :t, :dec, :r, :ts)
                    """
                ),
                {
                    "d": str(uuid.uuid4()),
                    "t": thought_id,
                    "dec": decided,
                    "r": reason,
                    "ts": _utc_now(),
                },
            )
        return {"thought_id": thought_id, "decided": decided}

    async def shared_line(self, thought_id: str) -> str | None:
        """The line she let out, through the gate.

        A thin reader over :meth:`public_export` for the callers OUTSIDE this
        module (the IPC layer), so the two-condition rule stays in ONE place
        and the static allowlist (only inner_life.py may reach the export gate)
        keeps holding.
        """
        return await self.public_export(thought_id)

    async def public_export(self, thought_id: str) -> str | None:
        """The ONLY path for inner content to leave the inner layer (11.9).

        Cross-layer export requires BOTH: the thought's visibility is
        ``shared`` AND the LATEST recorded decision in ``share_decisions``
        is ``share`` — the latest decision is what counts, so a later hide
        re-seals even if an earlier share row exists (share → hide → regret
        must not resurrect old consent). Anything else returns None;
        callers must treat None as "does not leave", never as empty content.
        """
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT content, visibility FROM inner_thoughts "
                        "WHERE thought_id = :id AND status = 'open'"
                    ),
                    {"id": thought_id},
                )
            ).first()
            if row is None or row[1] != "shared":
                return None
            decision = (
                await conn.execute(
                    text(
                        "SELECT decided FROM share_decisions "
                        "WHERE thought_id = :id "
                        # The tiebreaker must be insertion order, not identity. On a
                        # Windows clock two decisions can share a created_at tick, and
                        # ordering a tie by the random decision_id picked which one read
                        # as "latest" by chance -- a hide losing to the earlier share,
                        # which exported private content roughly one run in three.
                        "ORDER BY created_at DESC, rowid DESC LIMIT 1"
                    ),
                    {"id": thought_id},
                )
            ).first()
        if decision is None or decision[0] != "share":
            return None
        return str(row[0])

    def capture_private_thought(self, her_text: str) -> str | None:
        """The line of HER OWN words that holds something back.

        ONLY call this with what she said. The user's words are user facts:
        keeping them in her private space is the "hidden user facts" back door
        the inner-life spec names as a failure mode (§9). This helper used to
        be called with the USER's message, so 「我先记一下」 in a user turn
        became one of HER private thoughts -- the user's business filed in her
        drawer, and she never said it.

        Returns the sentence that holds the cue (a thought is a line, not a
        whole reply), or None when she said nothing of the kind.
        """
        if not her_text:
            return None
        for sentence in _SENTENCE_SPLIT.split(her_text):
            candidate = sentence.strip()
            if candidate and _PRIVATE_CUE.search(candidate):
                return candidate
        return None

    async def list_shared(self, limit: int = 20) -> list[dict[str, Any]]:
        """What she chose to let out.

        This reader goes THROUGH :meth:`public_export` -- the one gate the
        inner-life spec names -- so there is still exactly ONE way out of the
        inner layer. A candidate whose latest decision is not 'share' (or
        whose visibility was flipped by hand) is skipped here exactly as it
        would be there; share -> hide -> regret must not resurrect consent.

        The candidate query does NOT read the content column: the text comes
        from the gate, so "one place reads inner content" stays true.
        """
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT thought_id, kind, visibility, status, created_at
                        FROM inner_thoughts
                        WHERE visibility = 'shared' AND status = 'open'
                        ORDER BY created_at DESC LIMIT :lim
                        """
                    ),
                    {"lim": max(1, min(int(limit), 100))},
                )
            ).all()
        out: list[dict[str, Any]] = []
        for row in rows:
            exported = await self.public_export(str(row[0]))
            if exported is None:
                continue
            out.append(
                {
                    "thought_id": row[0],
                    "kind": row[1],
                    "content": exported,
                    "visibility": row[2],
                    "status": row[3],
                    "created_at": row[4],
                }
            )
        return out
