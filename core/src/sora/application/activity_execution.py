"""One recoverable unit of the companion's own work (11.5 B4, slice R1).

A *step* is one logical unit of work against a fixed input baseline; an *attempt*
is one try at it. This module owns the rules that make that pair safe:

- **Idempotency is durable, not in-process.** ``(project, actor, idempotency_key)``
  is unique in SQLite. The same key with the same digest replays the original
  step and never generates a second time; the same key with a different digest is
  a conflict (design§ 4.1, RT-02/RT-03).
- **One success per step, ever.** ``completed_artifact_id`` is written in the same
  transaction as the artifact and the project revision, so "succeeded" cannot
  exist without a real artifact behind it, and a replay after a lost response
  returns that artifact instead of re-running (INV-01, INV-05, RT-02).
- **Authority is re-checked immediately before the commit, not once at the
  start.** Consent, the project revision, cancellation and the step's own
  terminal state are all re-read inside the writing transaction, so a revoke or a
  cancel that lands while the work is running decides the outcome (INV-02,
  INV-03, RT-07/RT-09).
- **The executor is a port, and the default one is local.** R1 ships
  ``LocalCurationExecutor``: a deterministic, purely local pass over material the
  project already holds. It reaches no Provider, so the zero-Provider rule
  (AGENTS hard constraint) holds by construction on this path rather than by
  remembering to check. A model-backed executor is R2 and must arrive with
  explicit budget accounting, not by editing this one.

Nothing here schedules. *When* a step runs is the heartbeat's business (B2), and
*whether* it may run at all is the arbiter's (C4); this service answers "given
that this step was accepted, what is the truth about it now".
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.application.activity import ActivityStore
from sora.application.activity_budget import ActivityBudgetStore, BudgetLimits
from sora.application.activity_kinds import (
    UnknownActivityKindError,
    artifact_kind_for,
)
from sora.application.activity_modes import (
    UnknownActivityModeError,
    mode_for,
    mode_for_activity,
)
from sora.application.shared_project import (
    DEFAULT_PROJECT_ARTIFACT_REGISTRY,
    ProjectArtifactRegistry,
    normalize_actor,
    validate_contribution,
)
from sora.cognition.sources import SourceValidationError, validate_refs
from sora.health import HealthBoard
from sora.ports.clock import Clock, SystemClock
from sora.presence.life_day import insert_life_day_event_on

logger = logging.getLogger(__name__)

# Phases mirror the design's attempt state machine (§5). Only the terminal four
# may be written twice; a non-terminal phase is what the partial unique index in
# migration 0032 uses to guarantee a single live attempt.
TERMINAL_PHASES = frozenset({"succeeded", "failed", "cancelled", "interrupted"})
NON_TERMINAL_PHASES = frozenset({"queued", "reserved", "dispatched", "running"})

# R1 executes one purely local activity kind. Model-backed kinds (story,
# reading) are R2 and need budget accounting before they may dispatch.
LOCAL_CURATION_KIND = "memory_curation"

# How many attempts one step gets, counting the first one (so this is three
# tries, i.e. two retries). goals-life §17 criterion 5 asks a failed goal to
# "record a reason and adjust strategy"; before this existed, `retry` reissued
# the byte-identical request forever, because inputs are frozen by design and
# nothing bounded the count -- six attempts, one request digest, one reason
# code. That reads like persistence and is not: it is the same paid request
# again, with no new information.
#
# This is a CODE constant rather than a per-call parameter on purpose: a limit
# the caller supplies each time is not a limit. Three is chosen so a genuine
# transient fault (a dropped connection, a restarted process) still gets its
# retries while a deterministic one runs out. Work that is waiting on an
# external condition is NOT this case -- that is `waiting_on`, and it should
# not be answered by raising this number.
MAX_STEP_ATTEMPTS = 3

# The same reason twice in a row means the approach did not change, not that
# the world did. This gate is by NATURE where the count limit is by VOLUME,
# and it fires first: the deterministic failures most worth stopping -- wrong
# material, revoked consent, an incompatible adapter -- are exactly the ones
# that would otherwise be retried forever.
MAX_SAME_REASON_ATTEMPTS = 2

# Fallback reservation sizing for an executor that does not publish its own
# policy. Deliberately modest: an executor that cannot say what it will cost
# should not be handed a large allowance on a guess.
DEFAULT_STEP_INPUT_TOKENS = 2000
DEFAULT_STEP_OUTPUT_TOKENS = 800

# Checkpoints of interrupted work (B4 收尾, design: step-checkpoint-design-20261009).
# Written only on refusal/deadline paths, bounded per attempt, and never an
# artifact, a fact, or an automatic input to a retry. The cap keeps one paid-for
# draft from becoming an unbounded blob in the step ledger.
STEP_CHECKPOINT_MAX_CHARS = 8000
CHECKPOINT_KINDS = frozenset({"rejected_draft", "partial_output"})

# Reasons are a closed set so the UI can map them without parsing prose.
STEP_REASONS = frozenset(
    {
        "invalid_request",
        "idempotency_conflict",
        "revision_conflict",
        "source_invalidated",
        "consent_required",
        "privacy_locked",
        "budget_exhausted",
        # Nothing to work on (§9: she may pause rather than invent that she
        # read it). A refusal, not a fault, and a distinct one: "no material"
        # must not read as "the thing broke".
        "no_material",
        # A model was asked and returned nothing. A fault -- and deliberately
        # NOT the same reason as an executor that declared it produces nothing
        # (``no_output_expected`` below): resting is correct behaviour, an
        # empty answer from a paid call is not.
        "empty_draft",
        # The executor declared it produces no output and none arrived. That is
        # the step working as designed, so it routes like the other
        # "nothing was owed" refusals rather than to ``failed``.
        "no_output_expected",
        # Same request, already tried its budget of tries (§17 criterion 5).
        # Terminal on purpose: a caller told this is not retryable has to
        # change its approach, and the ledger says so rather than sitting in a
        # loop that looks like persistence.
        "retry_exhausted",
        "provider_unconfigured",
        "provider_failed",
        "foreground_preempted",
        "deadline_exceeded",
        "cancelled",
        "interrupted",
        "completed",
    }
)

# 服务层 dispatch 期限（Super-agent 借题「进度看门」的确定性一半）：项目
# 读取与非模型执行器没有内层期限，一个挂起的执行器会让 attempt 永远停在
# dispatched、预算永远占用。内层 ModelStepExecutor 自带 60s 单请求期限，
# 这个服务层上界必须高于任何合法的内部期限；到点按 deadline_exceeded
# 终止（与内层超时同一出口），预算按 unknown 结算。
STEP_DISPATCH_DEADLINE_S = 300.0

# Which terminal phase a refusal reason produces (design §5's trigger table).
# The distinction is load-bearing: `interrupted` means "the work may have been
# paid for but did not become a fact", which is a different promise from
# `failed` ("it did not work") and from `cancelled` ("the user said stop").
# Collapsing them would make a preempted paid call look like a bug.
PHASE_FOR_REASON: dict[str, str] = {
    "cancelled": "cancelled",
    "interrupted": "interrupted",
    "foreground_preempted": "interrupted",
    "privacy_locked": "cancelled",
    "consent_required": "cancelled",
    # Nothing to read is a constraint on the work, not a defect in it, and not a
    # new phase either: `phase` is a closed set the schema CHECKs and that the
    # live-attempt partial unique index depends on. A refused reading is the
    # same promise as `privacy_locked` -- "it was not attempted", so there is
    # nothing to retry and no bill to settle. §12 then reads it as `blocked`,
    # because that vocabulary lives on the outcome side, not here.
    "no_material": "cancelled",
    # Same promise, one step further: the executor SAID it produces nothing,
    # so an empty result is the step working rather than the step breaking.
    # `cancelled` reads as "nothing was owed", which is what this is; the
    # reason carries the rest. If a UI ever needs to tell "she rested" from
    # "the user said stop" this is the pair to separate -- with a new PHASE,
    # not with a longer reason.
    "no_output_expected": "cancelled",
}


class StepError(RuntimeError):
    """A refusal with a stable machine-readable code.

    Carrying the code on the exception (rather than formatting it into the
    message) is what lets the IPC layer map to ``retryable`` and the allowed
    follow-up actions without re-deriving the reason from text.
    """

    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


@dataclass(frozen=True, slots=True)
class AuthorityStamp:
    """The permissions a step was accepted under, re-checked before committing.

    Deliberately not constructible from the UI: ``capture`` reads the consent
    ledger and the project row inside Core, and ``matches`` is what the commit
    path compares against. A client that passes ``consent_id`` in a payload gets
    it ignored, because a payload is not an authority (design §4.3).
    """

    maintenance_consent_id: str | None
    runtime_instance_id: str
    expected_project_revision: int
    # Which preemption epoch this step was dispatched in. Bumped by the
    # coordinator whenever the user takes the floor, the vault seals, or
    # consent is revoked. It is compared at commit time, which is what makes
    # "the user spoke while she was writing" an actual refusal rather than a
    # race that usually resolves the wrong way (design §4.3, §6.2).
    cancellation_generation: int = 0

    def to_json(self) -> str:
        return json.dumps(
            {
                "maintenance_consent_id": self.maintenance_consent_id,
                "runtime_instance_id": self.runtime_instance_id,
                "expected_project_revision": self.expected_project_revision,
                "cancellation_generation": self.cancellation_generation,
            },
            ensure_ascii=False,
            sort_keys=True,
        )

    @classmethod
    def from_json(cls, raw: str | None) -> AuthorityStamp | None:
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return None
        if not isinstance(data, dict):
            return None
        return cls(
            maintenance_consent_id=data.get("maintenance_consent_id"),
            runtime_instance_id=str(data.get("runtime_instance_id", "")),
            expected_project_revision=int(data.get("expected_project_revision", -1)),
            # Older stamps predate the field; "-1" guarantees they never match a
            # live generation, so a step accepted before a restart is refused
            # rather than quietly treated as current.
            cancellation_generation=int(data.get("cancellation_generation", -1)),
        )


@dataclass(frozen=True, slots=True)
class StepCheckpoint:
    """Partial output kept from an attempt that will not become a fact.

    Attached data on a terminal attempt, never a state: no new phase, no
    revival path, and no automatic consumption by a retry (design:
    step-checkpoint-design-20261009 [S2]). The read face redacts the content
    when the step's declared sources are no longer live.
    """

    kind: str
    content: str
    truncated: bool
    at: str


def _make_checkpoint(kind: str, content: Any, *, now: str) -> StepCheckpoint | None:
    """Bound partial text into a checkpoint; fail closed to None when there is none."""

    if kind not in CHECKPOINT_KINDS or not isinstance(content, str):
        return None
    stripped = content.strip()
    if not stripped:
        return None
    return StepCheckpoint(
        kind=kind,
        content=stripped[:STEP_CHECKPOINT_MAX_CHARS],
        truncated=len(stripped) > STEP_CHECKPOINT_MAX_CHARS,
        at=now,
    )


async def _modes_for_step(
    conn,
    *,
    activity_kind: str,
    project_id: str,
    produces_nothing: bool = False,
) -> dict[str, str | None]:
    """§6's two axes for one step, read together.

    ``mode`` is the most specific of three facts (executor declares no output /
    joint project / how the work is done), ``cost`` is always the how-axis.
    Both are resolved here so a caller gets them together and cannot
    accidentally publish one without the other.

    ``produces_nothing`` comes from the caller's own executor registry: it is a
    property of the code that would run, not of the row, so it cannot be read
    from the database.
    """
    owner: str | None = None
    try:
        row = (
            await conn.execute(
                text("SELECT owner FROM shared_projects WHERE project_id = :pid"),
                {"pid": project_id},
            )
        ).first()
        owner = str(row[0]) if row is not None else None
    except Exception:  # noqa: BLE001 - an unreadable project must not fail a read
        logger.warning("activity mode: project owner read failed", exc_info=True)
    try:
        return {
            "mode": mode_for(
                activity_kind,
                project_owner=owner,
                produces_nothing=produces_nothing,
            ),
            "cost": mode_for_activity(activity_kind),
        }
    except UnknownActivityModeError:
        return {"mode": None, "cost": None}


@dataclass(frozen=True, slots=True)
class StepSnapshot:
    """Everything a caller may learn about one step.

    Deliberately excludes the authority stamp and any provider detail: the stamp
    is a runtime guard, not something a UI should hold (design §9).
    """

    step_id: str
    project_id: str
    activity_kind: str
    trigger: str
    phase: str
    reason_code: str | None
    attempt_id: str | None
    attempt_no: int
    completed_artifact_id: str | None
    project_revision: int | None
    created_at: str
    ended_at: str | None
    cancelled: bool
    # Attempt-scoped partial output when the work was interrupted; None when
    # nothing was produced. Shape: {"kind", "content", "truncated", "at"} or
    # {"kind", "redacted": "source_invalidated"} when its sources were forgotten.
    checkpoint: dict[str, Any] | None = None
    # §6's two axes, resolved when the snapshot was built (the project owner
    # is a read, and ``to_dict`` must stay sync). ``mode`` answers who took
    # part -- ``shared`` when the step ran on a joint project; ``cost``
    # answers how the work was done. Both None when the kind is unregistered.
    mode: str | None = None
    cost: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "step_id": self.step_id,
            "project_id": self.project_id,
            "activity_kind": self.activity_kind,
            # §6, both axes: who took part, and how the work was done. Derived
            # from the project owner and the executor rather than stored, so a
            # row cannot claim a mode the code stopped having.
            "mode": self.mode,
            "cost": self.cost,
            "trigger": self.trigger,
            "phase": self.phase,
            "reason_code": self.reason_code,
            "attempt_id": self.attempt_id,
            "attempt_no": self.attempt_no,
            "completed_artifact_id": self.completed_artifact_id,
            "project_revision": self.project_revision,
            "created_at": self.created_at,
            "ended_at": self.ended_at,
            "cancelled": self.cancelled,
            "checkpoint": self.checkpoint,
        }


@dataclass(frozen=True, slots=True)
class StepCommand:
    """A validated request to run one step. Built by :meth:`StepService.normalize`."""

    project_id: str
    activity_kind: str
    actor: str
    trigger: str
    idempotency_key: str
    expected_project_revision: int
    input_refs: tuple[dict[str, Any], ...] = ()
    # Which proposal (if any) this step came from. Deliberately NOT part of the
    # digest: provenance is not an input, so re-running the same work under a
    # later proposal must not look like a different request. It is what lets
    # "why did she do this?" be answered from the step row itself.
    proposal_id: str | None = None

    def digest(self) -> str:
        """Fingerprint of the *normalized* request.

        Local comparison only. Deliberately derived from the declared baseline
        (kind, project, revision, source ids) and never from the payload text, so
        no user content and no secret can leak into a key we might log (design
        §4.1).
        """

        payload = json.dumps(
            {
                "project_id": self.project_id,
                "activity_kind": self.activity_kind,
                "expected_project_revision": self.expected_project_revision,
                "input_refs": [
                    {"source_id": str(ref.get("source_id", "")), "revision": ref.get("revision")}
                    for ref in self.input_refs
                ],
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


class ActivityStepExecutor(Protocol):
    """Produces a draft for a step. R1's only implementation is purely local."""

    kind: str

    async def run(self, *, command: StepCommand, project: dict[str, Any]) -> str: ...

    def produces_nothing(self) -> bool:
        """True when an empty result is this executor working, not breaking.

        Declared rather than inferred, because the alternative -- guessing
        from the empty string -- makes "she rested and produced nothing"
        indistinguishable from "the model returned nothing", and only one of
        those is a fault (§6's `virtual`, §12's outcome classes).

        Default False keeps every existing executor on the old path, where an
        empty draft is a real failure.
        """
        return False


