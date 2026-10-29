"""Evaluate the real typed shared-project lifecycle against SQLite.

The evaluator is offline and deterministic.  It exercises the same
``ActivityStore`` and migration path used by Core, while emitting only
content-free check labels and aggregate metrics.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from sora.scratch import pin_scratch_root_or_force

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

DATASET_PATH = ROOT.parent / "evals" / "shared_project_lifecycle_v1.json"


def _check(check_id: str, passed: bool, expected: str, actual: str) -> dict[str, Any]:
    return {
        "id": check_id,
        "passed": bool(passed),
        "expected": expected,
        "actual": actual,
    }


def _failed_observation(case: Any, error_type: str) -> dict[str, Any]:
    from sora.application.shared_project_eval import SHARED_PROJECT_LIFECYCLE_CHECKS

    return {
        "id": case.id,
        "scenario": case.scenario,
        "checks": [
            _check(check_id, False, "pass", f"exception:{error_type}")
            for check_id in sorted(SHARED_PROJECT_LIFECYCLE_CHECKS[case.scenario])
        ],
    }


async def _evaluate_case(case: Any, db_path: Path) -> dict[str, Any]:
    from sora.application.activity import ActivityStore
    from sora.store import apply_migrations, create_engine, dispose_engine

    engine = await create_engine(db_path)
    await apply_migrations(engine)
    activity = ActivityStore(engine)
    try:
        if case.scenario == "create_and_resume":
            project = await activity.create_story(
                title="评测项目",
                shared_goal="完成第一章",
                source_evidence_id="evidence:create",
            )
            project_id = project["project_id"]
            await activity.append_contribution(
                project_id=project_id,
                author="user",
                content="第一章正文",
                source_evidence_id="evidence:artifact",
            )
            await activity.set_next_step(
                project_id,
                text_content="用户选择第二章视角",
                status="waiting",
                waiting_on="user",
                source_evidence_id="evidence:next",
            )
            paused = await activity.set_status(project_id, "paused")
            resumed = await activity.set_status(project_id, "active")
            restored_next_step = bool(
                resumed
                and resumed["next_step"]
                and resumed["next_step"]["waiting_on"] == "user"
            )
            return {
                "id": case.id,
                "scenario": case.scenario,
                "checks": [
                    _check(
                        "project_created",
                        project["current_version"] == 0,
                        "new project at version zero",
                        "created" if project["current_version"] == 0 else "unexpected",
                    ),
                    _check(
                        "paused_state_persisted",
                        paused is not None and paused["status"] == "paused",
                        "paused",
                        "paused" if paused and paused["status"] == "paused" else "other",
                    ),
                    _check(
                        "resume_restores_next_step",
                        resumed is not None
                        and resumed["next_step"] is not None
                        and resumed["next_step"]["waiting_on"] == "user",
                        "waiting on user",
                        "restored"
                        if restored_next_step
                        else "missing",
                    ),
                    _check(
                        "resume_restores_artifact",
                        resumed is not None
                        and resumed["current_version"] == 1
                        and bool(resumed["artifacts"]),
                        "artifact version one restored",
                        "restored"
                        if resumed and resumed["current_version"] == 1 and resumed["artifacts"]
                        else "missing",
                    ),
                ],
            }

        if case.scenario == "evidence_completion":
            project = await activity.create_story(title="证据项目")
            result = await activity.append_contribution(
                project_id=project["project_id"],
                author="companion",
                content="真实完成的产物",
                status="completed",
                source_evidence_id="evidence:tool-result",
            )
            contribution = result["contributions"][0] if result else {}
            artifact = result["artifacts"][-1] if result else {}
            return {
                "id": case.id,
                "scenario": case.scenario,
                "checks": [
                    _check(
                        "completed_contribution_has_evidence",
                        contribution.get("status") == "completed"
                        and contribution.get("source_evidence_id") == "evidence:tool-result",
                        "completed contribution has evidence",
                        "present"
                        if contribution.get("status") == "completed"
                        and contribution.get("source_evidence_id") == "evidence:tool-result"
                        else "missing",
                    ),
                    _check(
                        "completed_artifact_has_evidence",
                        artifact.get("status") == "completed"
                        and artifact.get("source_evidence_id") == "evidence:tool-result",
                        "completed artifact has evidence",
                        "present"
                        if artifact.get("status") == "completed"
                        and artifact.get("source_evidence_id") == "evidence:tool-result"
                        else "missing",
                    ),
                    _check(
                        "actor_is_preserved",
                        contribution.get("actor") == "companion"
                        and artifact.get("actor") == "companion",
                        "companion actor",
                        "preserved"
                        if contribution.get("actor") == "companion"
                        and artifact.get("actor") == "companion"
                        else "other",
                    ),
                ],
            }

        if case.scenario == "unexecuted_companion_not_complete":
            project = await activity.create_story(title="诚实边界")
            proposal = await activity.append_contribution(
                project_id=project["project_id"],
                author="companion",
                content="计划做但还没有执行",
                status="proposed",
            )
            rejected = False
            try:
                await activity.append_contribution(
                    project_id=project["project_id"],
                    author="companion",
                    content="假装已经完成",
                    status="completed",
                )
            except ValueError:
                rejected = True
            return {
                "id": case.id,
                "scenario": case.scenario,
                "checks": [
                    _check(
                        "completion_without_evidence_rejected",
                        rejected,
                        "completion rejected",
                        "rejected" if rejected else "accepted",
                    ),
                    _check(
                        "proposal_remains_non_completed",
                        bool(proposal)
                        and proposal["contributions"][0]["status"] == "proposed",
                        "proposal status preserved",
                        "proposed"
                        if proposal and proposal["contributions"][0]["status"] == "proposed"
                        else "completed_or_missing",
                    ),
                ],
            }

        if case.scenario == "decision_question_next_step":
            project = await activity.create_story(title="取舍项目")
            project_id = project["project_id"]
            await activity.add_question(project_id, "选择哪条线？")
            decision = await activity.add_decision(
                project_id,
                question="选择哪条线？",
                selected_option="A",
                source_evidence_id="evidence:decision",
            )
            step = await activity.set_next_step(
                project_id,
                text_content="等待用户确认",
                status="waiting",
                waiting_on="user",
                source_evidence_id="evidence:next",
            )
            restored = await activity.get_project(project_id)
            decision_restored = bool(
                restored
                and restored["decisions"]
                and restored["decisions"][0]["decision_id"] == decision["decision_id"]
            )
            waiting_for_user = step["status"] == "waiting" and step["waiting_on"] == "user"
            return {
                "id": case.id,
                "scenario": case.scenario,
                "checks": [
                    _check(
                        "question_is_open",
                        bool(restored and len(restored["open_questions"]) == 1),
                        "one open question",
                        "open" if restored and len(restored["open_questions"]) == 1 else "missing",
                    ),
                    _check(
                        "decision_is_recorded",
                        decision_restored,
                        "decision recorded",
                        "recorded"
                        if decision_restored
                        else "missing",
                    ),
                    _check(
                        "next_step_waiting_on_is_explicit",
                        waiting_for_user,
                        "waiting on user",
                        "explicit" if waiting_for_user else "implicit",
                    ),
                ],
            }

        if case.scenario == "bounded_history":
            project = await activity.create_story(title="长历史")
            project_id = project["project_id"]
            for index in range(25):
                await activity.append_contribution(
                    project_id=project_id,
                    author="user",
                    content=f"版本 {index}",
                )
            view = await activity.get_project(project_id, artifact_limit=3)
            await dispose_engine(engine)
            engine = await create_engine(db_path)
            await apply_migrations(engine)
            restored = await ActivityStore(engine).get_project(project_id, artifact_limit=2)
            bounded_count_complete = bool(
                view
                and view["artifact_count"] == 25
                and view["has_more_artifacts"]
            )
            return {
                "id": case.id,
                "scenario": case.scenario,
                "checks": [
                    _check(
                        "bounded_versions_returned",
                        view is not None and len(view["artifacts"]) == 3,
                        "three versions",
                        "bounded" if view and len(view["artifacts"]) == 3 else "unbounded",
                    ),
                    _check(
                        "artifact_count_is_complete",
                        bounded_count_complete,
                        "count 25 with more history",
                        "complete" if bounded_count_complete else "incomplete",
                    ),
                    _check(
                        "latest_version_restored",
                        restored is not None and restored["current_version"] == 25,
                        "version 25 after restart",
                        "restored" if restored and restored["current_version"] == 25 else "other",
                    ),
                ],
            }

        if case.scenario == "agreement_supersede":
            old = await activity.propose_agreement(
                text_content="旧约定",
                source_evidence_id="evidence:old",
            )
            result = await activity.supersede_agreement(
                old["agreement_id"],
                new_text="新约定",
                source_evidence_id="evidence:new",
            )
            active = await activity.active_agreements()
            current_only = [item["text"] for item in active] == ["新约定"]
            revision_present = bool(
                active and isinstance(active[0]["revision"], int)
            )
            return {
                "id": case.id,
                "scenario": case.scenario,
                "checks": [
                    _check(
                        "replacement_created",
                        result["status"] == "superseded" and bool(result["new_id"]),
                        "replacement created",
                        "created" if result["new_id"] else "missing",
                    ),
                    _check(
                        "stale_agreement_not_active",
                        [item["text"] for item in active] == ["新约定"],
                        "only replacement active",
                        "current_only" if current_only else "stale",
                    ),
                    _check(
                        "agreement_revision_is_present",
                        bool(active) and isinstance(active[0]["revision"], int),
                        "integer revision",
                        "present" if revision_present else "missing",
                    ),
                ],
            }

        if case.scenario == "forget_source_propagation":
            from sora.application.life import InitiativeStore
            from sora.cognition.episode import EpisodeStore
            from sora.cognition.lifecycle import forget_assertion
            from sora.cognition.store import CognitionStore

            cognition = CognitionStore(engine)
            episodes = EpisodeStore(engine)
            initiatives = InitiativeStore(engine)
            evidence_id = await cognition.append_evidence(
                content="项目来源",
                source="shared_project_lifecycle_eval",
            )
            assertion = await cognition.upsert_assertion(
                subject="user",
                predicate="likes",
                object="项目来源",
                source_evidence_id=evidence_id,
            )
            if assertion is None:
                raise RuntimeError("evaluation assertion was not created")
            project = await activity.create_story(
                title="待遗忘项目",
                source_evidence_id=evidence_id,
            )
            project_id = project["project_id"]
            await activity.append_contribution(
                project_id=project_id,
                author="user",
                content="待遗忘产物",
                source_evidence_id=evidence_id,
            )
            await activity.propose_agreement(
                text_content="待遗忘约定",
                source_evidence_id=evidence_id,
            )
            candidate = await initiatives.propose(
                kind="project_follow_up",
                reason="待遗忘主动候选",
                payload={"project_id": project_id},
                source_evidence_id=evidence_id,
            )
            episode = await episodes.create_episode(
                title="待遗忘经历",
                evidence_refs=[f"evidence:{evidence_id}"],
                summary="待遗忘摘要",
                activity_id=project_id,
            )
            if not await forget_assertion(engine, assertion.id, "evaluation_forget"):
                raise RuntimeError("evaluation forget was rejected")
            restored = await activity.get_project(project_id)
            active_agreements = await activity.active_agreements()
            proposed_initiatives = await initiatives.list_proposed()
            restored_episode = await episodes.get_episode(episode_id=episode["episode_id"])
            from sqlalchemy import text

            async with engine.connect() as conn:
                initiative_state = (
                    await conn.execute(
                        text(
                            "SELECT state FROM initiative_candidates "
                            "WHERE candidate_id = :id"
                        ),
                        {"id": candidate["candidate_id"]},
                    )
                ).scalar_one()
            return {
                "id": case.id,
                "scenario": case.scenario,
                "checks": [
                    _check(
                        "project_invalidated",
                        restored is not None and restored["status"] == "invalidated",
                        "project invalidated",
                        "invalidated"
                        if restored and restored["status"] == "invalidated"
                        else "active",
                    ),
                    _check(
                        "project_artifacts_hidden",
                        restored is not None and not restored["artifacts"],
                        "project artifacts hidden",
                        "hidden" if restored and not restored["artifacts"] else "visible",
                    ),
                    _check(
                        "episode_invalidated",
                        restored_episode is not None
                        and restored_episode["status"] == "invalidated",
                        "episode invalidated",
                        "invalidated"
                        if restored_episode and restored_episode["status"] == "invalidated"
                        else "active",
                    ),
                    _check(
                        "agreement_invalidated",
                        not active_agreements
                        and not await activity.active_agreements(for_model=True),
                        "agreement absent from active views",
                        "absent" if not active_agreements else "active",
                    ),
                    _check(
                        "initiative_cancelled",
                        not proposed_initiatives
                        and initiative_state == "cancelled",
                        "initiative removed from proposed view",
                        "hidden" if not proposed_initiatives else "proposed",
                    ),
                ],
            }

        if case.scenario == "initiative_preemption":
            import asyncio

            from sqlalchemy import text

            from sora.application.conversation import ConversationStore
            from sora.application.life import InitiativeStore
            from sora.ports.model import ModelChunk
            from sora.runtime.runs import RunController

            class _StandInModel:
                profile_id = "offline-v1"
                supports_tools = False

                async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
                    del kwargs
                    yield ModelChunk(text="好的，你说。", done=True)

            async def _emit(_kind: str, _payload: dict[str, object]) -> None:
                return None

            initiatives = InitiativeStore(engine)
            candidate = await initiatives.propose(
                kind="project_follow_up",
                reason="用户开口前的主动候选",
            )
            store = ConversationStore(engine)
            controller = RunController(store, _StandInModel(), _emit, initiatives=initiatives)
            try:
                started = await controller.send(
                    conversation_id=None, text="我先说件事"
                )
                active = controller._active.get(started["run_id"])
                if active is not None:
                    await asyncio.wait_for(active.task, timeout=10)
            finally:
                for run_id in list(controller._active):
                    await controller.cancel(run_id)

            async with engine.connect() as conn:
                gate_row = (
                    await conn.execute(
                        text(
                            "SELECT state, preempt_count FROM initiative_candidates "
                            "WHERE candidate_id = :id"
                        ),
                        {"id": candidate["candidate_id"]},
                    )
                ).first()
            deferred = gate_row is not None and gate_row[0] == "deferred"
            preempt_count = int(gate_row[1]) if gate_row is not None else 0
            return {
                "id": case.id,
                "scenario": case.scenario,
                "checks": [
                    _check(
                        "candidate_deferred_by_user_turn",
                        deferred,
                        "candidate deferred after user turn",
                        "deferred" if deferred else "untouched",
                    ),
                    _check(
                        "preempt_count_recorded",
                        preempt_count == 1,
                        "preempt count recorded",
                        str(preempt_count),
                    ),
                    _check(
                        "proposed_view_empty_after_turn",
                        not await initiatives.list_proposed(),
                        "proposed view empty after turn",
                        "empty" if not await initiatives.list_proposed() else "proposed",
                    ),
                    _check(
                        "candidate_not_lost_for_later_surfacing",
                        gate_row is not None,
                        "candidate row retained for later surfacing",
                        "retained" if gate_row is not None else "missing",
                    ),
                ],
            }

        if case.scenario == "initiative_multi_day_timeline":
            from datetime import UTC, datetime, timedelta

            from sora.application.life import InitiativeArbiter, InitiativeStore

            initiatives = InitiativeStore(engine)
            # Two-day window with a strict 2-per-day budget and 22:00 quiet
            # start, all judged in the machine's local wall clock like the
            # runtime does. Candidates get a 3-day expiry so they outlive the
            # timeline.
            arbiter = InitiativeArbiter(daily_budget=2, quiet_start_hour=22, quiet_end_hour=7)

            def _local(hour: int, day: int = 0, minute: int = 0) -> datetime:
                """A UTC instant whose LOCAL wall clock reads `hour` on `day`."""

                anchor = datetime.now(UTC).astimezone()
                naive_local = anchor.replace(
                    hour=hour, minute=minute, second=0, microsecond=0
                ) + timedelta(days=day)
                return naive_local.astimezone(UTC)

            morning = _local(10)  # day 0, 10:00 local — inside the allowed window
            late_evening = _local(23, day=0)  # day 0, 23:00 local — quiet hours
            next_morning = _local(9, day=1)  # day 1, 09:00 local — budget reset

            night_candidate = await initiatives.propose(
                kind="care",
                reason="夜间候选",
                now=morning - timedelta(hours=2),
                expires_in=timedelta(days=3),
            )
            first = await initiatives.propose(
                kind="follow_up", reason="首日候选 1", now=morning, expires_in=timedelta(days=3)
            )
            second = await initiatives.propose(
                kind="follow_up", reason="首日候选 2", now=morning, expires_in=timedelta(days=3)
            )
            third = await initiatives.propose(
                kind="follow_up", reason="首日候选 3", now=morning, expires_in=timedelta(days=3)
            )

            night = await initiatives.arbitrate(
                night_candidate["candidate_id"], arbiter=arbiter, now=late_evening
            )
            surface_1 = await initiatives.arbitrate(
                first["candidate_id"], arbiter=arbiter, now=morning
            )
            surface_2 = await initiatives.arbitrate(
                second["candidate_id"], arbiter=arbiter, now=morning + timedelta(minutes=45)
            )
            excess = await initiatives.arbitrate(
                third["candidate_id"], arbiter=arbiter, now=morning + timedelta(minutes=90)
            )
            next_day = await initiatives.arbitrate(
                third["candidate_id"], arbiter=arbiter, now=next_morning
            )

            # Preemption and recovery: user turn defers the surfaced candidate,
            # the arbiter may resurface it once the cooldown passes.
            deferred_count = await initiatives.preempt_pending()
            resurfaced = await initiatives.arbitrate(
                second["candidate_id"],
                arbiter=arbiter,
                now=next_morning + timedelta(hours=1),
            )

            return {
                "id": case.id,
                "scenario": case.scenario,
                "checks": [
                    _check(
                        "quiet_hours_block_night_surface",
                        (night.allowed, night.reason) == (False, "quiet_hours"),
                        "late-evening candidate held by quiet hours",
                        "quiet_hours" if night.reason == "quiet_hours" else night.reason,
                    ),
                    _check(
                        "daytime_surface_within_budget_allowed",
                        surface_1.allowed and surface_2.allowed,
                        "first two daytime candidates surface",
                        "allowed" if surface_1.allowed and surface_2.allowed else "held",
                    ),
                    _check(
                        "daily_budget_blocks_same_day_excess",
                        (excess.allowed, excess.reason) == (False, "daily_budget"),
                        "third same-day candidate held by budget",
                        "daily_budget" if excess.reason == "daily_budget" else excess.reason,
                    ),
                    _check(
                        "quiet_hours_block_late_evening_surface",
                        (night.allowed, night.reason) == (False, "quiet_hours"),
                        "23:00 local still held after daytime budget spent",
                        "quiet_hours" if night.reason == "quiet_hours" else night.reason,
                    ),
                    _check(
                        "budget_resets_next_morning",
                        next_day.allowed,
                        "day-2 candidate surfaces after budget reset",
                        "allowed" if next_day.allowed else next_day.reason,
                    ),
                    _check(
                        "preempted_candidate_resurfaces_after_user_turn",
                        deferred_count >= 1 and resurfaced.allowed,
                        "preempted candidate defers then resurfaces",
                        "resurfaced"
                        if deferred_count >= 1 and resurfaced.allowed
                        else f"deferred={deferred_count},resurface={resurfaced.reason}",
                    ),
                ],
            }

        if case.scenario == "companion_consent_gate":
            from sora.application.shared_project import normalize_owner

            denied = False
            try:
                await activity.create_story(
                    title="未经同意的项目", owner="companion"
                )
            except ValueError:
                denied = True
            consented = await activity.record_companion_consent(
                "grant", source_evidence_id="evidence:consent"
            )
            project = await activity.create_story(
                title="她的起名练习",
                shared_goal="每天一个候选名，附一句取舍理由",
                owner="companion",
                source_evidence_id="evidence:create",
            )
            joint = await activity.create_story(title="共同的周末计划")
            listed_all = await activity.list_projects()
            listed_shared = await activity.list_projects(owner="shared")
            listed_companion = await activity.list_projects(owner="companion")
            separated = (
                [item["project_id"] for item in listed_companion]
                == [project["project_id"]]
                and [item["project_id"] for item in listed_shared]
                == [joint["project_id"]]
                and len(listed_all) == 2
            )
            normalize_owner(project["owner"])
            return {
                "id": case.id,
                "scenario": case.scenario,
                "checks": [
                    _check(
                        "consent_default_closed",
                        denied and consented["last_action"] == "grant",
                        "creation denied before grant, allowed after",
                        "gated"
                        if denied and consented["consented"]
                        else "ungated",
                    ),
                    _check(
                        "grant_enables_creation",
                        project["status"] == "active",
                        "companion-owned project created after consent",
                        "created" if project["status"] == "active" else "missing",
                    ),
                    _check(
                        "owner_recorded",
                        project["owner"] == "companion",
                        "owner column says companion",
                        "companion" if project["owner"] == "companion" else "other",
                    ),
                    _check(
                        "listing_separates_owners",
                        separated,
                        "owner filter splits the listing",
                        "separated" if separated else "mixed",
                    ),
                ],
            }

        if case.scenario == "companion_revoke_stops_writes":
            await activity.record_companion_consent("grant")
            project = await activity.create_story(
                title="撤销前已存在的作品", owner="companion"
            )
            project_id = project["project_id"]
            await activity.record_companion_consent(
                "revoke", source_evidence_id="evidence:revoke"
            )
            blocked = False
            try:
                await activity.append_contribution(
                    project_id=project_id,
                    author="companion",
                    content="撤销后还想继续写",
                )
            except ValueError:
                blocked = True
            still_user = await activity.append_contribution(
                project_id=project_id,
                author="user",
                content="用户仍然可以留言",
            )
            readable = await activity.get_project(project_id)
            return {
                "id": case.id,
                "scenario": case.scenario,
                "checks": [
                    _check(
                        "revoke_blocks_companion_write",
                        blocked,
                        "companion write rejected after revoke",
                        "blocked" if blocked else "allowed",
                    ),
                    _check(
                        "user_write_unaffected",
                        bool(still_user) and still_user["current_version"] == 1,
                        "user contribution recorded",
                        "recorded" if still_user else "missing",
                    ),
                    _check(
                        "project_still_readable",
                        readable is not None and readable["status"] == "active",
                        "project remains a readable record",
                        "readable" if readable else "gone",
                    ),
                ],
            }

        if case.scenario == "companion_restart_resume":
            await activity.record_companion_consent("grant")
            project = await activity.create_story(
                title="跨重启的短故事", owner="companion"
            )
            project_id = project["project_id"]
            finished = await activity.append_contribution(
                project_id=project_id,
                author="companion",
                content="第一章：她给故事起了名字",
                status="completed",
                source_evidence_id="evidence:tool-result",
            )
            await activity.set_next_step(
                project_id,
                text_content="写第二章开头",
                status="ready",
                source_evidence_id="evidence:next",
            )
            await dispose_engine(engine)
            engine = await create_engine(db_path)
            await apply_migrations(engine)
            restored = await ActivityStore(engine).get_project(project_id)
            return {
                "id": case.id,
                "scenario": case.scenario,
                "checks": [
                    _check(
                        "companion_artifact_has_evidence",
                        bool(finished)
                        and finished["artifacts"][0]["source_evidence_id"]
                        == "evidence:tool-result"
                        and finished["artifacts"][0]["actor"] == "companion",
                        "completed artifact keeps its evidence and actor",
                        "kept" if finished and finished["artifacts"] else "lost",
                    ),
                    _check(
                        "next_step_restored_after_restart",
                        bool(restored)
                        and restored["next_step"] is not None
                        and restored["next_step"]["status"] == "ready",
                        "next step survives the restart",
                        "restored"
                        if restored and restored["next_step"]
                        else "missing",
                    ),
                    _check(
                        "owner_restored_after_restart",
                        restored is not None and restored["owner"] == "companion",
                        "owner survives the restart",
                        "companion"
                        if restored and restored["owner"] == "companion"
                        else "other",
                    ),
                ],
            }

        if case.scenario == "due_intention_producer":
            from datetime import UTC, datetime, timedelta

            from sora.application.life import InitiativeStore
            from sora.application.life_loop import run_life_producers
            from sora.cognition.lifecycle import forget_assertion
            from sora.cognition.prospective import ProspectiveStore
            from sora.cognition.store import CognitionStore

            initiatives = InitiativeStore(engine)
            activity_intentions = ProspectiveStore(engine)
            cognition = CognitionStore(engine)
            evidence_id = await cognition.append_evidence(
                content="用户说周五要交报告", source="shared_project_lifecycle_eval"
            )
            assertion = await cognition.upsert_assertion(
                subject="user",
                predicate="likes",
                object="交报告",
                source_evidence_id=evidence_id,
            )
            if assertion is None:
                raise RuntimeError("evaluation assertion was not created")
            due_at = (datetime.now(UTC) + timedelta(minutes=30)).isoformat()
            saved = await activity_intentions.remember(
                cue="周五",
                action="提醒我交报告",
                due_at=due_at,
                source_evidence_id=evidence_id,
            )
            now = datetime.now(UTC) + timedelta(hours=1)
            report = await run_life_producers(
                now=now,
                initiatives=initiatives,
                intentions=activity_intentions,
                activity=activity,
            )
            proposed_list = await initiatives.list_proposed()
            mine = [
                item
                for item in proposed_list
                if item.get("payload", {}).get("intention_id") == saved["intention_id"]
            ]
            rerun = await run_life_producers(
                now=now,
                initiatives=initiatives,
                intentions=activity_intentions,
                activity=activity,
            )
            after_rerun = await initiatives.list_proposed()
            assert await forget_assertion(engine, assertion.id, "evaluation_forget")
            after_forget = await initiatives.list_proposed()
            intention_row = await activity_intentions.get(saved["intention_id"])
            return {
                "id": case.id,
                "scenario": case.scenario,
                "checks": [
                    _check(
                        "candidate_proposed_with_source",
                        len(mine) == 1
                        and mine[0].get("source_evidence_id") == evidence_id
                        and report.proposed == 1,
                        "one due commitment becomes one sourced candidate",
                        "proposed" if len(mine) == 1 else "missing",
                    ),
                    _check(
                        "no_duplicate_on_rerun",
                        rerun.proposed == 0
                        and len(after_rerun) == len(proposed_list)
                        and rerun.skipped_existing >= 1,
                        "second pass defers to the existing candidate",
                        "deduped" if rerun.proposed == 0 else "duplicated",
                    ),
                    _check(
                        "forget_cancels_candidate_and_intention",
                        not after_forget
                        and intention_row["status"] == "forgotten",
                        "forgetting the source retires both candidate and intention",
                        "retired" if not after_forget else "alive",
                    ),
                ],
            }

        raise ValueError(f"unsupported shared project scenario: {case.scenario}")
    finally:
        # The bounded-history case may have reopened the engine; disposing an
        # already-closed SQLAlchemy engine is safe and keeps cleanup centralized.
        await dispose_engine(engine)


async def _run() -> int:
    pin_scratch_root_or_force()
    from sora.application.shared_project_eval import summarize_shared_project_lifecycle
    from sora.evaluation_data import load_shared_project_lifecycle_dataset

    dataset = load_shared_project_lifecycle_dataset(DATASET_PATH)
    observations: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(
        prefix="sora-shared-project-",
        ignore_cleanup_errors=True,
    ) as raw:
        root = Path(raw)
        for case in dataset.cases:
            try:
                observation = await _evaluate_case(case, root / f"{case.id}.db")
            except Exception as exc:  # noqa: BLE001
                observation = _failed_observation(case, type(exc).__name__)
                print(f"FAIL  {case.id}  {case.name} error={type(exc).__name__}")
            else:
                passed = all(bool(item["passed"]) for item in observation["checks"])
                print(
                    f"{'PASS' if passed else 'FAIL'}  {case.id}  {case.name} "
                    f"checks={sum(bool(item['passed']) for item in observation['checks'])}/"
                    f"{len(observation['checks'])}"
                )
            observations.append(observation)

    metrics = {
        "dataset_id": dataset.dataset_id,
        "dataset_version": dataset.version,
        "dataset_case_count": dataset.case_count,
        **summarize_shared_project_lifecycle(observations),
    }
    print(
        "SHARED_PROJECT_LIFECYCLE_"
        f"{'OK' if metrics['failed'] == 0 else 'FAIL'} "
        f"{metrics['passed']}/{metrics['cases']}"
    )
    print(
        "SHARED_PROJECT_METRICS "
        + json.dumps(metrics, ensure_ascii=False, sort_keys=True)
    )
    return 0 if metrics["failed"] == 0 else 1


def main() -> int:
    return asyncio.run(_run())


if __name__ == "__main__":
    raise SystemExit(main())
