"""She opens the conversation on her own (the ruler's 主动消息库).

Design source: docs/persona/initiatives.json ✓ — the persona ruler's corpus of
proactive messages ✓ (24 entries ✓, 15 triggers ✓). It sat in the docs folder
and NOTHING read it ✓, so the companion could never speak first ✓: the user
asked, she answered ✓, and that is an assistant ✓ (character.md: 「无聊 | 会来找你」 ✓ —
「无聊 | 会来找你，但不说「我好无聊」，而是问你在干嘛」 ✓).

Two entrances, one speaker:

* **the boot** -- `maybe_speak` fires `app.first_launch` / `app.launch`
  (the first meeting ✓, the daily greeting by hour ✓);
* **the presence pump** -- `maybe_speak_on_tick` fires the time-aware
  triggers the ruler declares and P-93 left to this slice: `clock.late`
  (it is late and the exchange has gone quiet for 20+ minutes ✓), `idle.long`
  (you have been quiet for 20+ minutes ✓), and `relationship.neglect`
  (days of quiet ✓).

The pump is presence, not autonomy (the same rule as the life snapshot ✓):
it already runs with the autonomy switch off ✓, and no Provider is reachable
from either entrance ✓. Every line still answers the ruler's cost policy
(5 a day ✓, 45-minute cooldown ✓) and the same data-backed state ✓, so a
relaunch -- or two pumps -- cannot say two lines at once ✓.

What it does NOT do: it does not use the model ✓ (the corpus lines are drawn
verbatim ✓ — that is the daily budget ✓), it cannot read presence directly
(no focus/idle signal exists in Core ✓, so `presence.return` and
`presence.continuous_work` stay unwired ✓), and it does not invent feelings
(the corpus's emotion labels are not read by this path ✓).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text

from sora.cognition.relationship import STAGE_ACQUAINTANCE
from sora.persona.initiatives import (
    TIME_OF_DAY_HOURS,
    Initiative,
    daily_cap_for_stage,
    pick_initiative,
    reason_for_initiative,
)
from sora.ports.clock import Clock, SystemClock

#: The ruler's windows, as decision thresholds (docs/persona/initiatives.json ✓).
#: They measure SILENCE, never a mood: they say when a trigger may fire.
IDLE_AFTER_MINUTES = 20
#: Past this much silence it is no longer "idle" -- it is an absence, and
#: `relationship.neglect` is the trigger that owns it. Without this ceiling
#: the idle line 「你已经四十分钟没动静了」 would be the answer to a whole day.
IDLE_BEFORE_MINUTES = 12 * 60
#: Two days: the corpus line is 「这几天你都不怎么跟我说话」 ✓, and one silent
#: day is common enough to be normal, not neglect.
NEGLECT_AFTER_MINUTES = 48 * 60
#: The late line only reads right when the user was recently around: 「我不管你，
#: 但是灯太亮了我睡不着」 ✓ is said to somebody who is up, not to an empty room.
LATE_RECENT_MINUTES = 60
#: ...and only once the exchange has gone quiet: she does not interject 「十一点半了」
#: one second after answering you. It is the pause that makes room for it (and it
#: keeps an automated journey's turn from racing a time line, too).
LATE_QUIET_MINUTES = 20
#: The late band comes from the corpus's own time_of_day name (one source ✓).
LATE_HOURS = TIME_OF_DAY_HOURS["late"]


def _parse_instant(value: Any) -> datetime | None:
    """One stored ISO instant, tz-aware, or None.

    The store writes aware ISO strings; a malformed one means "cannot measure
    silence", which is quiet, not an exception (a broken row must never make
    the presence pump fail).
    """

    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


class InitiativeSpeaker:
    """The one place where she speaks first."""

    #: app_meta key: the day's count, when she last spoke, and which episode
    #: each time-aware trigger has already answered.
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
        """What she has already said today, and which episodes are answered."""

        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT value FROM app_meta WHERE key = :k"),
                    {"k": self.STATE_KEY},
                )
            ).first()
        if row is None:
            return {"day": "", "count": 0, "last": None, "episodes": {}}
        try:
            data = json.loads(str(row[0]))
        except ValueError:
            return {"day": "", "count": 0, "last": None, "episodes": {}}
        if not isinstance(data, dict):
            return {"day": "", "count": 0, "last": None, "episodes": {}}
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

    def _time_trigger(
        self, *, now: datetime, silence_minutes: int, last_user_key: str
    ) -> tuple[str, tuple[str, int] | None, str] | None:
        """Which time-aware trigger may fire, in the order a human notices.

        Days of quiet outrank the clock (the bigger thing gets said first ✓),
        and the late line outranks the idle line -- at 23:30 after half an hour
        of quiet, 「十一点半了。」 is the more human sentence than 「你在忙吗」.

        The episode key is what makes each trigger fire ONCE per episode: the
        same silence cannot get a sentence every nineteen minutes just because
        the presence pump ticks that often. Idle is band-scoped on purpose, so
        the corpus's own escalation (bored -> poke ✓) can still happen; the
        45-minute cooldown is what keeps it from becoming a lecture.
        """

        day = now.date().isoformat()
        # "Tonight" crosses midnight: 23:30 and 00:30 are the same night, so the
        # late line keyed by plain date would be sayable twice in one night --
        # the exact nagging the cooldown exists to prevent.
        night_key = (now - timedelta(hours=5)).date().isoformat()
        if silence_minutes >= NEGLECT_AFTER_MINUTES:
            # The episode is the absence itself (your last line): a week of
            # quiet gets one sentence, not one a day.
            return ("relationship.neglect", None, last_user_key)
        if (
            now.hour in LATE_HOURS
            and LATE_QUIET_MINUTES <= silence_minutes <= LATE_RECENT_MINUTES
        ):
            return ("clock.late", None, night_key)
        if IDLE_AFTER_MINUTES <= silence_minutes <= IDLE_BEFORE_MINUTES:
            band = "bored" if silence_minutes <= 45 else "poke"
            return ("idle.long", ("idle_min", silence_minutes), f"{day}:{band}")
        return None

    async def _write(
        self,
        *,
        item: Initiative,
        line: str,
        emit: Any,
        now: datetime,
        day: str,
        used_today: int,
        episodes: dict[str, str],
    ) -> dict[str, Any] | None:
        """Write the line into the conversation and remember that she said it."""

        existing = await self._conversations.list_conversations(limit=1)
        if existing:
            conversation_id = str(existing[0].get("id") or "")
        else:
            conversation_id = await self._conversations.create_conversation(title="对话")
        if not conversation_id:
            return None
        # The reason she opened her mouth rides on the row itself (audit G-11):
        # a reloaded history must still be able to say 「她先开口：你回来了。」
        # instead of showing a sentence that appeared from nowhere.
        reason = reason_for_initiative(item)
        message_id = await self._conversations.insert_message(
            conversation_id=conversation_id,
            role="assistant",
            content=line,
            status="complete",
            produced_by="initiative",
            initiative_reason=reason,
        )
        await self._save(
            {
                "day": day,
                "count": used_today + 1,
                "last": now.isoformat(),
                "episodes": episodes,
            }
        )
        if emit is not None:
            await emit(
                "conversation.message",
                {
                    "id": message_id,
                    "conversation_id": conversation_id,
                    "role": "assistant",
                    "content": line,
                    "status": "complete",
                    "initiative_reason": reason,
                },
            )
        return {
            "initiative_id": item.id,
            "initiative_reason": reason,
            "conversation_id": conversation_id,
            "message_id": message_id,
            "content": line,
        }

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
        last_spoken = _parse_instant(state.get("last"))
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
            # The day's allowance follows the relationship stage (P-107): a
            # stranger gets at most one line, a close friend more -- never more
            # than the ruler's cost ceiling.
            daily_cap=daily_cap_for_stage(stage),
        )
        if picked is None:
            return None
        item, line = picked
        return await self._write(
            item=item,
            line=line,
            emit=emit,
            now=now,
            day=day,
            used_today=used_today,
            episodes=dict(state.get("episodes") or {}),
        )

    async def maybe_speak_on_tick(
        self,
        *,
        last_user_message_at: str | None,
        busy: bool = False,
        emit: Any = None,
    ) -> dict[str, Any] | None:
        """Say a time-aware line if the ruler allows one right now.

        The measured signals are the ones the ruler's `when` windows name:
        minutes since the user's last message (idle / neglect) and the local
        hour (late). `busy` is the same gate the heartbeat uses: she does not
        walk over a turn that is being generated.

        None means she stays quiet: a turn is in flight, there is no user
        message to measure from (a fresh install -- the first meeting is the
        boot's line ✓), the stage does not allow it, the day's cap is spent,
        the cooldown has not passed, or this episode already got its sentence.
        """

        if busy:
            return None
        last_user = _parse_instant(last_user_message_at)
        if last_user is None:
            return None
        now = self._clock.now().astimezone()
        silence_minutes = max(0, int((now - last_user).total_seconds() // 60))
        decision = self._time_trigger(
            now=now,
            silence_minutes=silence_minutes,
            last_user_key=last_user.isoformat(),
        )
        if decision is None:
            return None
        trigger, signal, episode = decision
        stage = await self._stage()
        if not stage:
            return None
        day = now.date().isoformat()
        state = await self._state()
        used_today = int(state.get("count") or 0) if str(state.get("day") or "") == day else 0
        episodes = dict(state.get("episodes") or {})
        if str(episodes.get(trigger) or "") == episode:
            return None
        picked = pick_initiative(
            trigger,
            stage,
            used_today=used_today,
            last_spoken_at=_parse_instant(state.get("last")),
            now=now,
            current_hour=now.hour,
            signal=signal,
            daily_cap=daily_cap_for_stage(stage),
        )
        if picked is None:
            return None
        item, line = picked
        episodes[trigger] = episode
        return await self._write(
            item=item,
            line=line,
            emit=emit,
            now=now,
            day=day,
            used_today=used_today,
            episodes=episodes,
        )
