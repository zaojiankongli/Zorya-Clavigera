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
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text

from sora.application.cadence import COMPANION, CadencePolicy
from sora.capability.output_filter import blocked_reason
from sora.cognition.relationship import STAGE_ACQUAINTANCE
from sora.persona.initiatives import (
    REWRITE_MAX_CHARS,
    REWRITE_MAX_OUTPUT_TOKENS,
    REWRITE_SYSTEM_PROMPT,
    SUPPRESSION_REASONS,
    TIME_OF_DAY_HOURS,
    Initiative,
    explain_pick,
    jittered_cooldown,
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


#: 送出前复核的窗口与阈值。阈值用真实语料量过：24 条语料的全部不同变体
#: 两两 containment 最大 0.60（「回来了？我还以为你去吃饭了。」vs「我还以为
#: 你今天不回来了。」），标点变体为 1.00；0.75 把两者分开。
_REPEAT_WINDOW_HOURS = 72
_REPEAT_CONTAINMENT = 0.75

#: 较长一方达到较短一方的这个倍数时不算复读（扩展句带了新内容）。
_REPEAT_EXPANSION_RATIO = 1.5

#: 送出前模型复核（Starlit 的「到期不等于授权发送」）。离线、无模型、
#: 超时或调用失败一律放行：确定性的门已经过了，一个坏掉的复核不该把她
#: 变哑。复核只做否决，不改写。
REJUDGE_MAX_OUTPUT_TOKENS = 16
REJUDGE_DEADLINE_S = 4.0
REJUDGE_SYSTEM_PROMPT = (
    "你是早空的口吻复核。判断给出的这句话此刻说是否合适。"
    "只回答两个字：合适 或 不合适。不要解释。"
)


def _normalized_line(text: str) -> str:
    return re.sub(r"[^一-鿿A-Za-z0-9]", "", text).lower()


def _is_repeat(line: str, previous: str) -> bool:
    """确定性重复判定：字符 bigram 的 containment（交集 / 较短一方）。

    规范化去掉标点与空白，改写只动标点不算新句子。短句（规范化后不足
    4 字）bigram 太少没有区分度，退化为精确相等。
    """

    a, b = _normalized_line(line), _normalized_line(previous)
    if not a or not b:
        return False
    if len(a) < 4 or len(b) < 4:
        return a == b
    # containment 以较短一方为分母：短句几乎被长句完全包含时命中 1.0。
    # 一句很短的话被显著加长（带了新内容）是扩展句，按复读拦下会把
    # 「今天有点累」到「今天有点累，我先睡了」的新信息一起吞掉；长度比
    # 超过扩展阈值时不判重复，交回模型复核那一层。
    if max(len(a), len(b)) >= min(len(a), len(b)) * _REPEAT_EXPANSION_RATIO:
        return False
    grams_a = {a[i : i + 2] for i in range(len(a) - 1)}
    grams_b = {b[i : i + 2] for i in range(len(b) - 1)}
    return len(grams_a & grams_b) / min(len(grams_a), len(grams_b)) >= _REPEAT_CONTAINMENT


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


def _hour_key(moment: datetime) -> str:
    """本地时钟的「年月日时」。小时窗按人看到的时间分，不按 UTC。"""

    return moment.astimezone().strftime("%Y-%m-%dT%H")


class InitiativeSpeaker:
    """The one place where she speaks first."""

    #: app_meta key: the day's count, when she last spoke, which episode each
    #: time-aware trigger has already answered, and (P-244) why she stayed
    #: quiet. The suppression tally rides the SAME row on purpose: it is one
    #: day's record of one decision, and a second table would be the parallel
    #: mechanism architecture-evolution §0 warns against -- worse here, because
    #: two rows writing the same day independently can disagree.
    STATE_KEY = "initiative_state"

    #: Why she did not speak, in a closed vocabulary. The picker's own reasons
    #: (``SUPPRESSION_REASONS`` in persona/initiatives) are a subset; the rest are
    #: the speaker-level gates that decline before the picker is ever asked.
    #: Closed on purpose: this is written to a row that outlives the turn, and a
    #: free-text reason is a thing a reader will group by.
    SILENCE_REASONS: tuple[str, ...] = (
        *SUPPRESSION_REASONS,
        "episode_spoken",  # this trigger already got its sentence in this episode
        "no_user_message",  # nothing to measure silence from (fresh install)
        "busy",  # a turn is in flight; she does not talk over it
        "no_stage",  # the relationship row has no stage to gate the corpus
        "no_trigger",  # the clock names no trigger for this moment
        "repeat",  # 送出前复核：这句话与近期说过的几乎相同
        "user_valley",  # 学习式作息：这个点是用户自己的休息谷
        "user_busy",  # 手动在场：用户声明在忙
        "user_away",  # 手动在场：用户声明离开
        "record_only",  # 只记录模式：本会说什么，不发送
        "off",  # 开口模式关闭：不评估不开口
        "rejudged_out",  # 送出前模型复核判为此刻不合适
        "cap_recheck",  # 锁内复核：另一入口在这句 compose 期间把当日额度用满
        "programme_break",  # 节目单的休息段：规则说这一段不说话
        "filtered",  # 播出前过滤拦下了这句话：它不该被听见
        "hour_cap",  # 这一小时的额度已经用完：开口摊到整场直播，不挤在前两小时
    )

    #: 开口模式（DeepSeek Harness Super-agent 的 record-only 借题）。
    #: speak 正常开口；record_only 评估并记录「本会说什么」但不发送；
    #: off 不评估、不开口。持久化在 app_meta，重启后仍生效。
    INITIATIVE_MODES: tuple[str, ...] = ("speak", "record_only", "off")
    MODE_KEY = "initiative_mode"
    MODE_DEFAULT = "speak"
    #: 只记录模式保留的最近条目数。
    WOULD_KEEP = 5

    #: 同一原因持续期间，``silence_last.at`` 最多每 5 分钟刷新一次。
    #: presence pump 每 60 秒一次，逐次写库会让一个 standing condition 变成
    #: 每分钟一次的持久写入；5 分钟粒度对「最近一次没开口」的报告足够新鲜。
    SILENCE_REFRESH_SECONDS = 300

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
        rhythm: Any | None = None,
        intentions: Any | None = None,
        user_presence: Any | None = None,
        model: Any | None = None,
        rewrite_deadline_s: float = 20.0,
        # 节奏档（R3）：companion 是产品默认，stage 是直播与长时间在场。
        # 两档共用同一份人格、记忆与抑制链，只换「多久能开一次口」。
        cadence: CadencePolicy | None = None,
        # 节目单（R7）：只用来读「这一段允不允许出声」。休息段里她不开口。
        programme: Any | None = None,
    ) -> None:
        self._conversations = conversations
        self._relationship = relationship
        self._engine = engine
        self._clock = clock or SystemClock()
        # 状态行的读-改-写串行门：pump、boot、return greeting 三个入口都会
        # 对同一行 app_meta 做读改写，读与写之间没有 await 的口子只能挡住
        # 大部分交错——锁把「读到的快照」到「写回」整段占住，丢失更新
        # （一句话发出但额度/episode 丢失）从结构上不可能。
        self._state_lock = asyncio.Lock()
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
        # 学习式作息：用户自己的时间戳教她的休息谷，自主 tick 不在谷里开口。
        self._rhythm = rhythm
        # 约定跟进：承诺或回忆候选真的说出口后，在意图行上留下跟进标记。
        self._intentions = intentions
        # 手动在场：用户显式声明在忙/离开时，自主 tick 退让。
        self._user_presence = user_presence
        # The rewrite is OPTIONAL and never the authority (audit G-11): with no
        # model, or on the offline profile, the corpus line is what she says.
        self._model = model
        self._rewrite_deadline_s = rewrite_deadline_s
        self._cadence = cadence or COMPANION
        self._programme = programme

    async def _stage(self) -> str:
        """The relationship stage she is in now (the corpus is gated by it)."""

        try:
            snapshot = await self._relationship.relationship()
        except Exception:  # noqa: BLE001 - no relationship row yet is not a failure
            logger.warning("speaker: relationship stage read failed", exc_info=True)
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

    async def get_mode(self) -> str:
        """当前开口模式；未知或缺失一律按 speak（默认行为）。"""
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT value FROM app_meta WHERE key = :k"),
                    {"k": self.MODE_KEY},
                )
            ).first()
        if row is None:
            return self.MODE_DEFAULT
        try:
            data = json.loads(str(row[0]))
        except ValueError:
            return self.MODE_DEFAULT
        mode = data.get("mode") if isinstance(data, dict) else None
        return mode if mode in self.INITIATIVE_MODES else self.MODE_DEFAULT

    async def set_mode(self, mode: str) -> str:
        if mode not in self.INITIATIVE_MODES:
            raise ValueError(f"unknown initiative mode: {mode}")
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO app_meta (key, value) VALUES (:k, :v) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
                ),
                {"k": self.MODE_KEY, "v": json.dumps({"mode": mode}, ensure_ascii=False)},
            )
        return mode

    async def would_report(self) -> dict[str, Any]:
        """开口模式与最近的「本会说什么」（只记录模式的可见面）。"""
        state = await self._state()
        return {
            "mode": await self.get_mode(),
            "would": list(state.get("would") or []),
        }

    async def _record_would(self, *, item: Any, line: str, now: datetime) -> None:
        """只记录模式：把「本会说什么」写入有界清单，不发送、不计额度。

        同一候选（initiative_id + 句子）已记录过就不再追加：record_only
        不消耗 episode（切片文档与测试的承诺），每个 tick 会重新评估同一
        候选——去重让清单不被同一句填满。
        """
        item_id = str(getattr(item, "id", ""))
        async with self._state_lock:
            state = await self._state()
            would = list(state.get("would") or [])
            if any(
                row.get("initiative_id") == item_id and row.get("line") == str(line)[:120]
                for row in would
            ):
                return
            would.append(
                {
                    "at": now.isoformat(),
                    "initiative_id": item_id,
                    "line": str(line)[:120],
                }
            )
            state["would"] = would[-self.WOULD_KEEP :]
            await self._save(state)

    async def _save_episode_marker(self, episodes: dict[str, str]) -> None:
        """把被**拦截**候选的 episode 标记持久化。

        repeat / rejudged_out 拦下一条线后，这段沉默里不再重新 compose、
        复核同一候选（每一次都是真实的模型开销）。record_only 不走这里：
        切片文档与测试承诺「只记录不消耗 episode」，切回 speak 后这条线
        在这段沉默里仍可以说出口。
        """
        if not episodes:
            return
        async with self._state_lock:
            state = await self._state()
            state["episodes"] = {
                **dict(state.get("episodes") or {}),
                **episodes,
            }
            await self._save(state)

    def _hour_used(self, state: dict[str, Any], now: datetime) -> int:
        """这一小时已经开口几次。换小时就归零，不累加昨天的。"""

        if str(state.get("hour_key") or "") != _hour_key(now):
            return 0
        return int(state.get("hour_count") or 0)

    def _hour_full(self, state: dict[str, Any], now: datetime) -> bool:
        """这一小时是否已经用完。没声明小时窗的节奏档永远返回 False。"""

        cap = self._cadence.per_hour_cap
        if cap is None:
            return False
        return self._hour_used(state, now) >= cap

    async def _send_or_record(
        self,
        *,
        item: Any,
        line: str,
        record_only: bool,
        now: datetime,
        day: str,
        **write_kwargs: Any,
    ) -> dict[str, Any] | None:
        """只记录模式在发送前分叉；正常模式先过播出过滤，再走 _write。"""
        if record_only:
            # 只记录模式没有观众：它记的是「本会说什么」，原样留下才有意义。
            await self._record_would(item=item, line=line, now=now)
            await self._note_silence(reason="record_only", day=day, now=now)
            return None
        # 播出前过滤（G6）：主动开口的每一句在送出之前过一次确定性判定。
        # 被拦下的句子不进会话、不进记忆，只在沉默记录里留一条 filtered。
        blocked = blocked_reason(line)
        if blocked is not None:
            logger.warning("initiative line blocked: %s", blocked)
            await self._note_silence(reason="filtered", day=day, now=now)
            return None
        return await self._write(item=item, line=line, now=now, day=day, **write_kwargs)

    async def silence_report(self, now: datetime | None = None) -> dict[str, Any]:
        """Why she has not spoken today, as data the panel can render.

        Returned shape (all fields optional in practice, none invented):

        * ``day`` -- the local date the tally belongs to. A report from a
          previous day is NOT silently dropped: the panel needs to be able to
          say 「今天的记录还没开始」 instead of showing yesterday's reasons as
          today's.
        * ``reasons`` -- ``[{reason, count}]`, sorted by count then name, so
          the most common cause reads first and a tie does not reorder between
          two identical requests.
        * ``last`` -- the most recent decline (``reason``, ``at``, ``since``,
          ``trigger``), or None when she has not declined yet.

        Reading is a pure projection of the row: it never writes, so asking
        twice cannot change what she says.
        """

        moment = (now or self._clock.now()).astimezone()
        today = moment.date().isoformat()
        state = await self._state()
        same_day = str(state.get("silence_day") or "") == today
        tally = dict(state.get("silence") or {}) if same_day else {}
        last = state.get("silence_last") if same_day else None
        reasons = [
            {"reason": reason, "count": int(count)}
            for reason, count in tally.items()
            if reason in self.SILENCE_REASONS
        ]
        reasons.sort(key=lambda item: (-item["count"], item["reason"]))
        return {
            "day": today,
            "recorded_day": state.get("silence_day") or None,
            "reasons": reasons,
            "last": last if isinstance(last, dict) else None,
            # The day's spoken count travels too: "why quiet" and "how much did
            # she say" are the same question asked from two sides.
            "spoken_today": (
                int(state.get("count") or 0)
                if str(state.get("day") or "") == today
                else 0
            ),
        }

    async def _note_silence(
        self,
        *,
        reason: str,
        day: str,
        now: datetime,
        trigger: str | None = None,
    ) -> None:
        """Record WHY she stayed quiet, on the same row as what she said.

        「她今天一句话都没说」 used to be unanswerable: every declining path returned
        ``None`` and nothing was written, so the only surviving evidence was the
        ABSENCE of a message -- which looks identical to "she had nothing to
        say", "the app was closed", and "the corpus had no entry for this
        hour". Those need different repairs, and telling them apart by rerunning
        the same decision from the same inputs is exactly the second copy that
        drifts.

        Shape, kept deliberately small and bounded:

        * ``silence_day`` / ``silence`` -- a per-day tally ``{reason: count}`,
          reset when the day rolls over. Counts, not a log: this row is read on
          the settings surface and must not grow without bound.
        * ``silence_last`` -- ``{reason, at, trigger}``, the most recent
          decline, so "why not just now" is answerable without a log either.

        A reason outside :data:`SILENCE_REASONS` is a programming error, not data:
        it raises rather than being written, because a vocabulary that silently
        accepts anything cannot be counted, and this field exists to be counted.

        The row is re-read HERE, at the moment of writing: a tick reads it once
        at the top and then awaits the stage and the candidate sources, and a
        return greeting can commit ``count`` / ``last`` / ``episodes`` during
        those awaits. Only the silence fields are merged into the fresh row --
        saving the tick's opening snapshot would reset the spoken count and
        drop the episode markers (one row, one writer at a time, merge not
        replace, the same rule ``_write`` follows).
        """

        if reason not in self.SILENCE_REASONS:
            raise ValueError(f"unknown silence reason: {reason}")
        # 锁占住读→写整段：与 _write 的成功路径同门。上一版本的
        # silence_last 时间戳在这里直接 fromisoformat——旧版本行缺 at 键、
        # 坏 ISO 串、naive 时间都会让每 60 秒一次的 tick 持续异常。
        async with self._state_lock:
            state = await self._state()
            tally = (
                dict(state.get("silence") or {})
                if str(state.get("silence_day") or "") == day
                else {}
            )
            previous = state.get("silence_last")
            previous = previous if isinstance(previous, dict) else {}
            same_day = str(state.get("silence_day") or "") == day
            # Transition-only counting. The presence pump ticks every 60 s and a
            # decline is a standing condition, not an event: at 09:00 "no trigger"
            # is true 480 times in a row, and a tally of 480 would bury the two
            # real decisions of that morning. A reason that CHANGED is a decision
            # boundary; the same reason again is the same state, so the count
            # stays at one and only the timestamp moves.
            if (
                same_day
                and previous.get("reason") == reason
                and previous.get("trigger") == trigger
            ):
                previous_at = _parse_instant(previous.get("at"))
                elapsed = (
                    (now - previous_at).total_seconds()
                    if previous_at is not None
                    else self.SILENCE_REFRESH_SECONDS
                )
                if elapsed < self.SILENCE_REFRESH_SECONDS:
                    return
                state["silence_last"] = {
                    "reason": reason,
                    "at": now.isoformat(),
                    "trigger": trigger,
                    "since": previous.get("since") or previous.get("at"),
                }
            else:
                tally[reason] = int(tally.get(reason) or 0) + 1
                state["silence"] = tally
                state["silence_last"] = {
                    "reason": reason,
                    "at": now.isoformat(),
                    "trigger": trigger,
                    "since": now.isoformat(),
                }
            state["silence_day"] = day
            await self._save(state)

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

    async def _compose(
        self, item: Initiative, line: str, now: datetime, *, relates_to_text: str | None = None
    ) -> tuple[str, bool]:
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
        # 真实内容进改写材料（P0-1）：回忆/约定/纪念日说的是用户真正提过的那件事，
        # 改写模型拿得到原文，才谈得上把占位举例换成它。
        if relates_to_text and relates_to_text.strip():
            material += f"这件事的真实内容：{relates_to_text.strip()}\n"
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

    async def _rejudge(self, *, line: str, reason: str, now: datetime) -> bool:
        """送出前模型复核：这句话此刻合适吗？

        返回 False 表示复核否决。离线、无模型、超时、调用失败、或回答
        不是明确的「不合适」一律返回 True（放行）——确定性的门已经过了，
        复核只做否决，绝不因为自己坏掉而让她变哑。
        """

        if self._model is None:
            return True
        if str(getattr(self._model, "profile_id", "") or "") == "offline-v1":
            return True
        from sora.ports.model import ModelRequestLimits

        material = (
            f"这句话：{line}\n"
            f"她为什么现在说这句：{reason or '（没写理由）'}\n"
            f"现在时间：{now.strftime('%H:%M')}\n"
        )
        limits = ModelRequestLimits(
            max_output_tokens=REJUDGE_MAX_OUTPUT_TOKENS,
            deadline_s=REJUDGE_DEADLINE_S,
            max_transport_attempts=1,
        )
        parts: list[str] = []
        try:
            async with asyncio.timeout(REJUDGE_DEADLINE_S):
                stream = self._model.stream(
                    system=REJUDGE_SYSTEM_PROMPT,
                    history=[],
                    user_text=material,
                    tools=None,
                    limits=limits,
                )
                async for chunk in stream:
                    if getattr(chunk, "text", None):
                        parts.append(str(chunk.text))
        except Exception:  # noqa: BLE001 - a failed judge must not silence her
            logger.warning("initiative rejudge failed; sending the line", exc_info=True)
            return True
        verdict = "".join(parts).strip()
        return "不合适" not in verdict

    async def _write(
        self,
        *,
        item: Initiative,
        line: str,
        emit: Any,
        now: datetime,
        day: str,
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
        spoken_line, rewritten = await self._compose(
            item, line, now, relates_to_text=relates_to_text
        )
        # 送出前复核（Starlit 借题）：改写之后、写入之前，与近期真正说出口的
        # initiative 消息硬比对。比对范围止于最近一条用户消息：用户开口之后
        # 对话已经向前走，新一晚/新一次缺席的同一句话是合法的新 episode；
        # 有害的复读是朝着沉默重复（一晚复读六次）。拦截在 compose 之后，
        # 因为改写本身可能产出重复；拒绝不计入当日额度。
        recent = await self._conversations.history(conversation_id, limit=50)
        horizon = now - timedelta(hours=_REPEAT_WINDOW_HOURS)
        for message in reversed(recent):
            if message.role == "user":
                break
            if message.role != "assistant" or message.produced_by != "initiative":
                continue
            said_at = _parse_instant(message.created_at)
            if said_at is not None and said_at < horizon:
                continue
            if _is_repeat(spoken_line, message.content):
                await self._note_silence(reason="repeat", day=day, now=now)
                # 标记持久化：拦截的候选在这段沉默里已处理过，不重复付
                # compose/复核的成本。
                await self._save_episode_marker(episodes)
                return None
        # 送出前模型复核（Starlit「到期不等于授权发送」）：确定性门都过了，
        # 再由模型按当前上下文判一次；明确的「不合适」才拦下，其余一律放行。
        if not await self._rejudge(line=spoken_line, reason=reason, now=now):
            await self._note_silence(reason="rejudged_out", day=day, now=now)
            await self._save_episode_marker(episodes)
            return None
        # 锁内额度复核 + 插入 + 计数（延后项 #2 收口）：cap 门在 tick 的
        # state 快照上判定，从快照到这里隔着 history、rejudge 多个 await——
        # 另一个入口（boot、return、第二个 pump）在这段窗口里 commit 一句，
        # 把当日额度用满。复核、insert、计数三步占住同一把锁：另一个入口的
        # 插入只能在本次临界区之前或之后完整发生，临界区之后进来的读到
        # count 已含这一句——超一天上限一句的罕见竞态从根上消失。
        # _note_silence 自己要拿同一把锁（不可重入），silence 记账在锁外做。
        stage_now = await self._stage()
        cap_now = self._cadence.cap_for_stage(stage_now) if stage_now else 0
        # P-234: the row's own stamp, so the live bubble and the reloaded
        # history cannot disagree about which minute she said it.
        stamp: dict[str, str] = {}
        message_id: str | None = None
        async with self._state_lock:
            fresh = await self._state()
            fresh_used = (
                int(fresh.get("count") or 0)
                if str(fresh.get("day") or "") == day
                else 0
            )
            # 小时窗与当天上限在同一临界区复核：上限门在快照上判定，从快照到
            # 这里隔着多个 await，另一个入口可能在这段窗口里把这一小时用满。
            fresh_hour = self._hour_used(fresh, now)
            hour_full = self._hour_full(fresh, now)
            if (not cap_now or fresh_used < cap_now) and not hour_full:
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
                # 计数与插入在同一临界区：另一个入口在本次临界区之后进来时，
                # 读到的 count 已含这一句，cap 门据此拦下它。
                # Re-read instead of writing a fresh dict: ``_note_silence``
                # writes the same row, and a hand-built dict here would drop
                # every field it added (the silence tally and ``silence_last``).
                # One row, one writer at a time, merge not replace. The caller's
                # ``episodes`` carries this line's new marker, which the row
                # cannot have yet; everything else defers to what is committed.
                # 调用方快照里可能有别的键在「读快照 → 拿到锁」之间被另一个入口
                # 更新过，整份并入会把刚提交的新值回退成陈旧值，让「这段沉默里
                # 说过」的守卫失效。所以只覆盖本次真正新增的那一个标记，其余一律
                # 以锁内读到的已提交值为准。
                committed = dict(fresh.get("episodes") or {})
                new_markers = {
                    key: value
                    for key, value in episodes.items()
                    if committed.get(key) != value
                }
                merged_episodes = {**committed, **new_markers}
                fresh.update(
                    {
                        "day": day,
                        "count": fresh_used + 1,
                        "hour_key": _hour_key(now),
                        "hour_count": fresh_hour + 1,
                        "last": now.isoformat(),
                        "episodes": merged_episodes,
                    }
                )
                await self._save(fresh)
        # 放弃路径：insert 没发生（另一个入口用满了当日额度），silence
        # 记账在锁外（_note_silence 拿同一把锁），episode 标记不持久化——
        # 没有说出口的话不算「这段沉默里说过」。
        if message_id is None:
            # 两种用满要分开报：小时窗用满是节奏问题，当天用满是总量问题。
            await self._note_silence(
                reason="hour_cap" if hour_full else "cap_recheck", day=day, now=now
            )
            return None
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

    async def _in_programme_break(
        self, now: datetime, *, day: str, note: bool
    ) -> bool:
        """节目单说这一段一句都不说时返回 True。

        休息段的 0 句是硬规则（`docs/compose/spec/programme-20261112.md`）：
        tick、启动问候、归来问候三条入口都要读它。只有 tick 读时，直播里进入
        休息段之后，她一启动或一回来就开口，规则只对其中一条路生效。
        """

        if self._programme is None:
            return False
        view = self._programme.current(now)
        if view.segment.rules["max_sentences"] != 0:
            return False
        if note:
            await self._note_silence(reason="programme_break", day=day, now=now)
        return True

    async def maybe_speak(self, *, emit: Any = None) -> dict[str, Any] | None:
        """Open with a line if the ruler says one may fire right now.

        None means she stays quiet ✓: the stage does not allow it ✓, the day's
        cap is spent ✓, the cooldown has not passed ✓, or there is no entry
        for this hour ✓.
        """

        now = self._clock.now().astimezone()
        day = now.date().isoformat()
        mode = await self.get_mode()
        if mode == "off":
            await self._note_silence(reason="off", day=day, now=now)
            return None
        # 节目单的休息段对启动问候同样有效：规则说这一段不说话。
        if await self._in_programme_break(now, day=day, note=True):
            return None
        state = await self._state()
        used_today = int(state.get("count") or 0) if str(state.get("day") or "") == day else 0
        # 小时窗（G9）：直播的开口摊到整场，不挤在前两小时说掉。
        if self._hour_full(state, now):
            await self._note_silence(reason="hour_cap", day=day, now=now)
            return None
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
        item, line, silence = explain_pick(
            trigger,
            stage,
            used_today=used_today,
            last_spoken_at=last_spoken,
            now=now,
            current_hour=now.hour,
            # 冷却不是一个固定节拍：按 (日子, 触发, 当天第几句) 在 0.7–1.3 倍
            # 之间取一档，同一天内结论稳定，换一天才换档
            # （`jittered_cooldown`，backlog「不规则多档节奏」）。
            # 基准取自当前节奏档：漏掉 base_minutes 会让 stage 在启动路径上
            # 仍然按陪伴档的 45 分钟冷却，两档的差别只在高频循环里生效。
            cooldown_minutes=jittered_cooldown(
                day=day,
                trigger=trigger,
                used_today=used_today,
                base_minutes=self._cadence.cooldown_min,
            ),
            # The day's allowance follows the relationship stage (P-107): a
            # stranger gets at most one line, a close friend more -- never more
            # than the ruler's cost ceiling.
            daily_cap=self._cadence.cap_for_stage(stage),
        )
        if item is None or line is None:
            await self._note_silence(
                reason=silence or "no_entry", day=day, now=now, trigger=trigger
            )
            return None
        return await self._send_or_record(
            item=item,
            line=line,
            record_only=(mode == "record_only"),
            emit=emit,
            now=now,
            day=day,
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
        mode = await self.get_mode()
        if mode == "off":
            return None
        gap_minutes = max(0, int((moment - previous).total_seconds() // 60))
        if not (RETURN_AFTER_MINUTES <= gap_minutes < RETURN_BEFORE_MINUTES):
            return None
        stage = await self._stage()
        if not stage:
            return None
        day = moment.date().isoformat()
        # 休息段里不问候：与 tick 同一条硬规则，归来不因用户在场而例外。
        if await self._in_programme_break(moment, day=day, note=False):
            return None
        state = await self._state()
        used_today = int(state.get("count") or 0) if str(state.get("day") or "") == day else 0
        # 小时窗（G9）：额度用满时这次归来不问候，与「一天只问一次」同一条纪律。
        if self._hour_full(state, moment):
            return None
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
            daily_cap=self._cadence.cap_for_stage(stage),
        )
        if picked is None:
            return None
        item, line = picked
        episodes["presence.return"] = episode
        return await self._send_or_record(
            item=item,
            line=line,
            record_only=(mode == "record_only"),
            emit=emit,
            now=moment,
            day=day,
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
            logger.warning("speaker: landmark read failed", exc_info=True)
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
            logger.warning("speaker: agenda read failed", exc_info=True)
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
            logger.warning("speaker: agenda read failed (recall)", exc_info=True)
            return None
        threshold = now - timedelta(hours=RECALL_MIN_AGE_HOURS)
        for item in view.get("items") or []:
            if str(item.get("kind") or "") != "intention":
                continue
            if item.get("due_at"):
                # Dated rows belong to the commitment nudge, including their
                # grace window and their "overdue is the sweep's job" rule.
                continue
            if item.get("followed_up_at"):
                # 已经问出口的愿望让位给下一件（P0-1）：跟进标记使它不再占据候选首位。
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
            logger.warning("speaker: reflection read failed", exc_info=True)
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
            logger.warning("speaker: energy read failed", exc_info=True)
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
            logger.warning("speaker: user affect read failed", exc_info=True)
            return None
        if not rows:
            return None
        try:
            view = await self._energy.load_view(now=now)
        except Exception:  # noqa: BLE001 - no load read means no honesty check
            logger.warning("speaker: energy read failed (honesty check)", exc_info=True)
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

        now = self._clock.now().astimezone()
        day = now.date().isoformat()
        state = await self._state()
        if busy:
            await self._note_silence(reason="busy", day=day, now=now)
            return None
        last_user = _parse_instant(last_user_message_at)
        if last_user is None:
            await self._note_silence(reason="no_user_message", day=day, now=now)
            return None
        # 学习式作息：自主 tick 朝着沉默开口，用户的休息谷里不开口。
        # boot/return 问候不受此门（用户主动在场，app 打开就是他醒着）。
        if self._rhythm is not None:
            from sora.presence.rhythm import PHASE_VALLEY

            if await self._rhythm.phase(now) == PHASE_VALLEY:
                await self._note_silence(reason="user_valley", day=day, now=now)
                return None
        # 手动在场：用户显式声明在忙/离开，自主 tick 退让（不猜测，只读声明）。
        if self._user_presence is not None:
            from sora.presence.user_presence import blocks_initiative

            status = await self._user_presence.get()
            if blocks_initiative(status):
                reason = "user_busy" if status == "busy" else "user_away"
                await self._note_silence(reason=reason, day=day, now=now)
                return None
        # 开口模式（Super-agent record-only 借题）：off 不评估不开口；
        # record_only 照常评估，发送前分叉为「本会说什么」的记录。
        mode = await self.get_mode()
        if mode == "off":
            await self._note_silence(reason="off", day=day, now=now)
            return None
        record_only = mode == "record_only"
        # 节目单的休息段：规则说这一段不说话，就在进入候选之前停下。
        if await self._in_programme_break(now, day=day, note=True):
            return None
        silence_minutes = max(0, int((now - last_user).total_seconds() // 60))
        stage = await self._stage()
        if not stage:
            await self._note_silence(reason="no_stage", day=day, now=now)
            return None
        used_today = int(state.get("count") or 0) if str(state.get("day") or "") == day else 0
        # 小时窗（G9）：高频循环最容易把额度集中用掉，这里先挡一道。
        if self._hour_full(state, now):
            await self._note_silence(reason="hour_cap", day=day, now=now)
            return None
        episodes = dict(state.get("episodes") or {})
        last_spoken = _parse_instant(state.get("last"))

        #: The reason the last ``_pick`` declined, so the caller can write it.
        #: A list rather than a return value keeps ``_pick``'s shape (item, line)
        #: unchanged for the two call sites that use its result directly.
        declined: list[str] = []

        def _pick(trigger: str, signal: tuple[str, int] | None, episode: str):
            if str(episodes.get(trigger) or "") == episode:
                declined.append("episode_spoken")
                return None
            item, line, reason = explain_pick(
                trigger,
                stage,
                used_today=used_today,
                last_spoken_at=last_spoken,
                now=now,
                current_hour=now.hour,
                signal=signal,
                cooldown_minutes=jittered_cooldown(
                    day=day,
                    trigger=trigger,
                    used_today=used_today,
                    base_minutes=self._cadence.cooldown_min,
                ),
                daily_cap=self._cadence.cap_for_stage(stage),
            )
            if item is None or line is None:
                declined.append(reason or "no_entry")
                return None
            return item, line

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
                    # episode 标记本地先行；持久化分两种：speak 由 _write 的
                    # 合并写回，record_only 不持久化（不消耗 episode 的承诺，
                    # 见 _save_episode_marker 的 docstring）。
                    episodes[candidate.trigger] = candidate.episode
                    spoken = await self._send_or_record(
                        item=item,
                        line=line,
                        record_only=record_only,
                        emit=emit,
                        now=now,
                        day=day,
                        episodes=episodes,
                        relates_to=candidate.relates_to,
                        relates_to_text=candidate.relates_to_text,
                        expires_at=candidate.expires_at,
                    )
                    # 跟进标记只在消息真正写入之后发生：_write 返回 None
                    # （被重复拦截等）不算跟进。
                    if (
                        spoken is not None
                        and self._intentions is not None
                        and candidate.trigger in (
                            "memory.pending_commitment",
                            "memory.recall_pending",
                        )
                        and candidate.relates_to
                    ):
                        await self._intentions.mark_followed_up(candidate.relates_to)
                    return spoken

        decision = self._time_trigger(
            now=now,
            silence_minutes=silence_minutes,
            last_user_key=last_user.isoformat(),
        )
        if decision is None:
            # The clock names no trigger for this moment. If a candidate was
            # evaluated and suppressed on the way here (the cap, the cooldown,
            # an already-spoken episode), that suppression IS the reason she
            # is quiet -- 「今天说得已经够多」 answers the question 「这一刻没有
            # 理由开口」 would leave open. Only an empty ``declined`` means no
            # pick happened at all, and then the clock's own reason applies.
            await self._note_silence(
                reason=declined[-1] if declined else "no_trigger", day=day, now=now
            )
            return None
        trigger, signal, episode = decision
        picked = _pick(trigger, signal, episode)
        if picked is None:
            await self._note_silence(
                reason=declined[-1] if declined else "no_entry",
                day=day,
                now=now,
                trigger=trigger,
            )
            return None
        item, line = picked
        # 与候选触发同规：episode 标记本地先行，持久化分两种（speak 由
        # _write 写回，record_only 不持久化）。
        episodes[trigger] = episode
        return await self._send_or_record(
            item=item,
            line=line,
            record_only=record_only,
            emit=emit,
            now=now,
            day=day,
            episodes=episodes,
            # A clock line relates to nothing; it is only valid today.
            relates_to=None,
            expires_at=_day_end(now),
        )