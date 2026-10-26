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

What it does now: the corpus line is the fallback, and an optional model rewrite
(P-117) may re-voice it -- same thought, no new facts, literal line on every
failure. What it still does NOT do: it cannot read focus/idle directly (no such
signal exists in Core, so `presence.continuous_work` stays unwired ✓), it does
not invent feelings (the corpus's emotion labels are not read by this path ✓),
and it does not decide the ruler's four elements (reason is written on the
message, the other three are still open ✓).
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text

from sora.cognition.relationship import STAGE_ACQUAINTANCE
from sora.persona.initiatives import (
    REWRITE_MAX_CHARS,
    REWRITE_MAX_OUTPUT_TOKENS,
    REWRITE_SYSTEM_PROMPT,
    TIME_OF_DAY_HOURS,
    Initiative,
    daily_cap_for_stage,
    pick_initiative,
    reason_for_initiative,
    wanted_outcome_for,
)
from sora.ports.clock import Clock, SystemClock

logger = logging.getLogger(__name__)


#: Every corpus trigger's disposition lives in one place (P-135):
#: `sora.persona.dispositions` -- the speaker must not contain the names of
#: triggers it cannot fire, or the 'stale declaration' test cannot work.

@dataclass(frozen=True, slots=True)
class Candidate:
    """One real-world reason to speak, with the ruler's elements filled in.

    ``relates_to`` is the id stored on the message (P-125);
    ``relates_to_text`` is the same thing said in words (P-127). The text is
    resolved by whichever producer still holds the source row -- afterwards
    the id alone survives, and an id is not a sentence a person can read.
    """

    trigger: str
    signal: tuple[str, int] | None
    episode: str
    relates_to: str | None
    relates_to_text: str | None
    expires_at: str | None


#: What the tooltip says for `life.reflection` (P-127). The reflection's own
#: text is private inner life: it does not leave the server by default, so the
#: readable form names the KIND of thing she was thinking about and never the
#: content. The alternative -- copying her note into a chat tooltip -- would be
#: the private space leaking one row at a time.
REFLECTION_RELATES_TEXT = "她最近在想的一件事"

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

#: Candidate sources (audit G-11 / product spec :128): proactive candidates come
#: from real commitments and real shared history, not only from the clock.
#: A candidate is checked only after this much silence -- raising a due
#: commitment one second after answering you would be a switch, not a person.
CANDIDATE_MIN_SILENCE_MIN = 30
#: The person coming back (P-120). The corpus windows are 15-60 minutes
#: (return.short) and 120+ (return.long); the greeting is said at the moment the
#: person writes again, BEFORE her reply, so it reads as "I noticed you are
#: back" rather than as a remark about the answer. Past a day of silence the
#: greeting would be a lie (「你走了好几个小时」 for a week away), so the
#: absence path / relationship cooling owns that case instead.
RETURN_AFTER_MINUTES = 15
RETURN_BEFORE_MINUTES = 24 * 60

#: An open intention counts as "due" for this long past its date. Beyond the
#: grace window the agenda sweep is what owns it; nagging a week-old, already
#: expired promise would be worse than saying nothing.
COMMITMENT_GRACE_DAYS = 3

#: A negative affect statement has to be at least this old before she may come
#: back to it (P-130). Her reply already answered it; a second comfort line
#: right after her own answer is a notification, not noticing.
MOOD_MIN_AGE_MINUTES = 30
#: How far back a statement may be. Past this it is yesterday's news: bringing
#: it up today would be re-opening something the person has moved past.
MOOD_LOOKBACK_HOURS = 6
#: What counts as a negative statement. The recorder writes -0.7 for explicit
#: negative words and 0.0 when both polarities appear; 0.0 is ambiguous, so it
#: is not a reason to say someone is unhappy.
MOOD_NEGATIVE_MAX = -0.2

#: The ruler's `work.overlong` window: past this much continuous visible time a
#: reminder is humane; under it the line would be noise (P-134).
CONTINUOUS_WORK_MIN_MINUTES = 90
#: The next band starts here and is NOT wired -- see `_continuous_work_candidate`.
CONTINUOUS_WORK_MAX_MINUTES = 180