class LocalCurationExecutor:
    """R1's executor: reorganize what the project already holds, locally.

    This is deliberately the *boring* activity kind. It reads the project's
    existing contributions, open questions and decisions and writes one summary
    contribution. It cannot invent content, needs no Provider, and gives R1 a
    real artifact to commit — which is exactly what the transaction and
    idempotency rules need to be tested against. The honest limit is recorded in
    the slice spec: a summary is not reading, and a step that summarizes is not
    evidence that anything was understood.
    """

    kind = LOCAL_CURATION_KIND

    # Declared on the class, not left to the Protocol's default: a Protocol
    # body only binds implementations that inherit from it, and this one does
    # not. Without the explicit False, `getattr` in the empty-draft path was
    # the only thing standing between a missing attribute and an
    # AttributeError -- and a default that only exists in a protocol is a
    # default that can silently stop applying.
    def produces_nothing(self) -> bool:
        """This executor always writes one summary contribution."""
        return False

    def __init__(self, *, max_items: int = 5) -> None:
        self._max_items = max(1, int(max_items))

    async def run(self, *, command: StepCommand, project: dict[str, Any]) -> str:
        contributions = project.get("contributions") or []
        questions = [
            q for q in (project.get("questions") or []) if q.get("status") == "open"
        ]
        decisions = project.get("decisions") or []

        lines = [f"整理「{project.get('title', '未命名项目')}」的当前进展："]
        if contributions:
            recent = contributions[-self._max_items :]
            lines.append(f"- 已有 {len(contributions)} 条贡献，最近 {len(recent)} 条：")
            lines.extend(
                f"  - v{item.get('version', '?')} {str(item.get('text', ''))[:60]}"
                for item in recent
            )
        else:
            lines.append("- 还没有任何贡献，这一步只建立了一条起点记录。")
        if questions:
            lines.append(f"- 待解问题 {len(questions)} 个：" + "；".join(
                str(q.get("question", ""))[:40] for q in questions[:self._max_items]
            ))
        if decisions:
            lines.append(f"- 已有决定 {len(decisions)} 条，最近：" + "；".join(
                str(d.get("selected_option", ""))[:30] for d in decisions[-self._max_items :]
            ))
        # Say what this step is, so a reader can tell a local reorganization from
        # something she read or wrote.
        lines.append("- 本次为本地整理：只汇总项目内已有内容，未生成新的创作。")
        return "\n".join(lines)


class StepCoordinator:
    """Orders dispatch against invalidation, and nothing else (design §6.2).

    The coordinator is deliberately dumb: it holds a cancellation epoch and a
    closing gate, and hands out a short critical section so a dispatch and an
    invalidation cannot interleave. It does **not** own personality state, it is
    not a second fact store, and it never waits on the network -- the design is
    explicit that cancellation is best-effort and that the commit-time check must
    stand on its own even if cancellation never lands.

    Every entry that can withdraw permission goes through :meth:`invalidate`:
    a user turn, a vault seal, a consent revoke, an autonomy-config change.
    A gate that only some callers respect is not a gate.
    """

    def __init__(self) -> None:
        self._generation = 0
        self._closing = False
        self._gate = asyncio.Lock()
        self._last_reason: str | None = None

    @property
    def generation(self) -> int:
        return self._generation

    @property
    def closing(self) -> bool:
        return self._closing

    @property
    def last_reason(self) -> str | None:
        """Why the epoch last moved. For logs and UI copy, not for decisions."""

        return self._last_reason

    def gate(self) -> asyncio.Lock:
        """The short critical section: dispatch and invalidation serialize here.

        Callers must not hold it across a network wait. Its only job is to make
        "read generation, then dispatch" atomic against "bump generation".
        """

        return self._gate

    async def invalidate(self, *, reason: str, close: bool = False) -> int:
        """Withdraw permission to dispatch and to commit. Returns the new epoch.

        ``close`` is the vault-seal case: once set, no new dispatch is accepted
        even if the generation happens to match, because the keys are going away.
        """

        async with self._gate:
            if close:
                self._closing = True
            self._generation += 1
            self._last_reason = reason
            return self._generation

    def permits(self, stamp: AuthorityStamp) -> bool:
        """Whether a stamp taken at dispatch is still current at commit time."""

        if self._closing:
            return False
        return stamp.cancellation_generation == self._generation


