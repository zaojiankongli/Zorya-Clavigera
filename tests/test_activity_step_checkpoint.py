"""B4 收尾: interrupted work stays visible (step checkpoint).

Design: docs/compose/spec/step-checkpoint-design-20261009.md. A step whose
commit was refused -- preempted, consent changed, source forgotten, cancelled
mid-run -- or whose generation was cut off by the wall-clock deadline used to
discard its text entirely: the person saw "interrupted" and nothing else, even
though the call may already have been paid for. These tests pin the replacement
contract:

- CP-01/02/03/10 every commit-time refusal keeps the draft as a
  ``rejected_draft`` checkpoint, written in the same terminal transaction;
- CP-03 the read face redacts the content once the declared sources are
  forgotten (F-4 principle extended to partial results);
- CP-04 preemption *before* dispatch leaves no checkpoint -- nothing was
  generated, and inventing one would be a lie;
- CP-05 an executor error carries a ``partial_output`` checkpoint only when it
  genuinely has partial text (fail-closed on the port contract);
- CP-06 a deadline keeps whatever was already generated;
- CP-07 a retry never consumes the checkpoint: the old attempt keeps it, the
  new attempt starts empty, and the paid-for units stay unknown;
- CP-08 the stored text is bounded;
- CP-09 a refused commit is not a success for observers;
- CP-11 the columns are real schema (migration 0039), not a dict in a JSON blob.

Zero Provider throughout: the "models" here are local scripts, so every
property is provable offline.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.activity import ActivityStore
from sora.application.activity_budget import UNKNOWN, ActivityBudgetStore, BudgetLimits
from sora.application.activity_execution import (
    STEP_CHECKPOINT_MAX_CHARS,
    ActivityStepService,
    LocalCurationExecutor,
    StepCommand,
    StepCoordinator,
    StepError,
)
from sora.application.activity_model_step import ControlledCallPolicy, ModelStepExecutor
from sora.cognition.lifecycle import forget_assertion
from sora.cognition.store import CognitionStore
from sora.ports.clock import FakeClock
from sora.ports.model import ModelAdapterCapabilities, ModelChunk, ModelUsage
from sora.store import apply_migrations, create_engine, dispose_engine
from sora.store.db import MIGRATION_IDS

pytestmark = pytest.mark.asyncio
RUNTIME_ID = "runtime-checkpoint"
NOW = datetime(2026, 10, 10, 0, 30, tzinfo=UTC)
DRAFT = "她写下了一段本不该留下的正文。"


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "checkpoint.db")
    applied = await apply_migrations(eng)
    assert "0039_step_checkpoint" in applied
    yield eng
    await dispose_engine(eng)


@pytest_asyncio.fixture
async def clock():
    return FakeClock(NOW)


def _kit(engine, clock):  # type: ignore[no-untyped-def]
    activity = ActivityStore(engine)
    coordinator = StepCoordinator()
    budget = ActivityBudgetStore(engine, clock=clock)
    service = ActivityStepService(
        engine,
        activity=activity,
        clock=clock,
        runtime_instance_id=RUNTIME_ID,
        budget=budget,
        budget_limits=BudgetLimits(request_count=50, input_tokens=90_000, output_tokens=20_000),
        coordinator=coordinator,
    )
    return activity, service, budget, coordinator


class ScriptedModel:
    """Streams a fixed draft; an optional side effect fires mid-stream.

    The side effect runs *inside* the generation, which is exactly the window
    the commit-time guards exist for: by the time the draft comes back, the
    authority that authorised it may already be gone.
    """

    def __init__(
        self, *, text_out: str = DRAFT, side_effect: Any = None, slow: bool = False
    ) -> None:
        self.profile_id = "scripted"
        self.supports_tools = False
        self.capabilities = ModelAdapterCapabilities(
            supports_request_limits=True, reports_usage=True
        )
        self._text = text_out
        self._side_effect = side_effect
        self._slow = slow
        self.calls = 0
        self.last_usage: ModelUsage | None = None

    async def stream(self, *, system, history, user_text, tools=None, limits=None):  # type: ignore[no-untyped-def]
        self.calls += 1
        if self._side_effect is not None:
            await self._side_effect()
        yield ModelChunk(text=self._text, done=False)
        if self._slow:
            await asyncio.sleep(5)
        self.last_usage = ModelUsage(
            request_count=1, input_tokens=90, output_tokens=40, tokens_are_exact=True
        )
        yield ModelChunk(text="", done=True, usage=self.last_usage)


def _register_story(service, model, *, deadline_s: float = 30.0) -> None:  # type: ignore[no-untyped-def]
    service.register_executor(
        ModelStepExecutor(
            kind="story",
            model=model,
            policy=ControlledCallPolicy(deadline_s=deadline_s, require_usage_reporting=False),
        )
    )


def _story_command(project: dict, *, key: str = "cp-1") -> StepCommand:
    return StepCommand(
        project_id=str(project["project_id"]),
        activity_kind="story",
        actor="user",
        trigger="manual",
        idempotency_key=key,
        expected_project_revision=int(project["revision"]),
    )


async def _companion_project(activity: ActivityStore) -> dict:
    await activity.record_companion_consent("grant")
    return await activity.create_story(title="她的小说", owner="companion")


async def _attempt_rows(engine, step_id: str) -> list[dict]:  # type: ignore[no-untyped-def]
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT attempt_no, phase, reason_code, checkpoint_kind, "
                    "checkpoint_content, checkpoint_truncated FROM activity_attempts "
                    "WHERE step_id = :sid ORDER BY attempt_no"
                ),
                {"sid": step_id},
            )
        ).mappings().all()
    return [dict(r) for r in rows]


# --- CP-01 抢占：草稿留下，事实不留 ------------------------------------------------


async def test_a_preempted_draft_survives_as_a_checkpoint(engine, clock) -> None:  # type: ignore[no-untyped-def]
    """CP-01: the paid-for text stays visible; it still never becomes a fact."""

    activity, service, _budget, coordinator = _kit(engine, clock)
    project = await _companion_project(activity)
    model = ScriptedModel(side_effect=lambda: coordinator.invalidate(reason="user_turn"))
    _register_story(service, model)

    snapshot = await service.execute(_story_command(project))

    assert snapshot.phase == "interrupted"
    assert snapshot.reason_code == "foreground_preempted"
    assert snapshot.completed_artifact_id is None
    assert snapshot.checkpoint is not None
    assert snapshot.checkpoint["kind"] == "rejected_draft"
    assert snapshot.checkpoint["content"] == DRAFT
    assert snapshot.checkpoint["truncated"] is False
    assert snapshot.checkpoint["at"], "checkpoint_at 必须是真实时间戳"
    # to_dict carries it, so the IPC face can show it without a second query.
    assert snapshot.to_dict()["checkpoint"]["kind"] == "rejected_draft"
    rows = await _attempt_rows(engine, snapshot.step_id)
    assert rows[0]["checkpoint_kind"] == "rejected_draft"
    # Still no fact: the artifact and the revision did not move.
    after = await activity.get_project(str(project["project_id"]))
    assert after is not None
    assert all(DRAFT not in str(v["content"]) for v in after["versions"])


async def test_a_rejected_draft_becomes_her_private_space(engine, clock) -> None:  # type: ignore[no-untyped-def]
    """The chain, end to end, at the Core level (P-38 -> P-40 -> P-34).

    A step of hers that did not finish leaves a draft (the checkpoint). That
    draft is a thing of HERS: it goes into her private space (P-38), linked to
    the step it came from -- so it can be redacted when the sources are gone
    (P-42). And it is NOT offered to the user (P-40): a half-written draft may
    not be published as her utterance, so offering it would be a proposal that
    can never be spoken.
    """
    from sora.application.life_loop import run_inner_share_producer
    from sora.inner.inner_life import InnerLifeStore, add_unfinished_draft_on

    activity, service, _budget, coordinator = _kit(engine, clock)
    project = await _companion_project(activity)
    model = ScriptedModel(side_effect=lambda: coordinator.invalidate(reason="user_turn"))
    _register_story(service, model)

    snapshot = await service.execute(_story_command(project))
    assert snapshot.checkpoint is not None
    assert snapshot.checkpoint["kind"] == "rejected_draft"

    # The step in this fixture is a USER step (the command's actor is
    # "user"), so its draft is the user's business and must NOT land in her
    # private space -- that is the back-door rule of inner-life §9. Her own
    # draft goes there, and it carries the step it came from.
    store = InnerLifeStore(engine)
    assert await store.list_private() == [], (
        "用户自己的稿子不是她的心事（inner-life §9）"
    )
    async with engine.begin() as conn:
        await add_unfinished_draft_on(
            conn,
            actor="companion",
            content=DRAFT,
            kind="rejected_draft",
            source_step_id=snapshot.step_id,
        )
    thoughts = await store.list_private()
    assert len(thoughts) == 1, "她的半截稿进的是她的私密空间"
    assert thoughts[0]["kind"] == "draft"
    assert DRAFT in thoughts[0]["content"]
    assert thoughts[0]["source_step_id"] == snapshot.step_id, (
        "没有这条链接，来源被忘掉时她抽屉里那份稿子还在（P-42）"
    )

    class _Initiatives:
        def __init__(self) -> None:
            self.proposed: list[dict[str, Any]] = []
            self.payloads: list[dict[str, Any]] = []

        async def candidate_payloads(self, kind: str) -> list[dict[str, Any]]:
            return [p for p in self.payloads if p.get("kind") == kind]

        async def propose(self, *, kind, reason, payload, now, **kwargs):
            candidate = {
                "candidate_id": "c1",
                "kind": kind,
                "reason": reason,
                "payload": payload,
            }
            self.proposed.append(candidate)
            self.payloads.append({"kind": kind, **payload})
            return candidate

    initiatives = _Initiatives()
    report = await run_inner_share_producer(
        now=datetime.now(UTC), initiatives=initiatives, inner=store
    )
    assert report.proposed == 0, (
        "一段没写完的稿子不能被提成一句话：规格 §4.2 说它不当作成品喂回模型"
    )


# --- CP-02 consent 变化 ------------------------------------------------------------


async def test_a_consent_change_keeps_the_rejected_draft(engine, clock) -> None:  # type: ignore[no-untyped-def]
    """CP-02: a revoked-and-regranted consent refuses the commit, keeps the text."""

    activity, service, _budget, _coordinator = _kit(engine, clock)
    project = await _companion_project(activity)

    async def revoke_regrant() -> None:
        await activity.record_companion_consent("revoke")
        await activity.record_companion_consent("grant")

    model = ScriptedModel(side_effect=revoke_regrant)
    _register_story(service, model)

    snapshot = await service.execute(_story_command(project, key="cp-consent"))

    assert snapshot.reason_code == "consent_required"
    assert snapshot.phase == "cancelled"
    assert snapshot.checkpoint is not None
    assert snapshot.checkpoint["kind"] == "rejected_draft"
    assert snapshot.checkpoint["content"] == DRAFT


async def test_an_interrupted_step_of_hers_becomes_her_private_thought(
    engine, clock
) -> None:  # type: ignore[no-untyped-def]
    """P-38's link, on a REAL step of hers.

    The earlier chain test ran a USER step (that fixture's actor is "user"),
    so its draft never became hers -- correctly. This one runs a step of HERS
    (actor="companion", with a real source), lets the authority lapse under
    her while she writes (the person speaks, and the product preempts a
    running step -- desktop-companion §7), and asserts the draft lands in HER
    private space, linked to the step it came from.
    """
    from sora.inner.inner_life import InnerLifeStore

    activity, service, _budget, coordinator = _kit(engine, clock)
    cognition = CognitionStore(engine)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的桌边短篇", owner="companion")
    evidence = await cognition.append_evidence(
        content="她想写完那篇短篇的开头", source="user"
    )

    model = ScriptedModel(side_effect=lambda: coordinator.invalidate(reason="user_turn"))
    _register_story(service, model)

    snapshot = await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind="story",
            actor="companion",
            trigger="manual",
            idempotency_key="her-draft",
            expected_project_revision=int(project["revision"]),
            input_refs=[{"source_id": evidence}],
        )
    )
    assert snapshot.phase == "interrupted", (
        "the person spoke while she was writing: her step is preempted"
    )
    assert snapshot.checkpoint is not None
    assert snapshot.checkpoint["kind"] == "rejected_draft"
    assert snapshot.checkpoint["content"] == DRAFT

    store = InnerLifeStore(engine)
    thoughts = await store.list_private()
    assert len(thoughts) == 1, "她写到一半的东西进的是她的抽屉"
    assert thoughts[0]["kind"] == "draft"
    assert DRAFT in thoughts[0]["content"]
    assert thoughts[0]["source_step_id"] == snapshot.step_id, (
        "没有这条链接，来源被忘掉时她抽屉里那份稿子还在（P-42）"
    )


# --- CP-03 来源被遗忘：写面保留，读面遮蔽 --------------------------------------------


class ForgetDuringRun(LocalCurationExecutor):
    """Cites a source at dispatch, then the person forgets it before the commit."""

    kind = "memory_curation"

    def __init__(self, engine, assertion_id: str) -> None:  # type: ignore[no-untyped-def]
        super().__init__()
        self._engine = engine
        self._assertion_id = assertion_id

    async def run(self, *, command, project):  # type: ignore[no-untyped-def]
        await forget_assertion(self._engine, self._assertion_id, "mid-run")
        return "她写完了，但依据已经不在。"


async def test_a_forgotten_source_redacts_the_checkpoint(engine, clock) -> None:  # type: ignore[no-untyped-def]
    """CP-03: her visible output may not stand on sources the person removed."""

    activity, service, _budget, _coordinator = _kit(engine, clock)
    cognition = CognitionStore(engine)
    await activity.record_companion_consent("grant")
    project = await activity.create_story(title="她的桌边短篇", owner="companion")
    evidence = await cognition.append_evidence(content="她想写完那篇短篇的开头", source="user")
    assertion = await cognition.upsert_assertion(
        subject="user", predicate="goal", object="写完短篇", source_evidence_id=evidence
    )
    service.register_executor(ForgetDuringRun(engine, assertion.id))

    snapshot = await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind="memory_curation",
            actor="companion",
            trigger="manual",
            idempotency_key="cp-forgotten",
            expected_project_revision=int(project["revision"]),
            input_refs=({"source_id": evidence},),
        )
    )

    assert snapshot.reason_code == "source_invalidated"
    # The write face kept the text (auditability inside the ledger)…
    rows = await _attempt_rows(engine, snapshot.step_id)
    assert rows[0]["checkpoint_content"] == "她写完了，但依据已经不在。"
    # …but every read face redacts it while the source is gone.
    assert snapshot.checkpoint == {"kind": "rejected_draft", "redacted": "source_invalidated"}
    fetched = await service.get(str(project["project_id"]), snapshot.step_id)
    assert fetched.checkpoint == snapshot.checkpoint


# --- CP-04 派发前被拦：没有生成就没有检查点 -------------------------------------------


async def _accept_queued(engine, clock, service, command: StepCommand) -> tuple[str, str]:  # type: ignore[no-untyped-def]
    """Accept a step the way ``execute`` does, leaving it queued and undispatched."""

    step_id = str(uuid.uuid4())
    attempt_id = str(uuid.uuid4())
    now = service._now_iso()  # noqa: SLF001 - test introspection
    async with engine.begin() as conn:
        stamp = await service._capture_authority(conn, command)  # noqa: SLF001
        await conn.execute(
            text(
                """
                INSERT INTO activity_steps
                    (step_id, project_id, owner, actor, activity_kind, trigger,
                     idempotency_key, request_digest, expected_project_revision,
                     input_refs_json, created_at)
                VALUES (:sid, :pid, 'shared', :actor, :kind, :trigger,
                        :key, :digest, :revision, :refs, :ts)
                """
            ),
            {
                "sid": step_id,
                "pid": command.project_id,
                "actor": command.actor,
                "kind": command.activity_kind,
                "trigger": command.trigger,
                "key": command.idempotency_key,
                "digest": command.digest(),
                "revision": command.expected_project_revision,
                "refs": "[]",
                "ts": now,
            },
        )
        await conn.execute(
            text(
                """
                INSERT INTO activity_attempts
                    (attempt_id, step_id, attempt_no, phase, authority_stamp,
                     runtime_instance_id, expected_project_revision, state_seq, created_at)
                VALUES (:aid, :sid, 1, 'queued', :stamp, :rid, :revision, 1, :ts)
                """
            ),
            {
                "aid": attempt_id,
                "sid": step_id,
                "stamp": stamp.to_json(),
                "rid": RUNTIME_ID,
                "revision": command.expected_project_revision,
                "ts": now,
            },
        )
    return step_id, attempt_id


async def test_preemption_before_dispatch_leaves_no_checkpoint(engine, clock) -> None:  # type: ignore[no-untyped-def]
    """CP-04: nothing was generated, so nothing may be shown."""

    activity, service, _budget, coordinator = _kit(engine, clock)
    project = await activity.create_story(title="片段集", owner="shared")
    ran = {"value": False}

    class NeverRuns(LocalCurationExecutor):
        kind = "memory_curation"

        async def run(self, *, command, project):  # type: ignore[no-untyped-def]
            ran["value"] = True
            return "不该写出来"

    service.register_executor(NeverRuns())
    step_id, attempt_id = await _accept_queued(
        engine,
        clock,
        service,
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind="memory_curation",
            actor="user",
            trigger="manual",
            idempotency_key="cp-pre-dispatch",
            expected_project_revision=int(project["revision"]),
        ),
    )
    await coordinator.invalidate(reason="user_turn")

    snapshot = await service._run_attempt(attempt_id)  # noqa: SLF001 - the guarded window

    assert snapshot.phase == "interrupted"
    assert snapshot.reason_code == "foreground_preempted"
    assert ran["value"] is False, "派发前被拦下就不能调用执行器"
    assert snapshot.checkpoint is None
    rows = await _attempt_rows(engine, step_id)
    assert rows[0]["checkpoint_kind"] is None


# --- CP-05 执行器抛错：有半截文本才留 ------------------------------------------------


class RaisingExecutor(LocalCurationExecutor):
    kind = "memory_curation"

    def __init__(self, *, partial: str | None = None) -> None:
        super().__init__()
        self._partial = partial

    async def run(self, *, command, project):  # type: ignore[no-untyped-def]
        exc = RuntimeError("boom")
        if self._partial is not None:
            exc.partial_output = self._partial  # type: ignore[attr-defined]
        raise exc


async def test_an_error_without_partial_output_has_no_checkpoint(engine, clock) -> None:  # type: ignore[no-untyped-def]
    """CP-05a: the port contract is optional; absent means fail closed to None."""

    activity, service, _budget, _coordinator = _kit(engine, clock)
    project = await activity.create_story(title="片段集", owner="shared")
    service.register_executor(RaisingExecutor())

    snapshot = await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind="memory_curation",
            actor="user",
            trigger="manual",
            idempotency_key="cp-raise-bare",
            expected_project_revision=int(project["revision"]),
        )
    )

    assert snapshot.phase == "failed"
    assert snapshot.reason_code == "provider_failed"
    assert snapshot.checkpoint is None


async def test_an_error_carrying_partial_output_keeps_it(engine, clock) -> None:  # type: ignore[no-untyped-def]
    """CP-05b: whatever the executor honestly reports as generated is kept."""

    activity, service, _budget, _coordinator = _kit(engine, clock)
    project = await activity.create_story(title="片段集", owner="shared")
    service.register_executor(RaisingExecutor(partial="生成到一半。"))

    snapshot = await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind="memory_curation",
            actor="user",
            trigger="manual",
            idempotency_key="cp-raise-partial",
            expected_project_revision=int(project["revision"]),
        )
    )

    assert snapshot.phase == "failed"
    assert snapshot.checkpoint is not None
    assert snapshot.checkpoint["kind"] == "partial_output"
    assert snapshot.checkpoint["content"] == "生成到一半。"


# --- CP-06 截止时间：半截生成留下 ----------------------------------------------------


async def test_a_deadline_keeps_the_partial_generation(engine, clock) -> None:  # type: ignore[no-untyped-def]
    """CP-06: the request was billed; the cut-off text is the person's to see."""

    activity, service, _budget, _coordinator = _kit(engine, clock)
    project = await _companion_project(activity)
    model = ScriptedModel(text_out="第一段已经写出来了。", slow=True)
    _register_story(service, model, deadline_s=0.05)

    snapshot = await service.execute(_story_command(project, key="cp-deadline"))

    assert snapshot.reason_code == "deadline_exceeded"
    assert snapshot.checkpoint is not None
    assert snapshot.checkpoint["kind"] == "partial_output"
    assert snapshot.checkpoint["content"] == "第一段已经写出来了。"
    assert snapshot.checkpoint["truncated"] is False


# --- CP-07 retry 不消费检查点 -------------------------------------------------------


async def test_retry_never_consumes_the_checkpoint(engine, clock) -> None:  # type: ignore[no-untyped-def]
    """CP-07: the old attempt keeps its text; the new attempt starts empty."""

    activity, service, _budget, _coordinator = _kit(engine, clock)
    project = await _companion_project(activity)
    preempted = {"done": False}

    async def preempt_once() -> None:
        if not preempted["done"]:
            preempted["done"] = True
            await _coordinator.invalidate(reason="user_turn")

    model = ScriptedModel(side_effect=preempt_once)
    _register_story(service, model)
    first = await service.execute(_story_command(project, key="cp-retry"))
    assert first.checkpoint is not None and first.checkpoint["kind"] == "rejected_draft"

    second = await service.retry(
        str(project["project_id"]),
        first.step_id,
        expected_attempt_id=str(first.attempt_id),
        retry_key="r1",
    )

    assert model.calls == 2, "retry 是一次新的真实执行"
    assert second.phase == "succeeded"
    assert second.completed_artifact_id is not None
    assert second.checkpoint is None
    rows = await _attempt_rows(engine, first.step_id)
    assert rows[0]["checkpoint_kind"] == "rejected_draft", "老尝试的检查点原样保留"
    assert rows[1]["checkpoint_kind"] is None
    # The first call may have been billed: its units stay unknown, never reused.
    async with engine.connect() as conn:
        old_states = {
            str(row[0])
            for row in (
                await conn.execute(
                    text(
                        "SELECT accounting_state FROM activity_budget_entries "
                        "WHERE attempt_id = :aid"
                    ),
                    {"aid": str(first.attempt_id)},
                )
            ).all()
        }
    assert old_states == {UNKNOWN}, "被丢弃的第一次调用：记账必须停在 unknown"


# --- CP-08 有界 --------------------------------------------------------------------


async def test_a_huge_draft_is_bounded(engine, clock) -> None:  # type: ignore[no-untyped-def]
    """CP-08: one paid-for draft cannot become an unbounded blob in the ledger."""

    activity, service, _budget, coordinator = _kit(engine, clock)
    project = await _companion_project(activity)
    big = "长" * (STEP_CHECKPOINT_MAX_CHARS + 1000)
    model = ScriptedModel(
        text_out=big, side_effect=lambda: coordinator.invalidate(reason="user_turn")
    )
    _register_story(service, model)

    snapshot = await service.execute(_story_command(project, key="cp-huge"))

    assert snapshot.checkpoint is not None
    assert snapshot.checkpoint["truncated"] is True
    assert len(snapshot.checkpoint["content"]) == STEP_CHECKPOINT_MAX_CHARS
    rows = await _attempt_rows(engine, snapshot.step_id)
    assert rows[0]["checkpoint_truncated"] == 1
    assert len(str(rows[0]["checkpoint_content"])) == STEP_CHECKPOINT_MAX_CHARS


# --- CP-09 被拒的提交不是成功 ---------------------------------------------------------


async def test_a_refused_commit_is_not_a_success_for_observers(engine, clock) -> None:  # type: ignore[no-untyped-def]
    """CP-09: a checkpoint is visibility, not promotion -- no observer, no fact."""

    activity, service, _budget, coordinator = _kit(engine, clock)
    project = await _companion_project(activity)
    seen: list[Any] = []

    async def spy(snapshot: Any) -> None:
        seen.append(snapshot)

    service.set_success_observer(spy)
    model = ScriptedModel(side_effect=lambda: coordinator.invalidate(reason="user_turn"))
    _register_story(service, model)

    snapshot = await service.execute(_story_command(project, key="cp-observer"))

    assert snapshot.checkpoint is not None
    assert seen == [], "被拒的提交绝不能触发成功观察者（反思候选）"


# --- CP-12 广播之前候选已经写进去 -----------------------------------------------------


async def test_the_candidate_is_recorded_before_the_step_is_broadcast(engine, clock) -> None:  # type: ignore[no-untyped-def]
    """收到 `project.step.state` 的窗口会重读一次复查队列。

    那一次读必须已经能看到这一步的候选，否则队列空着等下一个步骤事件（实测：
    广播先发、候选后写，复查面板 30 秒没有候选）。所以观察者先跑，广播后发。
    """

    activity, service, _budget, _coordinator = _kit(engine, clock)
    project = await _companion_project(activity)
    order: list[str] = []

    async def observer(snapshot: Any) -> None:
        order.append("candidate")

    async def emitter(type_: str, payload: Any) -> None:
        assert type_ == "project.step.state"
        order.append("broadcast")

    service.set_success_observer(observer)
    service.set_emitter(emitter)
    _register_story(service, ScriptedModel())
    await service.execute(_story_command(project, key="cp-order"))

    assert order == ["candidate", "broadcast"], (
        "广播不能跑到候选前面：收到广播的窗口那一次重读会读不到候选"
    )


# --- CP-10 运行中取消 ----------------------------------------------------------------


async def test_cancel_mid_run_keeps_a_checkpoint_and_never_revives(  # type: ignore[no-untyped-def]
    engine, clock
) -> None:
    """CP-10: she said stop; the text stays visible, the step stays cancelled."""

    activity, service, _budget, _coordinator = _kit(engine, clock)
    project = await _companion_project(activity)

    async def cancel_it() -> None:
        async with engine.connect() as conn:
            sid = (
                await conn.execute(
                    text("SELECT step_id FROM activity_steps ORDER BY created_at DESC LIMIT 1")
                )
            ).scalar_one()
        await service.cancel(str(project["project_id"]), str(sid))

    model = ScriptedModel(side_effect=cancel_it)
    _register_story(service, model)

    snapshot = await service.execute(_story_command(project, key="cp-cancel"))

    assert snapshot.phase == "cancelled"
    assert snapshot.reason_code == "cancelled"
    assert snapshot.checkpoint is not None
    assert snapshot.checkpoint["kind"] == "rejected_draft"
    assert snapshot.checkpoint["content"] == DRAFT
    # Cancel never revives: the checkpoint is a read face, not a resume point.
    with pytest.raises(StepError) as raised:
        await service.retry(
            str(project["project_id"]),
            snapshot.step_id,
            expected_attempt_id=str(snapshot.attempt_id),
            retry_key="r-nope",
        )
    assert raised.value.code == "cancelled"


# --- CP-11 schema 与成功路径 ----------------------------------------------------------


async def test_the_checkpoint_columns_are_real_schema(engine) -> None:  # type: ignore[no-untyped-def]
    """CP-11: migration 0039 adds columns, and they are queryable as such."""

    assert "0039_step_checkpoint" in MIGRATION_IDS
    async with engine.connect() as conn:
        cols = {
            str(row[1])
            for row in (await conn.execute(text("PRAGMA table_info(activity_attempts)"))).all()
        }
    assert {
        "checkpoint_kind",
        "checkpoint_content",
        "checkpoint_truncated",
        "checkpoint_at",
    } <= cols


async def test_a_committed_success_has_no_checkpoint(engine, clock) -> None:  # type: ignore[no-untyped-def]
    """The success path is untouched: a committed artifact needs no shadow copy."""

    activity, service, _budget, _coordinator = _kit(engine, clock)
    project = await activity.create_story(title="片段集", owner="shared")
    service.register_executor(LocalCurationExecutor())

    snapshot = await service.execute(
        StepCommand(
            project_id=str(project["project_id"]),
            activity_kind="memory_curation",
            actor="user",
            trigger="manual",
            idempotency_key="cp-success",
            expected_project_revision=int(project["revision"]),
        )
    )

    assert snapshot.phase == "succeeded", snapshot.reason_code
    assert snapshot.checkpoint is None
    rows = await _attempt_rows(engine, snapshot.step_id)
    assert rows[0]["checkpoint_kind"] is None