#: How old an UNDATED intention must be before she may bring it up again
#: (P-128). The ruler's `memory.recall_pending` line is 「你上次说想去那家店，
#: 后来去了吗？」 -- a recollection, not a receipt. Asking an hour after the person
#: mentioned it would be the same sentence with none of the time in it.
RECALL_MIN_AGE_HOURS = 24


def _day_end(moment: datetime) -> str:
    """The end of the local day a line is valid for (a clock line's expiry)."""

    return moment.replace(hour=23, minute=59, second=59, microsecond=0).isoformat()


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
        agenda: Any | None = None,
        temporal: Any | None = None,
        reflection: Any | None = None,
        energy: Any | None = None,
        emotion: Any | None = None,
        presence: Any | None = None,
        model: Any | None = None,
        rewrite_deadline_s: float = 20.0,
    ) -> None:
        self._conversations = conversations
        self._relationship = relationship
        self._engine = engine
        self._clock = clock or SystemClock()
        # Optional candidate sources (P-116). None is a valid wiring (tests, a
        # minimal context): with no source, the tick simply has no candidate and
        # the clock-driven lines behave exactly as before.
        self._agenda = agenda
        self._temporal = temporal
        # Her own recent thoughts (P-118): a reflection she already recorded can
        # be the thing she opens with -- the words are still the corpus's, the
        # fact ("I have been thinking about something") is hers.
        self._reflection = reflection
        # Her current load (P-129): a day that has used her up is a fact about
        # her own state, not a guess about the clock -- the sleepy line may only
        # fire when the load read agrees that there is nothing left today.
        self._energy = energy
        # The person's own affect statements (P-130): she may come back to
        # something they said hours ago, but only the words they actually used.
        self._emotion = emotion
        # Screen presence (P-134): how long a window has been visible. This is
        # the ONLY honest source for "you have been at this screen a while" --
        # the clock does not know whether anybody is there.
        self._presence = presence
        # The rewrite is OPTIONAL and never the authority (audit G-11): with no
        # model, or on the offline profile, the corpus line is what she says.
        self._model = model
        self._rewrite_deadline_s = rewrite_deadline_s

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

    async def _compose(self, item: Initiative, line: str, now: datetime) -> tuple[str, bool]:
        """One line, optionally re-voiced for this moment (audit G-11).

        Contract (product spec :132): the corpus is a tone ruler and a fallback,
        not a verbatim target; and the literal line is what she says whenever
        the rewrite is unavailable, fails, or breaks the output contract. There
        is no silent failure: the caller records the rewritten flag on the
        event and in its return value.
        """

        if not item.llm_rewrite or self._model is None:
            return line, False
        if str(getattr(self._model, "profile_id", "") or "") == "offline-v1":
            return line, False
        from sora.ports.model import ModelRequestLimits

        reason = reason_for_initiative(item) or "（没写理由）"
        material = (
            f"原句：{line}\n"
            f"她为什么现在说这句：{reason}\n"
            f"现在时间：{now.strftime('%H:%M')}\n"
        )
        limits = ModelRequestLimits(
            max_output_tokens=REWRITE_MAX_OUTPUT_TOKENS,
            deadline_s=self._rewrite_deadline_s,
            max_transport_attempts=1,
        )
        parts: list[str] = []
        try:
            async with asyncio.timeout(self._rewrite_deadline_s):
                stream = self._model.stream(
                    system=REWRITE_SYSTEM_PROMPT,
                    history=[],
                    user_text=material,
                    tools=None,
                    limits=limits,
                )
                async for chunk in stream:
                    if getattr(chunk, "text", None):
                        parts.append(str(chunk.text))
        except Exception:  # noqa: BLE001 - a failed rewrite falls back to the line
            logger.warning("initiative rewrite failed; saying the literal line", exc_info=True)
            return line, False
        candidate = "".join(parts).strip().strip("「」\"'“”").strip()
        if not candidate or "\n" in candidate or len(candidate) > REWRITE_MAX_CHARS:
            logger.warning(
                "initiative rewrite broke the output contract (%s chars); literal line kept",
                len(candidate),
            )
            return line, False
        return candidate, True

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
        relates_to: str | None = None,
        relates_to_text: str | None = None,
        expires_at: str | None = None,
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
        outcome = wanted_outcome_for(item)
        spoken_line, rewritten = await self._compose(item, line, now)
        # P-234: the row's own stamp, so the live bubble and the reloaded
        # history cannot disagree about which minute she said it.
        stamp: dict[str, str] = {}
        message_id = await self._conversations.insert_message(
            conversation_id=conversation_id,
            role="assistant",
            content=spoken_line,
            status="complete",
            produced_by="initiative",
            initiative_reason=reason,
            initiative_relates_to=relates_to,
            initiative_relates_to_text=relates_to_text,
            initiative_expires_at=expires_at,
            initiative_wanted_outcome=outcome,
            stamp=stamp,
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
                    "content": spoken_line,
                    "status": "complete",
                    "created_at": stamp.get("created_at"),


                    "initiative_reason": reason,
                    "initiative_relates_to": relates_to,
                    "initiative_relates_to_text": relates_to_text,
                    "initiative_expires_at": expires_at,
                    "initiative_wanted_outcome": outcome,
                    # Visible on every event, so a fallback is never silent.
                    "initiative_rewritten": rewritten,
                },
            )
        return {
            "initiative_id": item.id,
            "initiative_reason": reason,
            "initiative_relates_to": relates_to,
            "initiative_relates_to_text": relates_to_text,
            "initiative_expires_at": expires_at,
            "initiative_wanted_outcome": outcome,
            "initiative_rewritten": rewritten,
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
            # The boot line relates to nothing and is only valid today.
            relates_to=None,
            expires_at=_day_end(now),
        )

    async def maybe_speak_return(
        self,
        *,
        last_user_message_at: str | None,
        now: datetime | None = None,
        emit: Any = None,
    ) -> dict[str, Any] | None:
        """Greet a person who was away and just came back (audit G-11).

        Unlike the tick sources this one is turn-triggered: the only moment a
        return is observable is the first message after the gap. The line is
        written BEFORE her reply, so the order is "user: hi" → "her: 回来了？"
        → "her answer" -- the shape a person's chat actually has.
        """

        previous = _parse_instant(last_user_message_at)
        if previous is None:
            return None
        moment = (now or self._clock.now()).astimezone()
        gap_minutes = max(0, int((moment - previous).total_seconds() // 60))
        if not (RETURN_AFTER_MINUTES <= gap_minutes < RETURN_BEFORE_MINUTES):
            return None
        stage = await self._stage()
        if not stage:
            return None
        day = moment.date().isoformat()
        state = await self._state()
        used_today = int(state.get("count") or 0) if str(state.get("day") or "") == day else 0
        episodes = dict(state.get("episodes") or {})
        # One greeting per day: coming back five times a day is normal, and a
        # person does not announce every return.
        episode = f"return:{day}"
        if str(episodes.get("presence.return") or "") == episode:
            return None
        picked = pick_initiative(
            "presence.return",
            stage,
            used_today=used_today,
            last_spoken_at=_parse_instant(state.get("last")),
            now=moment,
            current_hour=moment.hour,
            signal=("away_min", gap_minutes),
            daily_cap=daily_cap_for_stage(stage),
        )
        if picked is None:
            return None
        item, line = picked
        episodes["presence.return"] = episode
        return await self._write(
            item=item,
            line=line,
            emit=emit,
            now=moment,
            day=day,
            used_today=used_today,
            episodes=episodes,
            relates_to=None,
            expires_at=_day_end(moment),
        )

    async def _anniversary_candidate(self, now: datetime) -> Candidate | None:
        """A shared date that came around again (audit G-11 / product :128).

        Only rows that already exist: a landmark the person recorded whose
        month/day is today, from an earlier year. The episode carries the YEAR,
        so the same date cannot be raised twice in one year -- a companion who
        says 「一年前的今天」 every hour is a notification.
        """

        if self._temporal is None:
            return None
        try:
            landmarks = await self._temporal.list_landmarks(limit=20)
        except Exception:  # noqa: BLE001 - no landmarks is quiet, not a failure
            return None
        for item in landmarks or []:
            when = _parse_instant(item.get("occurred_at"))
            if when is None or when.year >= now.year:
                continue
            if (when.month, when.day) != (now.month, now.day):
                continue
            landmark_id = str(item.get("landmark_id") or "")
            if not landmark_id:
                continue
            return Candidate(
                trigger="agenda.anniversary",
                signal=None,
                episode=f"{landmark_id}:{now.year}",
                relates_to=landmark_id,
                # The label is the WORDS the person used for that day. The id
                # tells nobody anything; this line is what the tooltip shows.
                relates_to_text=str(item.get("label") or "").strip() or None,
                expires_at=_day_end(now),
            )
        return None

    async def _commitment_candidate(self, now: datetime) -> Candidate | None:
        """An open commitment whose date has arrived (product :128 :129).

        The source is the agenda's own projection of prospective_intentions --
        she only ever asks about something the person actually put down, with a
        lineage row behind it. Overdue beyond the grace window is left to the
        sweep: an expired promise is closed, not nagged.
        """

        if self._agenda is None:
            return None
        try:
            view = await self._agenda.view(now=now)
        except Exception:  # noqa: BLE001 - a broken read means no candidate
            return None
        for item in view.get("items") or []:
            if str(item.get("kind") or "") != "intention":
                continue
            due = _parse_instant(item.get("due_at"))
            if due is None or due > now:
                continue
            if now - due > timedelta(days=COMMITMENT_GRACE_DAYS):
                continue
            intention_id = str(item.get("id") or "")
            if not intention_id:
                continue
            return Candidate(
                trigger="memory.pending_commitment",
                signal=None,
                episode=f"nudge:{intention_id}",
                relates_to=intention_id,
                # The person put this promise down in their own words; the
                # tooltip repeats those words, not the row id.
                relates_to_text=(
                    str(item.get("title") or item.get("action") or "").strip() or None
                ),
                expires_at=(due + timedelta(days=COMMITMENT_GRACE_DAYS)).isoformat(),
            )
        return None

    async def _recall_candidate(self, now: datetime) -> Candidate | None:
        """An undated plan the person mentioned, old enough to ask about again.

        The ruler has two different recollections and they must not collapse
        into one: `memory.pending_commitment` is a promise WITH a date (due and
        within its grace window); `memory.recall_pending` is 「你上次说想去那家
        店，后来去了吗？」 -- a thing the person said they wanted, with no date
        attached, which nobody would ever ask about if only dated rows fired.

        The source is the same agenda projection the dated nudge uses: she only
        ever asks about something the person actually put down, with a lineage
        row behind it. An intention younger than RECALL_MIN_AGE_HOURS is left
        alone -- "later" has to have actually passed.
        """

        if self._agenda is None:
            return None
        try:
            view = await self._agenda.view(now=now)
        except Exception:  # noqa: BLE001 - a broken read means no candidate
            return None
        threshold = now - timedelta(hours=RECALL_MIN_AGE_HOURS)
        for item in view.get("items") or []:
            if str(item.get("kind") or "") != "intention":
                continue
            if item.get("due_at"):
                # Dated rows belong to the commitment nudge, including their
                # grace window and their "overdue is the sweep's job" rule.
                continue
            created = _parse_instant(item.get("created_at"))
            if created is None or created > threshold:
                continue
            intention_id = str(item.get("id") or "")
            if not intention_id:
                continue
            text = str(item.get("title") or item.get("action") or "").strip()
            return Candidate(
                trigger="memory.recall_pending",
                signal=None,
                episode=f"recall:{intention_id}",
                relates_to=intention_id,
                relates_to_text=text or None,
                expires_at=_day_end(now),
            )
        return None

    async def _reflection_candidate(self, now: datetime) -> Candidate | None:
        """A thought she recorded recently and has not said out loud.

        The source is her OWN reflection row (evidence-backed, active, not a
        candidate awaiting review). The corpus line only says she has been
        thinking about something -- it does not read the reflection back, so a
        private note is never dumped into the chat by surprise; if the person
        asks what it is, the next turn has the reflection in the prompt.
        """

        if self._reflection is None:
            return None
        try:
            rows = await self._reflection.list_active(limit=5)
        except Exception:  # noqa: BLE001 - no reflections is quiet, not a failure
            return None
        for row in rows or []:
            recorded = _parse_instant(row.get("created_at"))
            if recorded is None or now - recorded > timedelta(days=3):
                continue
            reflection_id = str(row.get("reflection_id") or "")
            if not reflection_id:
                continue
            return Candidate(
                trigger="life.reflection",
                signal=None,
                episode=f"reflection:{reflection_id}",
                relates_to=reflection_id,
                # Deliberately NOT row["text"]: see REFLECTION_RELATES_TEXT.
                relates_to_text=REFLECTION_RELATES_TEXT,
                expires_at=(recorded + timedelta(days=3)).isoformat(),
            )
        return None

    async def _energy_candidate(self, now: datetime) -> Candidate | None:
        """The end of a day that used her up (P-129 / life.energy_low).

        The ruler declares `self.sleepy` for `life.energy_low` at night/late --
        but "I am tired" is a claim about HER state, and a clock alone cannot
        make it true. The energy read is the one signal that can: `social_energy`
        is the reciprocal of how much she has talked today (the corpus line is
        "I have nothing left for today"), and `cognitive_load` is the `rest`
        need's own band, so a loaded workday says the same thing from the other
        side. Either band being `low` is the honest trigger; a quiet day is not
        "spent", it is quiet, and she says nothing.

        The hour is NOT checked here: the corpus entry's `time_of_day` window
        owns that, and a rejected pick falls through to the clock lines.
        """

        if self._energy is None:
            return None
        try:
            view = await self._energy.load_view(now=now)
        except Exception:  # noqa: BLE001 - an unreadable load means no candidate
            return None
        spent = str(view.get("social_energy") or "") == "low" or (
            str(view.get("cognitive_load") or "") == "low"
        )
        if not spent:
            return None
        return Candidate(
            trigger="life.energy_low",
            signal=None,
            episode=f"spent:{now.date().isoformat()}",
            relates_to=None,
            relates_to_text=None,
            expires_at=_day_end(now),
        )

    async def _mood_candidate(self, now: datetime) -> Candidate | None:
        """The person said they were unhappy, and the day has stayed quiet.

        The ruler declares ``mood.low`` for ``emotion.user_low`` with lines like
        「你今天话很少。不想说就算了，我在这儿。」 -- an observation, not a
        diagnosis. Two facts have to be true for it to be honest (P-130):

        * the person SAID so -- an ``explicit_user`` appraisal with a negative
          pleasantness, recorded from their own words; and
        * the day has actually been quiet -- ``interaction_load`` is the low band.
          Without this half the literal line would claim "you have said very
          little" to someone who has been talking all day, which is the
          mind-reading the ruler forbids.

        The statement also has to be at least MOOD_MIN_AGE_MINUTES old: her reply
        already answered it, and a companion who immediately follows her own
        answer with a second comfort line is a notification. The lookback keeps
        yesterday's bad evening from being raised today as if it were new.
        """

        if self._emotion is None or self._energy is None:
            return None
        now_local = now.astimezone()
        try:
            rows = await self._emotion.recent_user_affect(
                since=now - timedelta(hours=MOOD_LOOKBACK_HOURS)
            )
        except Exception:  # noqa: BLE001 - an unreadable affect log is quiet
            return None
        if not rows:
            return None
        try:
            view = await self._energy.load_view(now=now)
        except Exception:  # noqa: BLE001 - no load read means no honesty check
            return None
        quiet_day = str(view.get("interaction_load") or "") == "low"
        if not quiet_day:
            return None
        youngest = now - timedelta(minutes=MOOD_MIN_AGE_MINUTES)
        for row in rows:
            if float(row.get("pleasantness") or 0.0) > MOOD_NEGATIVE_MAX:
                continue
            recorded = _parse_instant(row.get("created_at"))
            if recorded is None or recorded > youngest:
                continue
            appraisal_id = str(row.get("appraisal_id") or "")
            if not appraisal_id:
                continue
            return Candidate(
                trigger="emotion.user_low",
                signal=None,
                # One line per statement: the same unhappy sentence must not be
                # comforted twice, and a second statement is a new episode.
                episode=f"mood:{appraisal_id}",
                relates_to=None,
                relates_to_text=None,
                expires_at=_day_end(now_local),
            )
        return None

    async def _continuous_work_candidate(self, now: datetime) -> Candidate | None:
        """A window that has been visible for a long stretch (P-134).

        The ruler declares `work.overlong` for `presence.continuous_work` with
        the window 90-180 minutes: 「你盯这个屏幕很久了。」 The signal is the
        screen-presence heartbeat, which observes the WINDOW, not the person --
        so the line is true in the only sense this app can prove: this screen
        has been on and visible for that long.

        The 180+ band (`work.no_break`) is deliberately NOT wired: its corpus
        line promises 「每十分钟一次，直到你站起来」, while the ruler's own cost
        policy (one line per 45 minutes) plus the daily cap cannot deliver that
        cadence, and the second variant (chosen once the day already has lines)
        says it out loud. Recording the contradiction beats shipping a promise
        the engine will break.
        """

        if self._presence is None:
            return None
        minutes = int(self._presence.continuous_minutes(now))
        if not (CONTINUOUS_WORK_MIN_MINUTES <= minutes < CONTINUOUS_WORK_MAX_MINUTES):
            return None
        return Candidate(
            trigger="presence.continuous_work",
            signal=("minutes", minutes),
            # One line per day: the reminder is worth making once; the ruler's
            # corpus line is not a repeating alarm here (see the note above).
            episode=f"work:{now.date().isoformat()}",
            relates_to=None,
            relates_to_text=None,
            expires_at=_day_end(now),
        )

    async def _candidate_trigger(self, *, now: datetime) -> Candidate | None:
        """The first real-world candidate, most meaningful first.

        A shared date outranks a due commitment: both are rarer and more
        specific than "it is late", and a person leads with the meaningful one.
        """

        for candidate in (
            # A person who just said they are unhappy outranks a shared date, a
            # promise, a recollection or her own tiredness (P-130).
            await self._mood_candidate(now),
            await self._anniversary_candidate(now),
            await self._commitment_candidate(now),
            await self._recall_candidate(now),
            await self._reflection_candidate(now),
            await self._energy_candidate(now),
            await self._continuous_work_candidate(now),
        ):
            if candidate is not None:
                return candidate
        return None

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
        stage = await self._stage()
        if not stage:
            return None
        day = now.date().isoformat()
        state = await self._state()
        used_today = int(state.get("count") or 0) if str(state.get("day") or "") == day else 0
        episodes = dict(state.get("episodes") or {})
        last_spoken = _parse_instant(state.get("last"))

        def _pick(trigger: str, signal: tuple[str, int] | None, episode: str):
            if str(episodes.get(trigger) or "") == episode:
                return None
            return pick_initiative(
                trigger,
                stage,
                used_today=used_today,
                last_spoken_at=last_spoken,
                now=now,
                current_hour=now.hour,
                signal=signal,
                daily_cap=daily_cap_for_stage(stage),
            )

        # Real candidates first (P-116): a shared date or a due commitment is
        # more meaningful than "it is late". They also obey the same stage gate,
        # the same daily cap and the same cooldown through _pick -- no second
        # budget and no second rule book.
        if silence_minutes >= CANDIDATE_MIN_SILENCE_MIN:
            candidate = await self._candidate_trigger(now=now)
            if candidate is not None:
                picked = _pick(
                    candidate.trigger, candidate.signal, candidate.episode
                )
                if picked is not None:
                    item, line = picked
                    episodes[candidate.trigger] = candidate.episode
                    return await self._write(
                        item=item,
                        line=line,
                        emit=emit,
                        now=now,
                        day=day,
                        used_today=used_today,
                        episodes=episodes,
                        relates_to=candidate.relates_to,
                        relates_to_text=candidate.relates_to_text,
                        expires_at=candidate.expires_at,
                    )

        decision = self._time_trigger(
            now=now,
            silence_minutes=silence_minutes,
            last_user_key=last_user.isoformat(),
        )
        if decision is None:
            return None
        trigger, signal, episode = decision
        picked = _pick(trigger, signal, episode)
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
            # A clock line relates to nothing; it is only valid today.
            relates_to=None,
            expires_at=_day_end(now),
        )