class ActivityStepService:
    """Accept, execute and query one step. All authority checks live here."""

    def __init__(
        self,
        engine: AsyncEngine,
        *,
        activity: ActivityStore,
        clock: Clock | None = None,
        runtime_instance_id: str | None = None,
        artifact_registry: ProjectArtifactRegistry = DEFAULT_PROJECT_ARTIFACT_REGISTRY,
        executor: ActivityStepExecutor | None = None,
        budget: ActivityBudgetStore | None = None,
        budget_limits: BudgetLimits | None = None,
        coordinator: StepCoordinator | None = None,
        emit: Any | None = None,
        health: HealthBoard | None = None,
        dispatch_deadline_s: float = STEP_DISPATCH_DEADLINE_S,
    ) -> None:
        self._engine = engine
        self._activity = activity
        self._clock = clock or SystemClock()
        # A fresh id per Core start: an attempt stamped by a previous process can
        # never be resumed by this one (design §4.3).
        self._runtime_instance_id = runtime_instance_id or str(uuid.uuid4())
        self._registry = artifact_registry
        # Budget is optional because the local executor genuinely costs nothing;
        # attaching it is what turns the same service into the paid path.
        self._budget = budget
        self._budget_limits_value = budget_limits
        # Optional so tests can exercise the runtime without a coordinator; in
        # the real assembly it is always present, and its absence must never be
        # read as "permission granted" -- :meth:`_stamp_permitted` treats a
        # missing coordinator as "no invalidation source", which is only sound
        # because a production process always constructs one.
        self._coordinator = coordinator
        # Optional broadcast hook. Needed because the common case has no client
        # waiting: a step started by the heartbeat finishes on its own schedule,
        # and without this the shell simply never learns she did something.
        self._emit = emit
        # Unset by default: `_announce` reaches this on every terminal state, and a
        # service built without a listener (tests, the local-only assembly) must
        # report "nobody asked to be told" rather than raise AttributeError.
        self._success_observer = None
        # 健康看板（进度看门）：步骤成败上报，拒绝路径不上报（拒绝是设计内
        # 的暂停，部件没有坏）。诊断面由此区分「安静的步骤」与「连续失败的
        # 步骤」。
        self._health = health
        # 服务层 dispatch 期限；0 或负值显式关闭（测试用）。
        self._dispatch_deadline_s = dispatch_deadline_s
        self._executors: dict[str, ActivityStepExecutor] = {
            LOCAL_CURATION_KIND: executor or LocalCurationExecutor()
        }

    def _now_iso(self) -> str:
        return self._clock.now().isoformat()

    @property
    def budget_limits(self) -> BudgetLimits | None:
        """The ceilings attempts are currently reserved against.

        Exposed so the runtime write entrance can *replace* the object the
        moment a decision lands, and so a test can pin that the service took the
        new value -- reading limits through a stale capture would answer
        configure commands with a policy nothing is using.
        """

        return self._budget_limits_value

    def update_budget_limits(self, limits: BudgetLimits) -> None:
        """Swap in new ceilings. Semantics: no new reservations beyond the cap.

        This deliberately does not touch rows already in the ledger. Held
        ``reserved``/``unknown`` reservations keep their encumbrance and the
        next ``reserve`` is measured against the new cap, so lowering the budget
        below current holdings refuses the next step rather than pretending the
        spend that already happened came back.
        """

        self._budget_limits_value = limits

    def register_executor(self, executor: ActivityStepExecutor) -> None:
        self._executors[executor.kind] = executor

    def available_kinds(self) -> tuple[str, ...]:
        """Which activity kinds can actually be run right now.

        The autonomy layer picks from this rather than from a configured
        preference, because a kind with no executor is not a choice -- with no
        Provider configured only the local kind exists, and that is the honest
        ceiling on what she can do without a model.
        """

        return tuple(sorted(self._executors))

    async def list_recent(
        self,
        *,
        since: str | None = None,
        since_row_id: int | None = None,
        project_id: str | None = None,
        limit: int = 50,
        latest: int | None = None,
    ) -> dict[str, Any]:
        """What finished since the client last looked. The reconnect path.

        This is the *recovery* half of the reconnect contract; the *detection*
        half is the broadcast seq on the envelope. They answer different
        questions and a client needs both:

        - ``seq`` says "something happened and I did not see it" (a gap).
        - this query says "here is what it was".

        The gap is detectable but deliberately not enumerable from the seq: the
        seq counts every broadcast, while this returns one kind of event, so
        there is no arithmetic that turns one into the other. A client that sees
        a gap calls this; a client that sees a matching boot_id and a continuous
        seq does not.

        A window that was disconnected misses `project.step.state` broadcasts,
        and design §9 requires a reconnection semantic rather than "you missed
        some". This is that semantic, and it is a **query, not an event log**:
        SQLite is the single source of truth, so the answer is re-read from the
        authoritative rows instead of from a second copy that could disagree.

        The cursor is ``(ended_at, rowid)``, and both halves are load-bearing.
        Two attempts that finish inside one clock tick share an ``ended_at``, so
        a timestamp-only cursor drops the second one silently. The tiebreaker
        cannot be ``step_id``: those are random UUIDs, so a newly inserted row
        would sort *before* an existing one with the same timestamp and be
        skipped. ``rowid`` is SQLite's insertion sequence -- monotonic, already
        there, and not a second copy of anything.

        Ordering is oldest-first, so paging forward walks forward in time: the
        watermark is the **last** row of the page, and the next call asks for
        everything strictly after it. (Newest-first would be the intuitive
        choice for a feed and the wrong one here — a client that reconnects
        wants what it *missed*, which is newer than its watermark, and a
        descending cursor has to walk the whole history backwards to reach it.)

        ``has_more`` is explicit for the same honesty reason: a silent truncation
        leaves a client believing it is up to date when it is not.

        ``latest`` is a *display* read, not a cursor: it returns the N most
        recent terminal steps newest-first with ``has_more=False`` and no
        watermark. It exists because "what did she do most recently" (a recent-
        activity card) is a different question from "what did I miss" (catch-up)
        -- answering the first by walking the catch-up cursor from the beginning
        would read the whole history to show three rows. The two modes must not
        be mixed: a watermark from a ``latest`` read is meaningless.
        """

        if latest is not None:
            capped_latest = max(1, min(int(latest), 200))
            latest_params: dict[str, Any] = {"lim": capped_latest}
            latest_where = ["a.ended_at IS NOT NULL"]
            if project_id:
                latest_where.append("s.project_id = :pid")
                latest_params["pid"] = project_id
            snapshots: list[StepSnapshot] = []
            async with self._engine.connect() as conn:
                rows = (
                    await conn.execute(
                        text(
                            f"""
                            SELECT s.step_id, s.project_id, a.ended_at
                            FROM activity_steps AS s
                            JOIN activity_attempts AS a ON a.step_id = s.step_id
                            WHERE {' AND '.join(latest_where)}
                            ORDER BY a.ended_at DESC, a.rowid DESC
                            LIMIT :lim
                            """
                        ),
                        latest_params,
                    )
                ).all()
                for step_id, pid, _ended in rows:
                    snapshot = await self._get_on(conn, str(pid), str(step_id))
                    if snapshot is not None:
                        snapshots.append(snapshot)
            return {
                # Newest first: a display feed reads newest-first, which the
                # catch-up mode deliberately does not.
                "steps": [s.to_dict() for s in snapshots],
                "has_more": False,
                "watermark": None,
            }

        capped = max(1, min(int(limit), 200))
        params: dict[str, Any] = {"lim": capped + 1}
        where = ["a.ended_at IS NOT NULL"]
        if since and since_row_id is not None:
            where.append("(a.ended_at > :since OR (a.ended_at = :since AND a.rowid > :since_rid))")
            params["since"] = since
            params["since_rid"] = int(since_row_id)
        elif since:
            # No row id yet (a client that only kept the timestamp): fall back to
            # strict inequality, which cannot silently drop a tie but may
            # re-serve one. Re-serving is recoverable; dropping is not.
            where.append("a.ended_at > :since")
            params["since"] = since
        if project_id:
            where.append("s.project_id = :pid")
            params["pid"] = project_id
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        f"""
                        SELECT s.step_id, s.project_id, a.ended_at, a.rowid
                        FROM activity_steps AS s
                        JOIN activity_attempts AS a ON a.step_id = s.step_id
                        WHERE {' AND '.join(where)}
                        ORDER BY a.ended_at ASC, a.rowid ASC
                        LIMIT :lim
                        """
                    ),
                    params,
                )
            ).all()
        # One extra row was requested purely to learn whether more exist, so a
        # truncated page is visible to the client instead of silent.
        has_more = len(rows) > capped
        page = rows[:capped]
        if not page:
            return {
                "steps": [],
                "has_more": False,
                "watermark": {"ended_at": since, "row_id": since_row_id},
            }
        snapshots: list[StepSnapshot] = []
        async with self._engine.connect() as conn:
            for _step_id, pid, _ended, _rid in page:
                snapshot = await self._get_on(conn, str(pid), str(_step_id))
                if snapshot is not None:
                    snapshots.append(snapshot)
        oldest = page[-1]
        return {
            "steps": [s.to_dict() for s in snapshots],
            "has_more": has_more,
            "watermark": {"ended_at": str(oldest[2]), "row_id": int(oldest[3])},
        }

    def set_emitter(self, emit: Any | None) -> None:
        """Attach the broadcaster once the owning context exists.

        Split from the constructor because the context is what *is* the
        broadcaster, so the two cannot be built in one expression.
        """

        self._emit = emit

    def set_success_observer(self, observer: Any | None) -> None:
        """Attach a post-commit observer for succeeded steps (C3.2).

        The observer receives the terminal snapshot after the artifact and
        revision are durable — it is where "she finished real work" becomes a
        *candidate* reflection. It never runs for a failed, cancelled or
        interrupted step: a step that did not produce a fact must not produce
        an observation of one. It is also best-effort by contract — see
        :meth:`_observe_success` for why a broken observer must not fail a
        step that already succeeded.
        """

        self._success_observer = observer

    async def _observe_success(self, snapshot: StepSnapshot) -> None:
        if self._success_observer is None or snapshot.phase != "succeeded":
            return
        try:
            await self._success_observer(snapshot)
        except Exception:  # noqa: BLE001 - a broken observer must not fail a fact
            logger.warning(
                "step success observer failed", extra={"step_id": snapshot.step_id}
            )

    async def publish(self, snapshot: StepSnapshot) -> None:
        """Broadcast a step's state to every connected window.

        Only terminal states are published. A `queued`/`dispatched` push would
        be noise for the common case (a heartbeat step nobody asked about), and
        the interesting moment is "she finished something" or "she was stopped".

        The attempt's ``state_seq`` rides along so a client can detect that it
        missed an event and re-query -- this is deliberately *not* a
        backfill/replay log, and pretending otherwise would let a client believe
        it had seen everything.

        Never raises: a step's truth does not depend on a listener working.
        """

        if self._emit is None:
            return
        if snapshot.phase not in TERMINAL_PHASES:
            return
        try:
            await self._emit(
                "project.step.state",
                {"step": snapshot.to_dict(), "terminal": True},
            )
        except Exception:  # noqa: BLE001 - a broken listener must not fail the step
            logger.warning(
                "step state broadcast failed",
                extra={"step_id": snapshot.step_id},
                exc_info=True,
            )
            return

    async def _announce(self, snapshot: StepSnapshot) -> None:
        """把一个已经定下来的终态经由每一个出口报告出去。

        广播与反思候选是同一个事实的两个消费者。让所有终态路径都经过这里是保持这一对
        不腐坏的关键：三个调用点原先各自直接调 ``publish``，新增一个出口时会在其中
        一处接上、在另外两处静默缺席。

        候选先写，这一点是有意的：对广播做出反应的窗口（复查队列看到候选就会重读）
        必须读到与这条消息一致的状态。先发布曾让那次读发生在候选存在之前，实测下来
        队列在下一个步事件之前一直是空的。
        """

        await self._observe_success(snapshot)
        await self.publish(snapshot)

    # --- normalization -----------------------------------------------------

    def normalize(
        self,
        *,
        project_id: str,
        activity_kind: str,
        actor: str = "user",
        trigger: str = "manual",
        idempotency_key: str,
        expected_project_revision: int,
        input_refs: list[dict[str, Any]] | None = None,
        proposal_id: str | None = None,
    ) -> StepCommand:
        """Validate a request without touching the database.

        Type and shape errors are rejected here so a bad request never reaches
        the point where it could be recorded as an attempt.
        """

        pid = project_id.strip()
        if not pid:
            raise StepError("invalid_request", "project_id required")
        kind = activity_kind.strip()
        if kind not in self._executors:
            raise StepError("invalid_request", f"unknown activity kind: {kind}")
        key = idempotency_key.strip()
        if not key:
            raise StepError("invalid_request", "idempotency_key required")
        if len(key) > 200:
            raise StepError("invalid_request", "idempotency_key too long")
        if isinstance(expected_project_revision, bool) or not isinstance(
            expected_project_revision, int
        ):
            raise StepError("invalid_request", "expected_project_revision must be an integer")
        if expected_project_revision < 0:
            raise StepError("invalid_request", "expected_project_revision must be >= 0")
        try:
            normalized_actor = normalize_actor(actor)
        except ValueError as exc:
            raise StepError("invalid_request", str(exc)) from exc
        refs: list[dict[str, Any]] = []
        for ref in input_refs or []:
            if not isinstance(ref, dict) or not str(ref.get("source_id", "")).strip():
                raise StepError("invalid_request", "input_refs need a source_id")
            refs.append(
                {"source_id": str(ref["source_id"]).strip(), "revision": ref.get("revision")}
            )
        if normalized_actor == "companion" and not refs:
            # ``validate_contribution`` refuses a companion completion without
            # evidence. Catching it here rather than at commit time means the
            # caller learns it before any step or attempt row exists, and gets
            # the specific reason instead of a generic invalid_request.
            raise StepError(
                "source_invalidated", "companion step requires a source evidence reference"
            )
        return StepCommand(
            project_id=pid,
            activity_kind=kind,
            actor=normalized_actor,
            trigger=trigger.strip() or "manual",
            idempotency_key=key,
            expected_project_revision=expected_project_revision,
            input_refs=tuple(refs),
            # Provenance travels with the command, so "why did she do this?" is
            # answerable from the step row whichever entry point was used.
            proposal_id=(str(proposal_id).strip() or None) if proposal_id else None,
        )

    # --- authority ---------------------------------------------------------

    async def _current_consent_id(self, conn) -> str | None:  # type: ignore[no-untyped-def]
        """The latest consent decision id, resolved by insertion order.

        Read separately from :meth:`_capture_authority` because the before-commit
        re-check needs to distinguish "consent changed" from "the project moved
        on". Folding both into one call made a revoke-then-regrant report the
        pre-work reason and hide the real one.
        """

        row = (
            await conn.execute(
                text(
                    "SELECT consent_id FROM companion_project_consents "
                    "ORDER BY rowid DESC LIMIT 1"
                )
            )
        ).first()
        return str(row[0]) if row is not None and row[0] is not None else None

    async def _capture_authority(self, conn, command: StepCommand) -> AuthorityStamp:  # type: ignore[no-untyped-def]
        """Read the current consent decision and project row inside Core.

        The consent id is whatever the ledger's latest row says at this instant.
        A later revoke produces a different id, which is what makes the
        before-commit re-check fail (INV-03).
        """

        row = (
            await conn.execute(
                text(
                    """
                    SELECT p.owner, p.status, p.state_revision,
                           (SELECT consent_id FROM companion_project_consents
                             ORDER BY rowid DESC LIMIT 1) AS consent_id,
                           (SELECT action FROM companion_project_consents
                             ORDER BY rowid DESC LIMIT 1) AS consent_action
                    FROM shared_projects p
                    WHERE p.project_id = :id
                    """
                ),
                {"id": command.project_id},
            )
        ).first()
        if row is None:
            raise StepError("invalid_request", "project not found")
        owner, status, revision, consent_id, consent_action = row
        if status != "active":
            raise StepError("invalid_request", f"project not active: {status}")
        # A companion step on a companion project needs live consent; a user step
        # is the principal managing their own work and is never gated.
        if owner == "companion" and command.actor == "companion" and consent_action != "grant":
            raise StepError("consent_required", "companion step requires active consent")
        if int(revision) != command.expected_project_revision:
            raise StepError(
                "revision_conflict",
                f"expected project revision {command.expected_project_revision}, found {revision}",
                retryable=True,
            )
        return AuthorityStamp(
            maintenance_consent_id=str(consent_id) if consent_id else None,
            runtime_instance_id=self._runtime_instance_id,
            expected_project_revision=int(revision),
            cancellation_generation=(
                self._coordinator.generation if self._coordinator is not None else 0
            ),
        )

    def _stamp_permitted(self, stamp: AuthorityStamp) -> bool:
        """Whether a stamp taken at dispatch is still current.

        Checked at both dispatch and commit. With no coordinator there is no
        invalidation source to consult, so the only other two guards
        (runtime instance and consent id) still apply -- that path exists for
        tests, and the production assembly always supplies a coordinator.
        """

        if self._coordinator is None:
            return True
        return self._coordinator.permits(stamp)

    # --- accept ------------------------------------------------------------

    def _declared_sources(self, command: StepCommand) -> list[str]:
        """The step's cited sources as typed refs, for the existence checks.

        Every input ref is an evidence id: that is what `validate_contribution`
        treats it as when it decides whether a companion completion may land, and
        what `_commit_success` writes into the artifact's source column.
        """

        return [
            f"evidence:{str(ref['source_id']).strip()}"
            for ref in command.input_refs
            if str(ref.get("source_id", "")).strip()
        ]

    async def _require_live_sources(self, command: StepCommand, conn: Any = None) -> None:
        """Refuse a step whose declared source does not exist or was forgotten.

        Raises :class:`StepError` with ``source_invalidated`` -- the same code the
        normalization gate already uses for "no source at all", so the shell has
        one condition to handle rather than two that mean the same thing.
        """

        refs = self._declared_sources(command)
        if not refs:
            return
        if conn is not None:
            await self._check_refs(conn, refs)
            return
        async with self._engine.connect() as own:
            await self._check_refs(own, refs)

    @staticmethod
    async def _check_refs(conn: Any, refs: list[str]) -> None:
        try:
            await validate_refs(conn, refs)
        except SourceValidationError as exc:
            raise StepError("source_invalidated", str(exc)) from exc

    async def execute(self, command: StepCommand) -> StepSnapshot:
        """Run one step to a terminal state and return its snapshot.

        Idempotent by ``command``: a replay of the same key and digest returns the
        original result and performs no second execution. A key reused with a
        different digest is refused rather than silently overwriting.
        """

        digest = command.digest()
        existing = await self._find_by_key(command)
        if existing is not None:
            if existing["request_digest"] != digest:
                raise StepError(
                    "idempotency_conflict",
                    "idempotency_key was already used with different inputs",
                )
            # Same key, same inputs: report the truth, do not run again. If the
            # first run is still queued (e.g. the process died before dispatch)
            # the recovery pass is what advances it, not a second execution.
            return await self.get(command.project_id, existing["step_id"])

        step_id = str(uuid.uuid4())
        now = self._now_iso()
        attempt_id = str(uuid.uuid4())

        # Step and first attempt land in one transaction: there is no window in
        # which a step exists without an attempt to run (design §6.1).
        async with self._engine.begin() as conn:
            await conn.execute(text("BEGIN IMMEDIATE"))
            duplicate = (
                await conn.execute(
                    text(
                        "SELECT step_id, request_digest FROM activity_steps "
                        "WHERE project_id = :pid AND actor = :actor AND idempotency_key = :key"
                    ),
                    {
                        "pid": command.project_id,
                        "actor": command.actor,
                        "key": command.idempotency_key,
                    },
                )
            ).first()
            if duplicate is not None:
                if str(duplicate[1]) != digest:
                    raise StepError(
                        "idempotency_conflict",
                        "idempotency_key was already used with different inputs",
                    )
                # 并发里的同一个请求：另一条已经落库。要读回**那一条**——用刚生成、
                # 从未插入的 step_id 去读，只会得到「step not found」，让一个其实
                # 已经成功的请求报成失败。
                return await self.get(command.project_id, str(duplicate[0]), conn=conn)
            authority = await self._capture_authority(conn, command)
            # Then the cited source must exist and must not be forgotten.
            # `normalize` only checked that the field is non-empty, so without
            # this a step could be dispatched -- and paid for -- on a string that
            # names no evidence at all, and the artifact it wrote would become
            # the "evidence" a later reflection cites: two layers of claim
            # resting on nothing (audit F-4). It sits after `_capture_authority`
            # so a revoked consent is still reported as consent, and inside this
            # transaction so a refusal leaves no step or attempt behind.
            await self._require_live_sources(command, conn)
            await conn.execute(
                text(
                    """
                    INSERT INTO activity_steps
                        (step_id, project_id, owner, actor, activity_kind, trigger,
                         idempotency_key, request_digest, expected_project_revision,
                         input_refs_json, proposal_id, created_at)
                    VALUES (:sid, :pid, :owner, :actor, :kind, :trigger,
                            :key, :digest, :revision, :refs, :proposal, :ts)
                    """
                ),
                {
                    "sid": step_id,
                    "pid": command.project_id,
                    "owner": await self._owner_of(conn, command.project_id),
                    "actor": command.actor,
                    "kind": command.activity_kind,
                    "trigger": command.trigger,
                    "key": command.idempotency_key,
                    "digest": digest,
                    "revision": command.expected_project_revision,
                    "refs": json.dumps(list(command.input_refs), ensure_ascii=False),
                    "proposal": command.proposal_id,
                    "ts": now,
                },
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO activity_attempts
                        (attempt_id, step_id, attempt_no, phase, authority_stamp,
                         runtime_instance_id, expected_project_revision,
                         state_seq, created_at)
                    VALUES (:aid, :sid, 1, 'queued', :stamp, :rid, :revision, 1, :ts)
                    """
                ),
                {
                    "aid": attempt_id,
                    "sid": step_id,
                    "stamp": authority.to_json(),
                    "rid": self._runtime_instance_id,
                    "revision": command.expected_project_revision,
                    "ts": now,
                },
            )
        snapshot = await self._run_attempt(attempt_id)
        await self._announce(snapshot)
        return snapshot

    async def reclaim_interrupted_attempts(self) -> int:
        """At boot: the attempts a previous process left running are over.

        A process that dies mid-step leaves its attempt in 'running' for good.
        The retry path only accepts 'failed' or 'interrupted', and the
        live-attempt index says a step has at most one live attempt -- so
        without this the step could never be retried, and it would sit in her
        "what she is busy with" card for good.

        It is marked 'interrupted', never 'succeeded': a step that was cut
        short produced no result, and claiming it did would be fabricating
        progress (temporal-rituals §5: 不补造进度 -- mark it paused, do not
        invent progress).

        The budget those attempts held is released with them: a hold nobody
        can clear is a hold that keeps encumbering the budget forever.
        """
        async with self._engine.begin() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT attempt_id FROM activity_attempts "
                        "WHERE phase IN ('queued', 'reserved', 'dispatched', 'running') "
                        "AND runtime_instance_id <> :rid"
                    ),
                    {"rid": self._runtime_instance_id},
                )
            ).all()
            if not rows:
                return 0
            await conn.execute(
                text(
                    "UPDATE activity_attempts SET phase = 'interrupted', "
                    "reason_code = COALESCE(reason_code, 'runtime gone'), "
                    "ended_at = :ts "
                    "WHERE phase IN ('queued', 'reserved', 'dispatched', 'running') "
                    "AND runtime_instance_id <> :rid"
                ),
                {"ts": self._clock.now().isoformat(), "rid": self._runtime_instance_id},
            )
            # 已派发过的可能已经花掉了：把那笔占用标成 unknown，不要释放——释放等于
            # 把可能已经花掉的预算算成没花（与 recover_interrupted 同一条规则）。
            await conn.execute(
                text(
                    "UPDATE activity_budget_entries SET accounting_state = 'unknown' "
                    "WHERE accounting_state = 'reserved' AND attempt_id IN ("
                    "  SELECT attempt_id FROM activity_attempts"
                    "  WHERE runtime_instance_id <> :rid)"
                ),
                {"rid": self._runtime_instance_id},
            )
        return len(rows)

    async def _owner_of(self, conn, project_id: str) -> str:  # type: ignore[no-untyped-def]
        row = (
            await conn.execute(
                text("SELECT owner FROM shared_projects WHERE project_id = :id"),
                {"id": project_id},
            )
        ).first()
        return str(row[0]) if row is not None else "shared"

    async def _find_by_key(
        self, command: StepCommand
    ) -> dict[str, Any] | None:  # type: ignore[no-untyped-def]
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT step_id, request_digest FROM activity_steps "
                        "WHERE project_id = :pid AND actor = :actor AND idempotency_key = :key"
                    ),
                    {
                        "pid": command.project_id,
                        "actor": command.actor,
                        "key": command.idempotency_key,
                    },
                )
            ).mappings().first()
        return dict(row) if row is not None else None

    # --- execute one attempt ---------------------------------------------

    async def _run_attempt(self, attempt_id: str) -> StepSnapshot:
        """Dispatch, produce a draft outside any transaction, then commit.

        The ordering is the design's §6.1 and each boundary earns its place:

        1. mark dispatched in a transaction, so a crash after this point is a
           conservative "unknown", never a silent no-op;
        2. run the executor with no transaction held — a slow or failing
           executor must not pin the SQLite writer;
        3. re-verify authority, revision, cancellation and the step's success
           pointer inside the writing transaction, and only then write the
           artifact, the revision, the budget settlement and the success pointer
           together.
        """

        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT a.step_id, a.attempt_no, a.phase, a.authority_stamp,
                               a.runtime_instance_id, a.expected_project_revision,
                               s.project_id, s.activity_kind, s.actor, s.trigger,
                               s.completed_artifact_id, s.cancelled_at, s.input_refs_json
                        FROM activity_attempts a
                        JOIN activity_steps s ON s.step_id = a.step_id
                        WHERE a.attempt_id = :aid
                        """
                    ),
                    {"aid": attempt_id},
                )
            ).mappings().first()
        if row is None:
            raise StepError("invalid_request", "attempt not found")
        step_id = str(row["step_id"])
        if row["completed_artifact_id"] is not None:
            # Already succeeded: report the committed truth, generate nothing.
            return await self.get(str(row["project_id"]), step_id)
        if row["cancelled_at"] is not None:
            return await self.get(str(row["project_id"]), step_id)
        if row["runtime_instance_id"] != self._runtime_instance_id:
            raise StepError("interrupted", "attempt belongs to another Core instance")

        # The step row, not the in-memory command, is the source of truth for the
        # baseline: an attempt may be resumed by a later process, and rebuilding
        # the command from anything else would silently drop the source
        # references that a companion completion requires as proof.
        try:
            refs = tuple(json.loads(row["input_refs_json"] or "[]"))
        except json.JSONDecodeError:
            return await self._fail(attempt_id, step_id, "invalid_request", "corrupt input_refs")
        command = StepCommand(
            project_id=str(row["project_id"]),
            activity_kind=str(row["activity_kind"]),
            actor=str(row["actor"]),
            # The step row's own trigger, not a constant: the budget scope is
            # derived from it, and a rebuilt "manual" here would silently charge
            # every autonomous step against the user's manual budget (design §7
            # keeps the two scopes from starving each other).
            trigger=str(row["trigger"]),
            idempotency_key="",
            expected_project_revision=int(row["expected_project_revision"]),
            input_refs=refs,
        )
        stamp = AuthorityStamp.from_json(row["authority_stamp"])
        if stamp is None:
            return await self._fail(attempt_id, step_id, "interrupted", "missing authority stamp")

        executor = self._executors[command.activity_kind]

        # Budget is reserved BEFORE the dispatched transition. Reserving after
        # would mean the request could already be in flight while we discover
        # there was no allowance left, which is the one ordering that cannot be
        # undone (design §6.1: reserve, then dispatch).
        if self._budget is not None:
            refusal = getattr(executor, "refusal_reason", None)
            if callable(refusal) and refusal() is not None:
                return await self._fail(
                    attempt_id,
                    step_id,
                    "provider_unconfigured",
                    "adapter cannot run a controlled call",
                )
            reservation = await self._budget.reserve(
                attempt_id=attempt_id,
                scope=self._budget_scope(command),
                limits=self._budget_limits(),
                units=self._budget_units(executor),
            )
            if not reservation.ok:
                return await self._fail(
                    attempt_id,
                    step_id,
                    "budget_exhausted",
                    reservation.reason or "budget exhausted",
                )

        # Check the epoch once more immediately before dispatching. The commit
        # check would also catch a stale stamp, but by then the request has
        # already been paid for -- catching it here is the difference between
        # "she never started" and "she started and we threw it away" (design
        # §6.2: the gate must be able to stop a new request, not just reject its
        # result).
        if not self._stamp_permitted(stamp):
            if self._budget is not None:
                await self._budget.release(attempt_id=attempt_id)
            return await self._fail(
                attempt_id,
                step_id,
                "foreground_preempted",
                f"preempted before dispatch: "
                f"{self._coordinator.last_reason if self._coordinator else 'unknown'}",
            )

        now = self._now_iso()
        async with self._engine.begin() as conn:
            await conn.execute(text("BEGIN IMMEDIATE"))
            claimed = await self._transition(
                conn,
                attempt_id,
                expected_phase="queued",
                to_phase="dispatched",
                reason_code=None,
                stamp=stamp,
                started_at=now,
            )
        if not claimed:
            # Someone else moved this attempt on; nothing was dispatched, so the
            # reservation is genuinely refundable.
            if self._budget is not None:
                await self._budget.release(attempt_id=attempt_id)
            return await self.get(command.project_id, step_id)

        try:
            # 服务层 dispatch 期限：None（deadline ≤ 0，显式关闭）或正秒数。
            # 内层 ModelStepTimeout 走不到下面的 TimeoutError 分支——它带
            # code="timeout"，由 except Exception 映射成 deadline_exceeded；
            # 能到这里的是没有内层期限的环节（非模型执行器、项目读取）
            # 真的停滞了。
            deadline_s = self._dispatch_deadline_s if self._dispatch_deadline_s > 0 else None
            async with asyncio.timeout(deadline_s):
                project = await self._activity.get_project(command.project_id)
                if project is None:
                    return await self._fail(
                        attempt_id, step_id, "invalid_request", "project not found"
                    )
                draft = await executor.run(command=command, project=project)
        except StepError:
            raise
        except TimeoutError:
            # 停滞的步骤必须终止，且必须被看见：预算按 unknown 结算（请求
            # 可能已经计费），健康看板记一次步骤失败——连续三次进入 failing，
            # 诊断面就不再把「安静的停滞」说成健康。
            #
            # 只有本次真的设了期限，这个分支才证明是服务层停滞。期限关掉时
            # 进来的裸 TimeoutError 来自内层，把它记成 dispatch 停滞会把执行器
            # 故障说成另一种原因，诊断面据此指向错误的位置。
            if self._budget is not None:
                await self._budget.mark_unknown(attempt_id=attempt_id)
            if deadline_s is not None:
                self._report_steps_health(ok=False, error="dispatch deadline exceeded")
                return await self._fail(
                    attempt_id, step_id, "deadline_exceeded", "dispatch deadline exceeded"
                )
            self._report_steps_health(ok=False, error="step timeout")
            return await self._fail(attempt_id, step_id, "deadline_exceeded", "step timeout")
        except Exception as exc:
            # A failing executor is a failed attempt, not a failed request, and
            # it must not look like a success with no artifact. The request may
            # have been billed, so the reservation is held as unknown rather
            # than released.
            if self._budget is not None:
                await self._budget.mark_unknown(attempt_id=attempt_id)
            # An executor that raised a domain-coded error (a deadline, a
            # refusal) keeps its code; anything else is an executor failure.
            # Without this a step we deliberately stopped is indistinguishable
            # from one that broke, and the UI cannot explain the difference.
            #
            # The port speaks the provider's vocabulary and this module speaks
            # the step's, so the one name that means different things in each is
            # translated here rather than invented in the adapter.
            code = getattr(exc, "code", None)
            if code == "timeout":
                reason = "deadline_exceeded"
            elif isinstance(code, str) and code in STEP_REASONS:
                reason = code
            else:
                reason = "provider_failed"
            # 步骤的健康上报只认真故障（执行器崩溃、期限到点）：no_material
            # 等拒绝是设计内的暂停，部件没有坏，报上去只会把看板变成账本。
            if reason in ("deadline_exceeded", "provider_failed"):
                self._report_steps_health(ok=False, error=f"executor: {reason}")
            # A deadline-cut generation may carry the text it already produced
            # (ModelStepTimeout.partial_output); an error without it fails with
            # no checkpoint rather than inventing one.
            checkpoint = _make_checkpoint(
                "partial_output", getattr(exc, "partial_output", None), now=self._now_iso()
            )
            return await self._fail(
                attempt_id, step_id, reason, "executor raised", checkpoint=checkpoint
            )
        if not draft or not draft.strip():
            # An empty answer is still a request that was sent and paid for.
            if self._budget is not None:
                await self._budget.mark_unknown(attempt_id=attempt_id)
            # Two different claims, two reasons. The closed reason set exists so
            # a UI can map them without parsing prose: a model that was asked
            # and returned nothing is a fault, whereas an executor that
            # DECLARED it produces nothing is a step doing exactly what it said
            # it would. Collapsing them made "she rested and produced nothing"
            # indistinguishable from "the model broke" -- which is what §6's
            # `virtual` needs and §12's outcome classes cannot express while
            # both read the same.
            declared = bool(
                getattr(executor, "produces_nothing", None)
                and executor.produces_nothing()
            )
            if declared:
                return await self._fail(
                    attempt_id,
                    step_id,
                    "no_output_expected",
                    "executor declares no output by design",
                )
            return await self._fail(
                attempt_id, step_id, "empty_draft", "executor returned no content"
            )

        usage = getattr(executor, "last_usage", None)
        snapshot = await self._commit_success(attempt_id, step_id, command, stamp, draft.strip())
        # Settle only after the commit is decided. A cancelled or refused commit
        # keeps the reservation as unknown, because the request was still made.
        if self._budget is not None:
            if snapshot.phase == "succeeded":
                await self._budget.settle(
                    attempt_id=attempt_id,
                    usage=usage,
                    estimated=self._estimate(usage),
                )
            else:
                await self._budget.mark_unknown(attempt_id=attempt_id)
        # 一次成功清零连续失败计数（任一成功部件即健康）。
        if snapshot.phase == "succeeded":
            self._report_steps_health(ok=True)
        return snapshot

    def _report_steps_health(self, *, ok: bool, error: str = "") -> None:
        """步骤管线的健康上报；未装配看板时是空操作。"""

        if self._health is None:
            return
        if ok:
            self._health.report_ok("steps")
        else:
            self._health.report_failure("steps", error)

    def _budget_scope(self, command: StepCommand) -> str:
        """Whose budget a step spends from.

        Separate scopes so the user's own manual steps and an autonomous step
        cannot starve each other, while an account-wide ceiling still applies
        to both (design §7).
        """

        return "autonomy" if command.trigger == "autonomous" else "manual"

    def _budget_limits(self) -> Any:
        return self._budget_limits_value or BudgetLimits()

    def _budget_units(self, executor: ActivityStepExecutor) -> dict[str, int]:
        """What this attempt is expected to cost, sized from the executor.

        Derived from the executor's own policy rather than a fixed constant: a
        hardcoded estimate would either over-reserve (making a step look
        unaffordable when it is not) or under-reserve (letting the real call
        overshoot the ceiling it was about to be held to). The output figure is
        the request's own ``max_output_tokens``, which is the most the call can
        possibly cost.
        """

        max_output = getattr(executor, "max_output_tokens", None)
        if not isinstance(max_output, int) or max_output <= 0:
            max_output = DEFAULT_STEP_OUTPUT_TOKENS
        max_input = getattr(executor, "max_input_tokens", None)
        if not isinstance(max_input, int) or max_input <= 0:
            max_input = DEFAULT_STEP_INPUT_TOKENS
        return {
            "request_count": 1,
            "input_tokens": max_input,
            "output_tokens": max_output,
        }

    def _estimate(self, usage: Any | None) -> dict[str, int] | None:
        """Charged units when the provider reported nothing usable.

        Returning None makes the budget store charge the full reservation, which
        is the conservative direction. An estimate is only supplied when we
        genuinely measured something locally (the prompt we sent).
        """

        _ = usage
        return None

    async def _transition(
        self,
        conn,  # type: ignore[no-untyped-def]
        attempt_id: str,
        *,
        expected_phase: str,
        to_phase: str,
        reason_code: str | None,
        stamp: AuthorityStamp | None = None,
        started_at: str | None = None,
        ended_at: str | None = None,
    ) -> bool:
        """Move an attempt between phases, refusing a stale or terminal source.

        The ``WHERE phase = :expected`` is the whole point: a terminal attempt is
        never dragged back to running by a late chunk or a duplicate runner
        (design §5).
        """

        now = self._now_iso()
        result = await conn.execute(
            text(
                """
                UPDATE activity_attempts
                SET phase = :to,
                    reason_code = :reason,
                    state_seq = state_seq + 1,
                    started_at = COALESCE(started_at, :started),
                    ended_at = COALESCE(:ended, ended_at)
                WHERE attempt_id = :aid AND phase = :expected
                """
            ),
            {
                "to": to_phase,
                "reason": reason_code,
                "aid": attempt_id,
                "expected": expected_phase,
                "started": started_at or now,
                "ended": ended_at,
            },
        )
        return result.rowcount == 1

    async def _commit_success(
        self,
        attempt_id: str,
        step_id: str,
        command: StepCommand,
        stamp: AuthorityStamp,
        content: str,
    ) -> StepSnapshot:
        """Write artifact + revision + attempt terminal + step pointer atomically.

        Everything that makes the step "done" is in this one transaction. A
        failure anywhere rolls the whole thing back, so there is no state in
        which the attempt says succeeded but no artifact exists (INV-05).
        """

        # By this point the draft exists, so every refusal below keeps it as an
        # attempt-scoped checkpoint instead of evaporating it (B4 收尾). The
        # checkpoint shares the fate of the attempt row: written only inside the
        # same terminal transaction, never resurrected as an artifact.
        rejected_checkpoint = _make_checkpoint("rejected_draft", content, now=self._now_iso())

        # A companion completion needs runtime proof; the step's own source ref
        # is that proof here, so this reuses the existing guard rather than
        # inventing a second one.
        evidence = command.input_refs[0]["source_id"] if command.input_refs else None
        # Declared per activity kind, not a constant (goals-life §17 criterion 1):
        # a hardcoded "note" made a reading step and a story step leave identical
        # rows, so the ledger could not tell one kind of progress from another.
        # An unregistered kind is refused here rather than defaulted.
        try:
            declared_kind = artifact_kind_for(command.activity_kind)
        except UnknownActivityKindError as exc:
            return await self._fail(
                attempt_id,
                step_id,
                "invalid_request",
                str(exc),
                checkpoint=rejected_checkpoint,
            )
        try:
            _actor, _status, artifact_kind = validate_contribution(
                actor=command.actor,
                status="completed",
                source_evidence_id=evidence,
                kind=declared_kind,
                registry=self._registry,
            )
        except ValueError as exc:
            return await self._fail(
                attempt_id,
                step_id,
                "invalid_request",
                str(exc),
                checkpoint=rejected_checkpoint,
            )

        now = self._now_iso()
        async with self._engine.begin() as conn:
            await conn.execute(text("BEGIN IMMEDIATE"))
            # --- re-verify everything that could have changed while we worked ---
            step = (
                await conn.execute(
                    text(
                        "SELECT project_id, owner, actor, completed_artifact_id, cancelled_at "
                        "FROM activity_steps WHERE step_id = :sid"
                    ),
                    {"sid": step_id},
                )
            ).first()
            if step is None:
                raise StepError("invalid_request", "step vanished before commit")
            project_id, _owner, actor, completed, cancelled_at = step
            if completed is not None:
                # A concurrent success won. Report it; do not add a version.
                return await self.get(str(project_id), step_id, conn=conn)
            if cancelled_at is not None:
                return await self._fail_in_conn(
                    conn,
                    attempt_id,
                    step_id,
                    "cancelled",
                    "cancelled before commit",
                    checkpoint=rejected_checkpoint,
                )
            attempt = (
                await conn.execute(
                    text(
                        "SELECT phase, runtime_instance_id FROM activity_attempts "
                        "WHERE attempt_id = :aid"
                    ),
                    {"aid": attempt_id},
                )
            ).first()
            if attempt is None or attempt[0] in TERMINAL_PHASES:
                return await self.get(str(project_id), step_id, conn=conn)
            if str(attempt[1]) != self._runtime_instance_id:
                return await self._fail_in_conn(
                    conn,
                    attempt_id,
                    step_id,
                    "interrupted",
                    "runtime instance changed",
                    checkpoint=rejected_checkpoint,
                )
            # Consent is re-read on its own first, so a revoke that happened
            # while this step ran is reported as a consent change rather than as
            # the generic pre-work reason.
            current_consent = await self._current_consent_id(conn)
            if current_consent != stamp.maintenance_consent_id:
                # Consent was revoked and regranted: the new grant is a new
                # authority and must not resurrect this in-flight result.
                return await self._fail_in_conn(
                    conn,
                    attempt_id,
                    step_id,
                    "consent_required",
                    "consent changed during step",
                    checkpoint=rejected_checkpoint,
                )
            # Preemption epoch: the user spoke, the vault sealed, or consent was
            # withdrawn while this step was running. The work may already be
            # paid for, but it must not become a fact about her life, and the
            # project stays active -- being interrupted is not being cancelled.
            if not self._stamp_permitted(stamp):
                return await self._fail_in_conn(
                    conn,
                    attempt_id,
                    step_id,
                    "foreground_preempted",
                    "preempted: "
                    f"{self._coordinator.last_reason if self._coordinator else 'unknown'}",
                    checkpoint=rejected_checkpoint,
                )
            # Then the project baseline: active, and still where we left it.
            try:
                await self._capture_authority(conn, command)
            except StepError as exc:
                return await self._fail_in_conn(
                    conn, attempt_id, step_id, exc.code, str(exc), checkpoint=rejected_checkpoint
                )

            project = (
                await conn.execute(
                    text(
                        "SELECT status, current_version, state_revision FROM shared_projects "
                        "WHERE project_id = :id"
                    ),
                    {"id": project_id},
                )
            ).first()
            if project is None or str(project[0]) != "active":
                return await self._fail_in_conn(
                    conn,
                    attempt_id,
                    step_id,
                    "invalid_request",
                    "project not active",
                    checkpoint=rejected_checkpoint,
                )
            # The cited source could have been forgotten while the work ran. The
            # authority rule that makes a revoke decide the outcome (INV-02/03)
            # has to cover evidence too, or a finished step would stand on a
            # source the person removed -- and the artifact it just wrote is what
            # a later reflection cites. Recorded as a failed attempt rather than
            # raised: the attempt exists and must end saying why.
            try:
                await self._require_live_sources(command, conn)
            except StepError as exc:
                return await self._fail_in_conn(
                    conn, attempt_id, step_id, exc.code, str(exc), checkpoint=rejected_checkpoint
                )
            version = int(project[1]) + 1
            revision = int(project[2]) + 1
            prior = (
                await conn.execute(
                    text(
                        "SELECT content FROM project_artifacts "
                        "WHERE project_id = :id ORDER BY version DESC LIMIT 1"
                    ),
                    {"id": project_id},
                )
            ).first()
            body = (str(prior[0]) + "\n\n" if prior else "") + content
            artifact_id = str(uuid.uuid4())
            await conn.execute(
                text(
                    """
                    INSERT INTO project_artifacts
                        (artifact_id, project_id, version, content, author, kind, status,
                         source_evidence_id, state_revision, created_at)
                    VALUES (:aid, :pid, :ver, :body, :author, :kind, :status,
                            :evidence, :revision, :ts)
                    """
                ),
                {
                    "aid": artifact_id,
                    "pid": project_id,
                    "ver": version,
                    "body": body,
                    "author": actor,
                    "kind": artifact_kind.id,
                    "status": "completed",
                    "evidence": evidence,
                    "revision": revision,
                    "ts": now,
                },
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO project_contributions
                        (id, project_id, author, text, kind, status,
                         source_evidence_id, state_revision, created_at)
                    VALUES (:id, :pid, :author, :text, :kind, 'completed',
                            :evidence, :revision, :ts)
                    """
                ),
                {
                    "id": str(uuid.uuid4()),
                    "pid": project_id,
                    "author": actor,
                    "text": content,
                    "kind": artifact_kind.id,
                    "evidence": evidence,
                    "revision": revision,
                    "ts": now,
                },
            )
            # Conditional update: a competing writer that already advanced the
            # revision makes this affect zero rows, and we roll the whole
            # transaction back rather than overwrite its work.
            updated = await conn.execute(
                text(
                    """
                    UPDATE shared_projects
                    SET current_version = :ver, state_revision = :revision, updated_at = :ts
                    WHERE project_id = :id AND state_revision = :expected
                    """
                ),
                {
                    "ver": version,
                    "revision": revision,
                    "ts": now,
                    "id": project_id,
                    "expected": stamp.expected_project_revision,
                },
            )
            if updated.rowcount != 1:
                raise StepError(
                    "revision_conflict",
                    "project changed while the step was running",
                    retryable=True,
                )
            await conn.execute(
                text(
                    """
                    UPDATE activity_steps
                    SET completed_artifact_id = :aid
                    WHERE step_id = :sid AND completed_artifact_id IS NULL
                    """
                ),
                {"aid": artifact_id, "sid": step_id},
            )
            await conn.execute(
                text(
                    """
                    UPDATE activity_attempts
                    SET phase = 'succeeded', reason_code = 'completed', result_ref = :ref,
                        state_seq = state_seq + 1, ended_at = :ts
                    WHERE attempt_id = :aid AND phase = 'dispatched'
                    """
                ),
                {"aid": attempt_id, "ref": artifact_id, "ts": now},
            )
            # 「她的一天」: a step she carried out herself is a fact about today.
            # The day row commits in this same transaction as the artifact, and
            # only for her own work -- a step the user drove is not her day.
            author = getattr(actor, "value", actor)
            if str(author) == "companion":
                title_row = (
                    await conn.execute(
                        text(
                            "SELECT title FROM shared_projects WHERE project_id = :id"
                        ),
                        {"id": project_id},
                    )
                ).first()
                title = str(title_row[0]) if title_row and title_row[0] else ""
                await insert_life_day_event_on(
                    conn,
                    kind="step_completed",
                    # Her own account of her own work, so it is written in the
                    # first person. The surface that shows this row is titled
                    # 「她今天」, and a third-person line under that heading reads
                    # as a status report about a system instead of a person's
                    # day. The facts are unchanged -- only the speaker changes.
                    summary=(
                        f"我把「{title}」往前推了一步：{content}"
                        if title
                        else f"我把手上那件事往前推了一步：{content}"
                    ),
                    project_id=str(project_id),
                    origin="companion",
                )
            return await self.get(str(project_id), step_id, conn=conn)

    async def _fail(
        self,
        attempt_id: str,
        step_id: str,
        code: str,
        message: str,
        *,
        checkpoint: StepCheckpoint | None = None,
    ) -> StepSnapshot:
        async with self._engine.begin() as conn:
            await conn.execute(text("BEGIN IMMEDIATE"))
            return await self._fail_in_conn(
                conn, attempt_id, step_id, code, message, checkpoint=checkpoint
            )

    async def _record_her_unfinished_draft(
        self,
        conn,  # type: ignore[no-untyped-def]
        *,
        step_id: str,
        checkpoint: StepCheckpoint | None,
    ) -> None:
        """把她的半截稿记成她的一条心里话（她的私密空间）。

        只有**她**写的才算（actor=companion）：用户自己写的东西不是她的心事。
        写失败不算失败——这条是给她的，不是给步骤的判决，所以任何异常都不许让
        步骤的终态翻掉。
        """
        if checkpoint is None:
            return
        try:
            from sora.inner.inner_life import add_unfinished_draft_on

            row = (
                await conn.execute(
                    text("SELECT actor FROM activity_steps WHERE step_id = :sid"),
                    {"sid": step_id},
                )
            ).first()
            actor = str(row[0]) if row is not None else ""
            await add_unfinished_draft_on(
                conn,
                actor=actor,
                content=checkpoint.content,
                kind=checkpoint.kind,
                # The link that lets the read face check the draft's sources
                # later: without it a forgotten fact keeps living in her
                # private space (P-42).
                source_step_id=step_id,
            )
        except Exception:  # noqa: BLE001 - a private note never breaks a verdict
            # 她的半句草稿没记进私密空间：这是内容丢失，不是可选装饰。
            logger.warning("unfinished draft not recorded", exc_info=True)

    async def _fail_in_conn(
        self,
        conn,  # type: ignore[no-untyped-def]
        attempt_id: str,
        step_id: str,
        code: str,
        message: str,
        *,
        checkpoint: StepCheckpoint | None = None,
    ) -> StepSnapshot:
        """Record a terminal non-success. No artifact, no revision, no experience.

        Accepts either non-terminal phase as the source. A step can fail before
        it is ever dispatched (no budget, adapter cannot run a controlled call),
        and leaving that attempt at ``queued`` forever would be a lie about a
        decision that was actually made -- it would look like work still to run.
        """

        phase = PHASE_FOR_REASON.get(code, "failed")
        reason = code if code in STEP_REASONS else "provider_failed"
        moved = await self._transition(
            conn,
            attempt_id,
            expected_phase="dispatched",
            to_phase=phase,
            reason_code=reason,
            ended_at=self._now_iso(),
        )
        if not moved:
            # Never dispatched: the same terminal verdict, different source phase.
            await self._transition(
                conn,
                attempt_id,
                expected_phase="queued",
                to_phase=phase,
                reason_code=reason,
                ended_at=self._now_iso(),
            )
        if checkpoint is not None:
            # Same transaction as the terminal transition: the partial output
            # and the verdict that produced it appear together or not at all.
            await conn.execute(
                text(
                    """
                    UPDATE activity_attempts
                    SET checkpoint_kind = :kind,
                        checkpoint_content = :content,
                        checkpoint_truncated = :truncated,
                        checkpoint_at = :at
                    WHERE attempt_id = :aid
                    """
                ),
                {
                    "kind": checkpoint.kind,
                    "content": checkpoint.content,
                    "truncated": 1 if checkpoint.truncated else 0,
                    "at": checkpoint.at,
                    "aid": attempt_id,
                },
            )
            # 她的半截稿也进她的私密空间（只她自己知道）。规格 §3 说那里放「她自己
            # 活动的草稿」——一次没成的尝试也是她的东西。与终态同一个事务：出现与
            # 判定一起，不会有「判了失败、字却没记下」的半截状态。
            await self._record_her_unfinished_draft(
                conn, step_id=step_id, checkpoint=checkpoint
            )
        project_id = (
            await conn.execute(
                text("SELECT project_id FROM activity_steps WHERE step_id = :sid"),
                {"sid": step_id},
            )
        ).first()
        _ = message  # the code is the contract; prose is not logged or returned
        return await self.get(
            str(project_id[0]) if project_id is not None else "", step_id, conn=conn
        )

    # --- query and cancel --------------------------------------------------

    async def classify(self, attempt_id: str) -> dict[str, Any]:
        """Name what one attempt produced (goals-life §12).

        A read over what this service already durably recorded; it writes
        nothing and adds no state. Raises ``LookupError`` when the attempt is
        unknown or has not terminated -- "cannot tell" is not a class.
        """
        from sora.application.activity_outcome import classify_attempt

        async with self._engine.connect() as conn:
            return await classify_attempt(conn, attempt_id=attempt_id)

    async def get(
        self,
        project_id: str,
        step_id: str,
        *,
        conn: Any | None = None,
    ) -> StepSnapshot:
        """Read the authoritative projection for one step.

        Derived from the current attempt plus the step's success/cancel columns
        rather than from a separately maintained status, so the two cannot drift
        (design §4.2).
        """

        if conn is not None:
            return await self._get_on(conn, project_id, step_id)
        async with self._engine.connect() as new_conn:
            return await self._get_on(new_conn, project_id, step_id)

    async def _get_on(self, conn, project_id: str, step_id: str) -> StepSnapshot:  # type: ignore[no-untyped-def]
        row = (
            await conn.execute(
                text(
                    """
                    SELECT s.step_id, s.project_id, s.activity_kind, s.trigger,
                           s.completed_artifact_id, s.cancelled_at, s.created_at,
                           s.input_refs_json,
                           a.attempt_id, a.attempt_no, a.phase, a.reason_code, a.ended_at,
                           a.checkpoint_kind, a.checkpoint_content,
                           a.checkpoint_truncated, a.checkpoint_at,
                           (SELECT state_revision FROM shared_projects
                             WHERE project_id = s.project_id) AS project_revision
                    FROM activity_steps s
                    LEFT JOIN activity_attempts a
                           ON a.step_id = s.step_id
                          AND a.attempt_no = (
                              SELECT MAX(attempt_no) FROM activity_attempts
                              WHERE step_id = s.step_id
                          )
                    WHERE s.step_id = :sid AND s.project_id = :pid
                    """
                ),
                {"sid": step_id, "pid": project_id},
            )
        ).mappings().first()
        if row is None:
            raise StepError("invalid_request", "step not found")
        checkpoint = await self._checkpoint_view(conn, row)
        # The executor's own "produces nothing" declaration is §6's `virtual`
        # fact. It lives on the registered executor object, not in the row, so
        # it is read here -- a snapshot built by a Core that never registered
        # this kind simply gets False, which is the pre-virtual behaviour.
        kind = str(row["activity_kind"])
        executor = self._executors.get(kind)
        modes = await _modes_for_step(
            conn,
            activity_kind=kind,
            project_id=str(row["project_id"]),
            produces_nothing=(
                bool(getattr(executor, "produces_nothing", None))
                and executor.produces_nothing()
                if executor is not None
                else False
            ),
        )
        return StepSnapshot(
            step_id=str(row["step_id"]),
            project_id=str(row["project_id"]),
            activity_kind=str(row["activity_kind"]),
            trigger=str(row["trigger"]),
            phase=str(row["phase"] or "queued"),
            reason_code=row["reason_code"],
            attempt_id=row["attempt_id"],
            attempt_no=int(row["attempt_no"] or 0),
            completed_artifact_id=row["completed_artifact_id"],
            project_revision=(
                int(row["project_revision"]) if row["project_revision"] is not None else None
            ),
            created_at=str(row["created_at"]),
            ended_at=row["ended_at"],
            cancelled=row["cancelled_at"] is not None,
            checkpoint=checkpoint,
            mode=modes["mode"],
            cost=modes["cost"],
        )

    async def _checkpoint_view(self, conn, row) -> dict[str, Any] | None:  # type: ignore[no-untyped-def]
        """The read face of a checkpoint: redacted when its sources are gone.

        Her visible output may not stand on sources the person removed -- the
        F-4 principle extended to partial results. Redaction hides the content
        but keeps the kind, so a UI can honestly say "there was something; it
        is no longer showable". The liveness check runs only when a checkpoint
        exists, i.e. on the failure path alone.
        """

        kind = row["checkpoint_kind"]
        if kind is None:
            return None
        try:
            refs = [
                f"evidence:{str(ref['source_id']).strip()}"
                for ref in json.loads(row["input_refs_json"] or "[]")
                if str(ref.get("source_id", "")).strip()
            ]
        except (json.JSONDecodeError, AttributeError, TypeError):
            refs = []
        if refs:
            try:
                await self._check_refs(conn, refs)
            except StepError:
                return {"kind": str(kind), "redacted": "source_invalidated"}
        return {
            "kind": str(kind),
            "content": row["checkpoint_content"],
            "truncated": bool(row["checkpoint_truncated"]),
            "at": row["checkpoint_at"],
        }

    async def cancel(self, project_id: str, step_id: str) -> StepSnapshot:
        """Cancel a step. Idempotent, and never touches a committed success.

        A cancel that arrives after the success transaction committed keeps the
        artifact: the design is explicit that a cancel is not a deletion, and
        silently dropping a legally committed version would be worse than
        ignoring the late request (design §5).
        """

        now = self._now_iso()
        async with self._engine.begin() as conn:
            await conn.execute(text("BEGIN IMMEDIATE"))
            row = (
                await conn.execute(
                    text(
                        "SELECT completed_artifact_id, cancelled_at FROM activity_steps "
                        "WHERE step_id = :sid AND project_id = :pid"
                    ),
                    {"sid": step_id, "pid": project_id},
                )
            ).first()
            if row is None:
                raise StepError("invalid_request", "step not found")
            if row[0] is not None:
                return await self._get_on(conn, project_id, step_id)
            if row[1] is None:
                await conn.execute(
                    text("UPDATE activity_steps SET cancelled_at = :ts WHERE step_id = :sid"),
                    {"ts": now, "sid": step_id},
                )
            await conn.execute(
                text(
                    """
                    UPDATE activity_attempts
                    SET phase = 'cancelled', reason_code = 'cancelled',
                        state_seq = state_seq + 1, ended_at = :ts
                    WHERE step_id = :sid
                      AND phase IN ('queued', 'reserved', 'dispatched', 'running')
                    """
                ),
                {"ts": now, "sid": step_id},
            )
            snapshot = await self._get_on(conn, project_id, step_id)
        # Outside the transaction: a listener must never be able to hold the
        # SQLite writer open.
        await self._announce(snapshot)
        return snapshot

    async def retry(
        self,
        project_id: str,
        step_id: str,
        *,
        expected_attempt_id: str,
        retry_key: str,
    ) -> StepSnapshot:
        """Start a new attempt for a step that failed or was interrupted.

        Three rules, each of which exists because the obvious implementation is
        wrong (design §9):

        - **Only failed/interrupted steps retry.** A succeeded step returns its
          committed artifact; a *cancelled* step is never revived, because the
          user said stop and a new grant does not undo that.
        - **Input is frozen.** A retry re-runs the same baseline. Changing inputs
          is a new step with a new cost, not a retry.
        - **The caller must name the attempt it saw.** Without that, two
          concurrent retries could each open an attempt for the same failure and
          both be charged.

        ``retry_key`` makes a duplicate retry request idempotent: replaying it
        returns the attempt the first call created instead of opening a second.

        A fourth rule came from goals-life §17 criterion 5 and is the reason
        this method can refuse at all: **a step gets a bounded number of
        attempts**. Inputs are frozen (rule two), so without a bound a
        deterministic failure would reissue the byte-identical request
        forever -- once per ``retry_key`` the caller invents -- while each pass
        reserves budget. Two gates stop it, both raising ``retry_exhausted``
        with ``retryable=False`` so the caller has to change approach rather
        than being told to try again: ``MAX_STEP_ATTEMPTS`` counts tries, and
        ``MAX_SAME_REASON_ATTEMPTS`` stops when the same reason repeats, which
        catches the deterministic case before the volume bound does.
        """

        key = retry_key.strip()
        if not key:
            raise StepError("invalid_request", "retry_key required")
        now = self._now_iso()
        async with self._engine.begin() as conn:
            await conn.execute(text("BEGIN IMMEDIATE"))
            step = (
                await conn.execute(
                    text(
                        "SELECT project_id, activity_kind, actor, trigger, "
                        "expected_project_revision, input_refs_json, "
                        "completed_artifact_id, cancelled_at "
                        "FROM activity_steps WHERE step_id = :sid AND project_id = :pid"
                    ),
                    {"sid": step_id, "pid": project_id},
                )
            ).first()
            if step is None:
                raise StepError("invalid_request", "step not found")
            (
                pid,
                activity_kind,
                actor,
                trigger,
                expected_revision,
                refs_json,
                completed,
                cancelled_at,
            ) = step
            if completed is not None:
                # Already done: report the committed truth, do not re-run.
                return await self._get_on(conn, project_id, step_id)
            if cancelled_at is not None:
                raise StepError("cancelled", "cancelled step cannot be revived")
            current = (
                await conn.execute(
                    text(
                        "SELECT attempt_id, attempt_no, phase FROM activity_attempts "
                        "WHERE step_id = :sid ORDER BY attempt_no DESC LIMIT 1"
                    ),
                    {"sid": step_id},
                )
            ).first()
            if current is None:
                raise StepError("invalid_request", "step has no attempt")
            latest_id, latest_no, latest_phase = str(current[0]), int(current[1]), str(current[2])
            if latest_id != expected_attempt_id:
                # Someone else already acted on this failure. Opening another
                # attempt now would double-charge the same work.
                raise StepError(
                    "stale_attempt",
                    "expected_attempt_id is not the latest attempt",
                    retryable=True,
                )
            if latest_phase not in {"failed", "interrupted"}:
                raise StepError(
                    "stale_attempt",
                    f"cannot retry from phase {latest_phase}",
                    retryable=True,
                )
            # A replayed retry key returns the attempt it already created.
            #
            # Found through the ``retry:<key>`` marker the retry attempt is born
            # with. That marker lives in reason_code, which `_transition`
            # overwrites with the real outcome once the attempt runs -- so it
            # survives exactly while a retry is queued, and is gone afterwards.
            # That limit is the pre-existing contract, not something this slice
            # introduces: once a retry has run, "replay the same key" and "start
            # another retry" are the same request against the same ledger, and
            # distinguishing them would need a durable key column. Until then
            # the attempt bounds below are what keep the repetition honest.
            #
            # This MUST come before those bounds: a replay is not a new try, so
            # refusing it as `retry_exhausted` would tell a caller that used one
            # attempt that it has run out of them.
            replay = (
                await conn.execute(
                    text(
                        "SELECT attempt_id FROM activity_attempts "
                        "WHERE step_id = :sid AND reason_code = :key LIMIT 1"
                    ),
                    {"sid": step_id, "key": f"retry:{key}"},
                )
            ).first()
            if replay is not None:
                return await self._get_on(conn, project_id, step_id)
            # §17 criterion 5. Inputs are frozen by design, so without a bound
            # a deterministic failure reissues one identical request forever.
            # Checked inside this transaction, against the ledger, so two
            # callers racing the last retry cannot both slip past the limit.
            if latest_no >= MAX_STEP_ATTEMPTS:
                raise StepError(
                    "retry_exhausted",
                    f"step already used all {MAX_STEP_ATTEMPTS} attempts; "
                    "a further attempt needs a new step with adjusted inputs",
                    retryable=False,
                )
            same_reason = (
                await conn.execute(
                    text(
                        "SELECT COUNT(*) FROM activity_attempts "
                        "WHERE step_id = :sid AND phase = 'failed' "
                        "  AND reason_code = ("
                        "    SELECT reason_code FROM activity_attempts "
                        "    WHERE attempt_id = :aid)"
                    ),
                    {"sid": step_id, "aid": latest_id},
                )
            ).scalar_one()
            if int(same_reason) >= MAX_SAME_REASON_ATTEMPTS:
                raise StepError(
                    "retry_exhausted",
                    f"the same failure repeated {same_reason} times; retrying it "
                    "again would repeat the same request",
                    retryable=False,
                )
            try:
                refs = tuple(json.loads(refs_json or "[]"))
            except json.JSONDecodeError:
                raise StepError("invalid_request", "corrupt input_refs") from None
            command = StepCommand(
                project_id=str(pid),
                activity_kind=str(activity_kind),
                actor=str(actor),
                trigger=str(trigger),
                idempotency_key=key,
                expected_project_revision=int(expected_revision),
                input_refs=refs,
            )
            authority = await self._capture_authority(conn, command)
            attempt_id = str(uuid.uuid4())
            await conn.execute(
                text(
                    """
                    INSERT INTO activity_attempts
                        (attempt_id, step_id, attempt_no, phase, reason_code,
                         authority_stamp, runtime_instance_id, expected_project_revision,
                         state_seq, created_at)
                    VALUES (:aid, :sid, :no, 'queued', :reason, :stamp, :rid, :revision, 1, :ts)
                    """
                ),
                {
                    "aid": attempt_id,
                    "sid": step_id,
                    "no": latest_no + 1,
                    # The key is recorded as the attempt's reason so a replay can
                    # find it without a second table.
                    "reason": f"retry:{key}",
                    "stamp": authority.to_json(),
                    "rid": self._runtime_instance_id,
                    "revision": int(expected_revision),
                    "ts": now,
                },
            )
        snapshot = await self._run_attempt(attempt_id)
        await self._announce(snapshot)
        return snapshot

    # --- recovery ----------------------------------------------------------

    async def recover_interrupted(self) -> dict[str, int]:
        """Reconcile attempts left non-terminal by a previous Core process.

        A step that was merely ``queued`` never dispatched, so it is safe to
        release. One that reached ``dispatched`` may already have been billed, so
        it becomes ``interrupted`` and keeps occupying its budget rather than
        being retried automatically (design §10, RT-10/RT-11).

        Called on start; deliberately does not resume anything, because resuming
        would mean re-issuing a request whose outcome is unknown.
        """

        now = self._now_iso()
        released = interrupted = 0
        async with self._engine.begin() as conn:
            await conn.execute(text("BEGIN IMMEDIATE"))
            stale = (
                await conn.execute(
                    text(
                        """
                        SELECT a.attempt_id, a.phase
                        FROM activity_attempts a
                        JOIN activity_steps s ON s.step_id = a.step_id
                        WHERE a.runtime_instance_id != :rid
                          AND a.phase IN ('queued', 'reserved', 'dispatched', 'running')
                          AND s.completed_artifact_id IS NULL
                        """
                    ),
                    {"rid": self._runtime_instance_id},
                )
            ).all()
            for attempt_id, phase in stale:
                if str(phase) == "queued":
                    await conn.execute(
                        text(
                            """
                            UPDATE activity_attempts
                            SET phase = 'cancelled', reason_code = 'interrupted',
                                state_seq = state_seq + 1, ended_at = :ts
                            WHERE attempt_id = :aid AND phase = 'queued'
                            """
                        ),
                        {"aid": attempt_id, "ts": now},
                    )
                    released += 1
                else:
                    await conn.execute(
                        text(
                            """
                            UPDATE activity_attempts
                            SET phase = 'interrupted', reason_code = 'interrupted',
                                state_seq = state_seq + 1, ended_at = :ts
                            WHERE attempt_id = :aid
                            """
                        ),
                        {"aid": attempt_id, "ts": now},
                    )
                    # Dispatched work may already have been billed. Marking the
                    # budget unknown (never zero) is what stops an unknown charge
                    # from being treated as free capacity tomorrow.
                    await conn.execute(
                        text(
                            """
                            UPDATE activity_budget_entries
                            SET accounting_state = 'unknown'
                            WHERE attempt_id = :aid AND accounting_state = 'reserved'
                            """
                        ),
                        {"aid": attempt_id},
                    )
                    interrupted += 1
        return {"released": released, "interrupted": interrupted}
