"""The companion's life heartbeat (B2).

A single asyncio task ticks the life paths inside Core. The loop owns
SCHEDULING only: what a tick actually does is decided by the injected callback
(B3 wires candidate producers, B4 the first autonomous step). The hard
boundaries come from the design review and are structural, not conventional:

- **Off by default.** ``app.py`` creates the loop only when
  ``sora.config.autonomy_enabled()`` is true; otherwise no task exists at all.
- **One merged tick per wake.** A long clock gap (sleep, suspend, machine
  pause) yields ONE callback invocation whose outcome reports how many
  interval boundaries were folded into it -- never per-interval catch-up
  replays, and no "I've been busy all along" backfill.
- **Gates before every tick.** A user turn in flight, pending tool approvals,
  or a sealed vault defer the tick (defer, not lose: the merge window keeps
  growing while gated, so nothing is executed and nothing is invented).
- **Prompt shutdown order.** ``stop()`` cancels the task and waits for it;
  ``app.py`` calls it before closing the gateway and the engine.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sora.config import INNER_SHARE_MIN_AGE_HOURS as DEFAULT_INNER_SHARE_MIN_AGE_HOURS
from sora.ports.clock import DUE_GRACE, Clock, SystemClock

logger = logging.getLogger(__name__)

TickCallback = Callable[[datetime], Awaitable[None]]
# Gates may be plain predicates or async database reads: the real assembly's
# "are tools pending?" is a COUNT query, and a gate that silently returned a
# coroutine read as always-true -- every tick deferred, forever, and no sync
# test could see it because fakes return plain bools.
Gate = Callable[[], "bool | Awaitable[bool]"]

MIN_INTERVAL_S = 0.01


@dataclass(frozen=True, slots=True)
class LifeTickOutcome:
    """Content-free record of one heartbeat.

    ``reason`` is a closed set: ran | busy | pending_tools | vault | stopping.
    ``merged_intervals`` counts how many interval boundaries this single tick
    covers (0 for the first tick, >=1 after any gap) -- the number B3/B4 use
    to do one merged reconcile instead of per-interval compensations.
    """

    ran: bool
    reason: str
    merged_intervals: int = 0


class LifeLoop:
    """The one heartbeat task. Create via :meth:`start`, stop via :meth:`stop`."""

    def __init__(
        self,
        *,
        clock: Clock | None = None,
        interval_s: float = 60.0,
        on_tick: TickCallback | None = None,
        busy: Gate | None = None,
        tools_pending: Gate | None = None,
        vault_open: Gate | None = None,
    ) -> None:
        self._clock = clock or SystemClock()
        self._interval_s = max(MIN_INTERVAL_S, float(interval_s))
        self._on_tick = on_tick
        self._busy = busy or (lambda: False)
        self._tools_pending = tools_pending or (lambda: False)
        self._vault_open = vault_open or (lambda: True)
        self._task: asyncio.Task[None] | None = None
        self._last_tick_at: datetime | None = None

    def start(self) -> asyncio.Task[None] | None:
        """Start the single heartbeat task; returns None if already running."""
        if self._task is not None and not self._task.done():
            return None
        self._task = asyncio.get_running_loop().create_task(self._run())
        return self._task

    async def stop(self) -> None:
        """Cancel the heartbeat and wait until it is done. Idempotent."""
        task = self._task
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        self._task = None

    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(self._interval_s)
            try:
                await self.tick_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                # The heartbeat must survive a failing tick; the failure is
                # logged content-free and the next interval tries again.
                logger.exception("life loop tick failed")

    async def _resolve_gate(self, gate: Gate) -> bool:
        value = gate()
        if isinstance(value, Awaitable):
            return bool(await value)
        return bool(value)

    async def tick_once(self) -> LifeTickOutcome:
        """Run at most one gated, merged tick. Testable without sleeping."""
        if await self._resolve_gate(self._busy):
            return LifeTickOutcome(ran=False, reason="busy")
        if await self._resolve_gate(self._tools_pending):
            return LifeTickOutcome(ran=False, reason="pending_tools")
        if not await self._resolve_gate(self._vault_open):
            return LifeTickOutcome(ran=False, reason="vault")

        now = self._clock.now()
        merged = 0
        if self._last_tick_at is not None:
            elapsed_s = (now - self._last_tick_at).total_seconds()
            merged = max(0, int(elapsed_s // self._interval_s) - 1)
        self._last_tick_at = now
        if self._on_tick is not None:
            await self._on_tick(now)
        return LifeTickOutcome(ran=True, reason="ran", merged_intervals=merged)


# --- B3: proactive candidate producers (pure local reads, zero Provider) ---

INTENTION_DUE_KIND = "intention_due"
NEXT_STEP_STALLED_KIND = "project_next_step_stalled"
# Alias, not a second definition: the constant lives in ports/clock because
# the agenda sweep (presence, a lower layer) must read the same grace, and a
# domain module may not import upward to reach it.
DEFAULT_DUE_GRACE = DUE_GRACE
DEFAULT_NEXT_STEP_IDLE = timedelta(days=3)


def _stall_reason(*, title: str, text: str, waiting_on: object, idle_days: int) -> str:
    """One line saying how long this step has been waiting, and on whom.

    The "on whom" half is not decoration: the candidate reaches the shell's
    proposal panel, and a line reading "her next step has waited 3 days" about
    a step that is waiting on somebody else states something false to the
    user. When nobody is named, the step is simply overdue.
    """
    head = f"项目「{title[:30]}」的下一步已等待约 {idle_days} 天"
    who = str(waiting_on).strip() if waiting_on else ""
    return f"{head}（在等 {who[:20]}）" if who else head


@dataclass(frozen=True, slots=True)
class ProducerReport:
    """Content-free tally of one producer pass.

    ``candidates`` carries the dicts ``propose()`` returned (same shape as an
    ``initiative.list`` row) so the heartbeat can push exactly what is new
    without a second read racing the write it just made.
    """

    proposed: int = 0
    skipped_existing: int = 0
    skipped_no_source: int = 0
    kinds: tuple[str, ...] = ()
    candidates: tuple[dict[str, Any], ...] = ()


async def run_life_producers(
    *,
    now: datetime,
    initiatives: Any,
    intentions: Any | None = None,
    activity: Any | None = None,
    due_grace: timedelta = DEFAULT_DUE_GRACE,
    next_step_idle: timedelta = DEFAULT_NEXT_STEP_IDLE,
) -> ProducerReport:
    """Turn due commitments and stalled next steps into gated candidates.

    Every candidate carries the ``source_evidence_id`` of the store row it
    came from, so A1's propagation retires it when that source is forgotten;
    ``candidate_payloads`` keeps one source from re-proposing every tick.
    Producers are pure database reads plus ``InitiativeStore.propose`` -- no
    model port exists on this path, so a Provider cannot be billed from here.
    Ritual candidates (design review ③) are intentionally absent: the ritual
    tables carry no source column, and a candidate without lineage would sit
    outside A1's boundary. Wiring them needs either a migration or an explicit
    stateless declaration -- a design decision, not a TODO hidden in code.
    """
    now_iso = now.isoformat()
    proposed: list[dict[str, Any]] = []
    skipped_existing = skipped_no_source = 0
    kinds: list[str] = []

    if intentions is not None:
        seen = {
            payload.get("intention_id")
            for payload in await initiatives.candidate_payloads(INTENTION_DUE_KIND)
        }
        for item in await intentions.due_intentions(now=now_iso, grace=due_grace):
            intention_id = str(item["intention_id"])
            source = item.get("source_evidence_id")
            if intention_id in seen:
                skipped_existing += 1
                continue
            if not source:
                # A commitment recorded without evidence has no lineage to
                # carry; it stays a direct user matter, not an autonomous one.
                skipped_no_source += 1
                continue
            candidate = await initiatives.propose(
                kind=INTENTION_DUE_KIND,
                reason=f"到期的约定：{str(item['cue'])[:40]}",
                payload={
                    "intention_id": intention_id,
                    "cue": str(item["cue"]),
                    "action": str(item["action"]),
                    "due_at": str(item["due_at"]),
                },
                source_evidence_id=str(source),
                now=now,
                expires_in=due_grace,
            )
            proposed.append(candidate)
            if INTENTION_DUE_KIND not in kinds:
                kinds.append(INTENTION_DUE_KIND)

    if activity is not None:
        seen = {
            payload.get("next_step_id")
            for payload in await initiatives.candidate_payloads(NEXT_STEP_STALLED_KIND)
        }
        # Companion-owned stalls only: this kind feeds the autonomy executor,
        # which refuses non-companion projects anyway (only_companion_projects)
        # -- proposing candidates that can only die at the gate is noise.
        # User/shared stalls get the care-offer channel instead (§3).
        for item in await activity.stalled_next_steps(
            now=now_iso, idle_for=next_step_idle, owner="companion"
        ):
            step_id = str(item["next_step_id"])
            source = item.get("source_evidence_id")
            if step_id in seen:
                skipped_existing += 1
                continue
            if not source:
                skipped_no_source += 1
                continue
            idle_days = max(1, int(next_step_idle.total_seconds() // 86400))
            candidate = await initiatives.propose(
                kind=NEXT_STEP_STALLED_KIND,
                # Say who is being waited on. A step blocked on another party
                # is genuinely stalled, and "her next step has waited 3 days"
                # reads as if she were the one sitting on it.
                reason=_stall_reason(
                    title=str(item["title"]),
                    text=str(item["text"]),
                    waiting_on=item.get("waiting_on"),
                    idle_days=idle_days,
                ),
                payload={
                    "project_id": str(item["project_id"]),
                    "next_step_id": step_id,
                    "text": str(item["text"]),
                },
                source_evidence_id=str(source),
                now=now,
                expires_in=next_step_idle,
            )
            proposed.append(candidate)
            if NEXT_STEP_STALLED_KIND not in kinds:
                kinds.append(NEXT_STEP_STALLED_KIND)

    return ProducerReport(
        proposed=len(proposed),
        skipped_existing=skipped_existing,
        skipped_no_source=skipped_no_source,
        kinds=tuple(kinds),
        candidates=tuple(proposed),
    )


# --- companion-life-slice: care offers unlock at the CLOSE stage ---

CARE_OFFER_KIND = "care_offer"
# Stage names that unlock proactive help (relationship.py's CLOSE/RAPPORT).
CARE_OFFER_STAGES: frozenset[str] = frozenset({"挚友", "默契"})
# Inner-motive threshold: the order signal must be at or above this for an
# offer to go out (double gate: standing AND wanting, needs-signal-slice §3).
CARE_OFFER_ORDER_MIN = 0.6


async def run_care_offer_producer(
    *,
    now: datetime,
    initiatives: Any,
    activity: Any,
    relationship: Any,
    needs: Any = None,
    idle_for: timedelta = DEFAULT_NEXT_STEP_IDLE,
) -> ProducerReport:
    """At the close stage, stalled USER/SHARED next steps earn an offer.

    The autonomy executor still refuses to advance a non-companion project
    (``only_companion_projects``); this producer is the sanctioned channel
    the design asks for: she ASKS ("要不要我帮你推进？"), the user answers
    through initiative.decide, and only consent moves the step. Two gates:
    relationship stage (挚友/默契 -- a fresh acquaintance does not grab the
    user's workload) AND, when the needs store is wired, an inner "want to
    close open loops" level (order >= 0.6) -- motive plus standing, never
    standing alone (needs-signal-slice §3).

    Pure database reads plus propose(), same zero-Provider discipline as
    the other producers; the offer candidate carries the step's source
    lineage so forgetting the evidence retires the offer too.
    """

    try:
        rel = await relationship.relationship()
        stage = str(rel.get("stage") or "")
    except Exception:  # noqa: BLE001 - a broken read means no offers today
        logger.warning("care offer: relationship read failed", exc_info=True)
        return ProducerReport()
    if stage not in CARE_OFFER_STAGES:
        return ProducerReport()
    # Inner-motive gate (needs-signal-slice §3): offering to take over
    # someone's stalled work needs the WANT (order >= 0.6), not just the
    # standing. Unwired store = gate passes (single-gate compatibility for
    # existing tests); wiring adds the second half of the double gate.
    if needs is not None:
        try:
            levels = await needs.levels()
            if levels.get("order", 0.5) < CARE_OFFER_ORDER_MIN:
                return ProducerReport()
        except Exception:  # noqa: BLE001 - a broken read closes the gate
            logger.warning("care offer: needs read failed", exc_info=True)
            return ProducerReport()

    proposed: list[dict[str, Any]] = []
    kinds: list[str] = []
    seen = {
        payload.get("next_step_id")
        for payload in await initiatives.candidate_payloads(CARE_OFFER_KIND)
    }
    now_iso = now.isoformat()
    for item in await activity.stalled_next_steps(now=now_iso, idle_for=idle_for):
        step_id = str(item["next_step_id"])
        source = item.get("source_evidence_id")
        # Her own projects are her business (the autonomy executor already
        # advances them); an offer is only for the user's/shared workload.
        if str(item.get("owner") or "") == "companion":
            continue
        if not source or step_id in seen:
            continue
        title = str(item["title"])[:30]
        idle_days = max(1, int(idle_for.total_seconds() // 86400))
        candidate = await initiatives.propose(
            kind=CARE_OFFER_KIND,
            reason=f"「{title}」停了约 {idle_days} 天，要不要我帮你推进这一步？",
            payload={
                "project_id": str(item["project_id"]),
                "next_step_id": step_id,
                "text": str(item["text"]),
            },
            source_evidence_id=str(source),
            now=now,
            expires_in=timedelta(days=1),
        )
        proposed.append(candidate)
        kinds.append(CARE_OFFER_KIND)
    return ProducerReport(
        proposed=len(proposed),
        skipped_existing=0,
        skipped_no_source=0,
        kinds=tuple(kinds),
        candidates=tuple(proposed),
    )


INNER_SHARE_KIND = "inner_share"
#: 她一次只提一件事：多件一起提，就不像是「有一句想说」了。
INNER_SHARE_MAX = 1
#: 「她压了多久」的时间闸（P-132 / 路线图 P-40 的未做项）。一条刚记下十分钟的
#: 心事，下一拍就来提「我有一句想跟你说」，不是压着，是倒出来。所以只有**放过一段
#: 时间**的那条才会被提；6 小时是**声明的常数**（不是量出来的），写在提新闻的同一处，
#: 理由与阈值一起可读。
INNER_SHARE_MIN_AGE_HOURS = DEFAULT_INNER_SHARE_MIN_AGE_HOURS


def _parsed_instant(value: Any) -> datetime | None:
    """A stored ISO stamp as an aware datetime, or None when it is not one.

    The private space writes UTC stamps; a naive one is read as UTC, the same
    rule the initiative speaker's parser uses. None means "cannot measure the
    age", which for the gate below is a skip: a thought whose age cannot be
    proven is not one she has provably held.
    """

    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    from datetime import UTC

    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


async def run_inner_share_producer(
    *,
    now: datetime,
    initiatives: Any,
    inner: Any = None,
    min_age_hours: float | None = None,
) -> ProducerReport:
    """她有一句想跟你说（inner-life §6 的「自我分享」那一半）。

    规格 §6 说分享要过 relevance / timing / share_policy / privacy /
    user_burden / truthfulness 六道检查。这一片把它们拆给各处已有的闸：

    - **privacy**：只提**她自己的**私密空间（用户的东西不是她的心事，inner-life
      §3/§9）；
    - **truthfulness**：提议里**不带正文**——只说「我有一句想跟你说」；正文仍然只
      从那道闸出来（你答应了，她才说出口）；
    - **timing / user_burden**：现有的提议闸管（安静时段、冷却、每日额度）——这一条
      提议走同一道闸；
    - **relevance**：她确实有还没说出口的话（不是凭空想起）。

    Zero-Provider：纯读 + propose()，与其他 producer 同一套纪律。
    """

    if inner is None or initiatives is None:
        return ProducerReport()
    hours = INNER_SHARE_MIN_AGE_HOURS if min_age_hours is None else min_age_hours
    try:
        # inner-life §11: 「用户关闭私密内容后，后续主动和普通对话不再使用它」.
        # The proactive path is the one that USED it, so this is where the
        # switch bites. (The prompt never carried it -- the privacy rule in
        # sora/runtime/context.py holds it out -- so ordinary conversation
        # already answers to that half of the sentence.)
        if not await inner.private_space_enabled():
            return ProducerReport()
        thoughts = await inner.list_private(limit=5)
    except Exception:  # noqa: BLE001 - a broken read means no proposal today
        logger.warning("inner share: private space read failed", exc_info=True)
        return ProducerReport()
    if not thoughts:
        return ProducerReport()
    threshold = now - timedelta(hours=hours)
    seen = {
        payload.get("thought_id")
        for payload in await initiatives.candidate_payloads(INNER_SHARE_KIND)
    }
    proposed: list[dict[str, Any]] = []
    kinds: list[str] = []
    for thought in reversed(thoughts):  # the one she has held longest goes first
        thought_id = str(thought.get("thought_id") or "")
        if not thought_id or thought_id in seen:
            continue
        recorded = _parsed_instant(thought.get("created_at"))
        if recorded is None or recorded > threshold:
            # Too fresh (or unmeasurable): she has not held it long enough to
            # call it 「压了几天的一句话」. It stays in the drawer and the next
            # ticks will consider it again once it has aged.
            continue
        if str(thought.get("kind") or "") == "draft":
            # A half-written draft may not be published as her utterance
            # (inner-life §4.2: a truncated draft is not a finished product),
            # so offering it would be a proposal that can never be accepted
            # into the conversation. It stays in her drawer.
            continue
        candidate = await initiatives.propose(
            kind=INNER_SHARE_KIND,
            reason="我有一句想跟你说",
            payload={"thought_id": thought_id},
            now=now,
        )
        proposed.append(candidate)
        kinds.append(INNER_SHARE_KIND)
        if len(proposed) >= INNER_SHARE_MAX:
            break
    return ProducerReport(
        proposed=len(proposed),
        skipped_existing=0,
        skipped_no_source=0,
        kinds=tuple(kinds),
        candidates=tuple(proposed),
    )


async def run_agenda_sweep(*, now: datetime, agenda: Any) -> ProducerReport:
    """Close commitments that missed their window (goals-life §7).

    This producer surfaces NOTHING. §7 asks that a missed reminder be
    expired, merged or notified -- and expiring is the part that was
    missing: the only expiry path lived inside ``ProspectiveStore.propose()``,
    which runs when the user says something. A commitment that aged past the
    grace window therefore stayed ``open`` until that moment, and the first
    thing that then happened to it was being marked expired: nobody ever saw
    it, and the row never left the open set on its own.

    Expiring here does not re-announce the miss either: the reminder
    producer already surfaced the commitment while it was still inside its
    window, and a second "you missed this" candidate would say the same
    thing twice. ``missed`` counts the closures so the tick's report is
    honest about what it did -- content-free, like every other field.

    Pure local read plus one UPDATE; no Provider is reachable from here.
    """
    try:
        expired = await agenda.expire_overdue(now=now)
    except Exception:  # noqa: BLE001 - a failed sweep never fails the tick
        logger.warning("agenda sweep failed", exc_info=True)
        return ProducerReport()
    return ProducerReport(proposed=0, kinds=("agenda_expired",) if expired else ())


GOAL_WAIT_KIND = "wait"


async def run_goal_wait_producer(*, now: datetime, goals: Any, initiatives: Any) -> ProducerReport:
    """Give §5's goal selection a caller (goals-life §5).

    §5 asks which goal she should work on, weighed by ten factors and bounded
    by four hard constraints. None of that is implemented, and the function
    that used to answer it -- ``decide_initiative`` -- had **zero callers**:
    goals could be created, advanced, failed and completed, and no production
    path ever chose anything because of one. This producer is that missing
    wire, and it deliberately does LESS than the section asks:

    - It proposes ``wait``, never ``act``. The autonomy executor accepts only
      ``NEXT_STEP_STALLED_KIND`` and refuses everything else as
      ``not_executable``; proposing ``act`` here would produce a candidate that
      is refused at the gate, which is exactly the shape C3 left behind --
      wired-looking, doing nothing. ``wait`` is visible, presentable and
      feedback-able without becoming a new autonomous trigger.
    - It proposes only when there is nothing else to propose, so it never
      competes with a real stall or a care offer.
    - It stays silent when there is no active goal. Quiet discipline: no goal
      is not a reason to talk.

    Pure local reads plus one ``propose``. No Provider is reachable from here,
    same as every other producer.
    """
    try:
        active = await goals.list_goals(status="active")
    except Exception:  # noqa: BLE001 - a broken read means no candidates today
        logger.warning("goal wait producer failed", exc_info=True)
        return ProducerReport()
    if not active:
        return ProducerReport()

    goal = active[0]
    goal_id = str(goal["goal_id"])
    # `propose` always inserts a fresh row, so without this check a heartbeat
    # running every few minutes would stack one identical candidate per tick,
    # forever. The other producers dedupe the same way, through
    # candidate_payloads scoped to their own kind.
    already = {
        (p.get("goal_id"), p.get("next_step"))
        for p in await initiatives.candidate_payloads(GOAL_WAIT_KIND)
    }
    pending: list[str] = []
    try:
        detail = await goals.get_goal(goal_id)
        if detail is not None:
            pending = [s for s in detail["steps"] if s.get("status") == "pending"]
    except Exception:  # noqa: BLE001 - unreadable steps still leave a wait
        logger.warning("goal wait producer step read failed", exc_info=True)

    next_step = pending[0]["text"] if pending else None
    if (goal_id, next_step) in already:
        return ProducerReport()

    try:
        candidate = await initiatives.propose(
            kind=GOAL_WAIT_KIND,
            reason=f"她有在进行中的目标：{str(goal['title'])[:30]}",
            payload={"goal_id": goal_id, "next_step": next_step},
            now=now,
            expires_in=timedelta(days=1),
        )
    except Exception:  # noqa: BLE001 - never fail the tick over one candidate
        logger.warning("goal wait propose failed", exc_info=True)
        return ProducerReport()
    return ProducerReport(
        proposed=1,
        kinds=(GOAL_WAIT_KIND,),
        candidates=(candidate,),
    )


MEMORY_ECHO_KIND = "memory_echo"
#: 「很久以前」的默认门槛与候选存活时长。两个数值都是声明的默认值，未经标定。
DEFAULT_MEMORY_ECHO_MIN_AGE = timedelta(days=14)
MEMORY_ECHO_TTL = timedelta(days=7)


async def run_memory_echo_producer(
    *,
    now: datetime,
    initiatives: Any,
    episodes: Any,
    min_age: timedelta = DEFAULT_MEMORY_ECHO_MIN_AGE,
) -> ProducerReport:
    """主动回响（市场调研 §3.5，Replika 形态）：很久以前开始、至今没有聊完的话题。

    纯数据库读加 ``InitiativeStore.propose``，这条路径上不存在 model port，
    Provider 无法从这里被计费。候选携带该经历最早一条 evidence 的 id 作谱系
    （``get_episode`` 的 evidence 列表按 recorded_at 排序），A1 遗忘传播会随
    来源退休候选；``candidate_payloads`` 按 episode_id 去重，同一经历不会
    每一拍重复提出。候选只是提出，是否开口仍由 InitiativeSpeaker 的配额、
    冷却与时段门决定。
    """
    threshold = now - min_age
    seen = {
        payload.get("episode_id")
        for payload in await initiatives.candidate_payloads(MEMORY_ECHO_KIND)
    }
    proposed: list[dict[str, Any]] = []
    skipped_existing = skipped_no_source = 0
    # 显式放大扫描窗口：list_echoable 的默认 limit 是 10（按 started_at 取
    # 最近 10 条）——成熟库里最近 10 条几乎必然有近 14 天内开始的，「很久以前」
    # 的 episode 永远进不了年龄门槛，producer 静默永不产出（与
    # curiosity_producer 显式传 limit=50 同一纪律）。放大只是让年龄门槛内的
    # 旧经历能进入扫描窗口。
    for item in await episodes.list_echoable(limit=200):
        # 一条缺键的脏行只损失一条候选，不掀翻整拍 producer（与上面 started_at
        # 用 .get() 同一纪律）。
        raw_id = item.get("episode_id")
        if not raw_id:
            continue
        episode_id = str(raw_id)
        started = _parsed_instant(item.get("started_at"))
        if started is None or started >= threshold:
            # 太年轻（或开始时间无法度量）：还不够「很久以前」，之后的拍再看。
            continue
        if episode_id in seen:
            skipped_existing += 1
            continue
        source_evidence_id = str(item.get("first_evidence_id") or "")
        if not source_evidence_id:
            # 没有证据的经历没有谱系可携带，跳过。
            skipped_no_source += 1
            continue
        title = str(item.get("title") or "")
        candidate = await initiatives.propose(
            kind=MEMORY_ECHO_KIND,
            reason=f"很久没聊完的话题：{title[:40]}",
            payload={
                "episode_id": episode_id,
                "title": title,
                "started_at": str(item.get("started_at") or ""),
            },
            source_evidence_id=source_evidence_id,
            now=now,
            expires_in=MEMORY_ECHO_TTL,
        )
        proposed.append(candidate)
    return ProducerReport(
        proposed=len(proposed),
        skipped_existing=skipped_existing,
        skipped_no_source=skipped_no_source,
        kinds=(MEMORY_ECHO_KIND,) if proposed else (),
        candidates=tuple(proposed),
    )


SCHEDULE_EXCEPTION_KIND = "schedule_exception"


async def run_schedule_exception_producer(
    *,
    now: datetime,
    companion_life: Any,
    activity: Any,
) -> ProducerReport:
    """Let a rest day become a working day she actually planned (life-schedule).

    The schedule exceptions are recorded facts, never moods: a leave is the
    user's note, and this producer is the second allowed source -- a plan she
    already committed to. A rest day on which she still has unfinished
    companion-owned work is exactly that: the plan exists as rows
    (``shared_projects`` with an open next step), so writing ``workday`` states
    what is already true instead of inventing a mood. It is her own schedule
    decision, so it is written silently -- no candidate, no announcement; the
    life card and the phase are where it becomes visible.

    Boundaries, all deliberate:

    - Any unexpired override already set (the user's or her own) wins: this
      producer never overwrites one, and its own ``workday`` row is the
      once-a-day guard -- it expires at the next midnight.
    - Only rest days (the derived ``off_duty`` phase). The clock already
      derives overtime for the evening tail, so nothing here extends a
      workday past its end; a longer evening stays a user-recorded
      ``overtime`` override.
    - No leave is ever generated. There is no health signal on this path, and
      inventing one is precisely what the module docstring forbids.
    - Pure local reads plus one UPDATE; no Provider is reachable from here.
    """
    try:
        phase = await companion_life.derive_life_state(now)
    except Exception:  # noqa: BLE001 - a broken read means no decision today
        logger.warning("schedule exception producer failed", exc_info=True)
        return ProducerReport()
    if phase.override is not None:
        return ProducerReport()
    if phase.phase != "off_duty":
        return ProducerReport()
    try:
        projects = await activity.list_projects(limit=5, owner="companion")
    except Exception:  # noqa: BLE001 - an unreadable list means no decision
        logger.warning("schedule exception work read failed", exc_info=True)
        return ProducerReport()
    carrying = any(
        str(row.get("status")) == "active" and row.get("next_step") for row in projects
    )
    if not carrying:
        return ProducerReport()
    until = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        await companion_life.set_override(
            kind="workday",
            note="她自己的安排：手上的事还没收尾",
            until=until,
            origin="companion",
        )
    except Exception:  # noqa: BLE001 - never fail the tick over one decision
        logger.warning("schedule exception set failed", exc_info=True)
        return ProducerReport()
    return ProducerReport(kinds=(SCHEDULE_EXCEPTION_KIND,))


async def surface_new_candidates(emit: Any | None, report: ProducerReport) -> None:
    """Push the tick's new candidates to every window (B5: 推送式浮出).

    Without this, a heartbeat-proposed candidate exists only in the database:
    the shell learns of it by opening the initiatives page and polling — a
    pull surface can answer "is there anything?" but never "she just thought
    of something". The payload is the same shape as an ``initiative.list``
    row, so consumers keep one parser. Gating (quiet hours, budget, cooldown)
    stays where it always was: the shell arbitrates each candidate and only
    surfacing verdicts become visible.

    Never raises: a failed broadcast must not fail the tick that produced the
    candidates (``ctx.emit`` already swallows per-listener errors; this guard
    covers the emit being absent or the call itself being refused).
    """

    if emit is None or not report.candidates:
        return
    try:
        await emit("initiative.surface", {"candidates": list(report.candidates)})
    except Exception:  # noqa: BLE001 - bookkeeping must never fail the tick
        logger.warning("initiative.surface broadcast failed", exc_info=True)
