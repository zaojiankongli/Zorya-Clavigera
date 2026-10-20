from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

_MEME_CUE = re.compile(r"(?:记住这个梗|我们的梗|以后就这么说)\s*[:：]?\s*(.*)", re.DOTALL)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


async def remember_meme_on(
    conn: Any, *, text_content: str, kind: str = "meme"
) -> dict[str, Any]:
    iid = str(uuid.uuid4())
    await conn.execute(
        text(
            """
            INSERT INTO culture_items
                (item_id, kind, text, status, times_used, created_at)
            VALUES (:id, :k, :t, 'active', 0, :ts)
            """
        ),
        {"id": iid, "k": kind, "t": text_content.strip(), "ts": _utc_now()},
    )
    return {"item_id": iid, "kind": kind, "text": text_content.strip(), "status": "active"}


class SharedCultureStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def remember_meme(self, *, text_content: str, kind: str = "meme") -> dict[str, Any]:
        async with self._engine.begin() as conn:
            return await remember_meme_on(conn, text_content=text_content, kind=kind)

    async def list_memes(self, *, include_retired: bool = False) -> list[dict[str, Any]]:
        q = "SELECT item_id, kind, text, status, times_used, created_at FROM culture_items"
        if not include_retired:
            q += " WHERE status = 'active'"
        q += " ORDER BY created_at DESC LIMIT 50"
        async with self._engine.connect() as conn:
            rows = (await conn.execute(text(q))).all()
        return [
            {
                "item_id": r[0],
                "kind": r[1],
                "text": r[2],
                "status": r[3],
                "times_used": int(r[4]),
                "created_at": r[5],
            }
            for r in rows
        ]

    async def retire(self, item_id: str) -> bool:
        async with self._engine.begin() as conn:
            res = await conn.execute(
                text("UPDATE culture_items SET status = 'retired' WHERE item_id = :id"),
                {"id": item_id},
            )
        return int(res.rowcount or 0) > 0

    async def start_play(self, *, game_kind: str = "story_branch") -> dict[str, Any]:
        sid = str(uuid.uuid4())
        now = _utc_now()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO play_sessions
                        (session_id, game_kind, state, note, created_at, updated_at)
                    VALUES (:id, :g, 'open', '', :ts, :ts)
                    """
                ),
                {"id": sid, "g": game_kind, "ts": now},
            )
        return {"session_id": sid, "game_kind": game_kind, "state": "open"}

    async def add_branch(
        self, *, session_id: str, branch_label: str, content: str
    ) -> dict[str, Any]:
        bid = str(uuid.uuid4())
        now = _utc_now()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO play_branches
                        (branch_id, session_id, branch_label, content, created_at)
                    VALUES (:b, :s, :l, :c, :ts)
                    """
                ),
                {"b": bid, "s": session_id, "l": branch_label, "c": content, "ts": now},
            )
            await conn.execute(
                text("UPDATE play_sessions SET updated_at = :ts WHERE session_id = :id"),
                {"ts": now, "id": session_id},
            )
        return {"branch_id": bid, "session_id": session_id, "branch_label": branch_label}

    async def end_play(self, session_id: str, note: str = "") -> dict[str, Any] | None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE play_sessions SET state = 'closed', note = :n, updated_at = :ts "
                    "WHERE session_id = :id"
                ),
                {"n": note, "ts": _utc_now(), "id": session_id},
            )
            row = (
                await conn.execute(
                    text(
                        "SELECT session_id, game_kind, state, note FROM play_sessions "
                        "WHERE session_id = :id"
                    ),
                    {"id": session_id},
                )
            ).first()
        if row is None:
            return None
        return {
            "session_id": row[0],
            "game_kind": row[1],
            "state": row[2],
            "note": row[3],
        }

    async def list_play(self, limit: int = 10) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            sessions = (
                await conn.execute(
                    text(
                        "SELECT session_id, game_kind, state, created_at FROM play_sessions "
                        "ORDER BY updated_at DESC LIMIT :lim"
                    ),
                    {"lim": limit},
                )
            ).all()
            out = []
            for s in sessions:
                branches = (
                    await conn.execute(
                        text(
                            "SELECT branch_label, content FROM play_branches WHERE session_id = :id"
                        ),
                        {"id": s[0]},
                    )
                ).all()
                out.append(
                    {
                        "session_id": s[0],
                        "game_kind": s[1],
                        "state": s[2],
                        "created_at": s[3],
                        "branches": [{"label": b[0], "content": b[1]} for b in branches],
                    }
                )
        return out

    @staticmethod
    def meme_cue(text_in: str) -> str | None:
        """The meme's own words, if the message declares one.

        「记住这个梗：猫猫点头」 -> 「猫猫点头」. What is kept is the PHRASE:
        the cue is a form of words, not the thing itself -- keeping the whole
        line would put the instruction into the drawer with the joke.
        """
        match = _MEME_CUE.search(text_in)
        if match is None:
            return None
        phrase = match.group(1).strip()
        return phrase or text_in.strip()
