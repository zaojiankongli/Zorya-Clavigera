"""She opens the conversation on her own (the ruler's 主动消息库).

Design source: docs/persona/initiatives.json ✓ — the persona ruler's corpus of
proactive messages ✓ (24 entries ✓, 15 triggers ✓). It sat in the docs folder
and NOTHING read it ✓, so the companion could never speak first ✓: the user
asked, she answered ✓, and that is an assistant ✓ (character.md: 「无聊 | 会来找你」 ✓ —
「无聊 | 会来找你，但不说「我好无聊」，而是问你在干嘛」 ✓).

What this service does:

* picks a line from the corpus ✓ (the picker lives in sora.persona.initiatives ✓ —
  the trigger ✓, the relationship stage ✓, the hour window ✓, the daily cap ✓ and
  the cooldown ✓ are the ruler's cost policy ✓, not a guess ✓);
* writes it into the conversation ✓ as one assistant message ✓ and broadcasts it ✓
  (the same event every other message arrives with ✓ — the shell needs no new
  path ✓);
* counts the day's lines ✓ so the cap is the ruler's ✓ (5 a day ✓) and keeps
  the cooldown ✓ (45 minutes ✓) so a relaunch does not say two lines at once ✓.

What it does NOT do: it does not use the model ✓ (the corpus lines are drawn
verbatim ✓ — that is the daily budget ✓), and it does not decide WHEN to open a
conversation beyond the two launch triggers ✓ (the other thirteen triggers
belong to the life loop ✓ and are the next slices ✓).
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import text

from sora.cognition.relationship import STAGE_ACQUAINTANCE
from sora.persona.initiatives import pick_initiative
from sora.ports.clock import Clock, SystemClock


class InitiativeSpeaker:
    """The one place where she speaks first."""

    #: app_meta key: the day's count and when she last spoke.
    STATE_KEY = "initiative_state"

    def __init__(
        self,
        conversations: Any,
        relationship: Any,
        engine: Any,
        *,
        clock: Clock | None = None,
    ) -> None:
        self._conversations = conversations
        self._relationship = relationship
        self._engine = engine
        self._clock = clock or SystemClock()

    async def _stage(self) -> str:
        """The relationship stage she is in now (the corpus is gated by it)."""

        try:
            snapshot = await self._relationship.relationship()
        except Exception:  # noqa: BLE001 - no relationship row yet is not a failure
            return ""
        return str((snapshot or {}).get("stage") or "")

    async def _state(self) -> dict[str, Any]:
        """What she has already said today, and when she last spoke."""

        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT value FROM app_meta WHERE key = :k"),
                    {"k": self.STATE_KEY},
                )
            ).first()
        if row is None:
            return {"day": "", "count": 0, "last": None}
        try:
            data = json.loads(str(row[0]))
        except ValueError:
            return {"day": "", "count": 0, "last": None}
        if not isinstance(data, dict):
            return {"day": "", "count": 0, "last": None}
        return data

    async def _save(self, state: dict[str, Any]) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO app_meta (key, value) VALUES (:k, :v) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
                ),
                {"k": self.STATE_KEY, "v": json.dumps(state, ensure_ascii=False, sort_keys=True)},
            )

    async def maybe_speak(self, *, emit: Any = None) -> dict[str, Any] | None:
        """Open with a line if the ruler says one may fire right now.

        None means she stays quiet ✓: the stage does not allow it ✓, the day's
        cap is spent ✓, the cooldown has not passed ✓, or there is no entry
        for this hour ✓.
        """

        now = self._clock.now().astimezone()
        day = now.date().isoformat()
        state = await self._state()
        used_today = int(state.get("count") or 0) if str(state.get("day") or "") == day else 0
        last_raw = state.get("last")
        try:
            last_spoken = datetime.fromisoformat(str(last_raw)) if last_raw else None
        except ValueError:
            last_spoken = None
        stage = await self._stage()
        existing = await self._conversations.list_conversations(limit=1)
        trigger = "app.launch" if existing else "app.first_launch"
        if trigger == "app.first_launch":
            # The first launch IS the first meeting, whatever the relationship
            # row says. A fresh install's row is a DEFAULT (trust 0.5 /
            # familiarity 0.1 -> 朋友), not a history -- so the introduction
            # would never fire if the stage were taken from it, and she would
            # meet you as a friend she has already met.
            stage = STAGE_ACQUAINTANCE
        picked = pick_initiative(
            trigger,
            stage,
            used_today=used_today,
            last_spoken_at=last_spoken,
            now=now,
            current_hour=now.hour,
        )
        if picked is None:
            return None
        item, line = picked
        if existing:
            conversation_id = str(existing[0].get("id") or "")
        else:
            conversation_id = await self._conversations.create_conversation(title="对话")
        if not conversation_id:
            return None
        message_id = await self._conversations.insert_message(
            conversation_id=conversation_id,
            role="assistant",
            content=line,
            status="complete",
            produced_by="initiative",
        )
        await self._save({"day": day, "count": used_today + 1, "last": now.isoformat()})
        if emit is not None:
            await emit(
                "conversation.message",
                {
                    "id": message_id,
                    "conversation_id": conversation_id,
                    "role": "assistant",
                    "content": line,
                    "status": "complete",
                },
            )
        return {
            "initiative_id": item.id,
            "conversation_id": conversation_id,
            "message_id": message_id,
            "content": line,
        }
