"""Shared projects: lifecycle, steps, questions, decisions.

Moved verbatim from server.py's if-chain (architecture-evolution §A2, R1).
"""

from __future__ import annotations

import logging
from typing import Any

from sora.ipc.handlers.payload import bounded_int
from sora.protocol import (
    CommandType,
    Envelope,
    make_conversation_event,
    make_error,
)

logger = logging.getLogger(__name__)


async def project_companion_consent(ctx: Any, envelope: Envelope) -> Envelope:
    # C4: the user opens and closes the pen. Recorded in the ledger rather
    # than as a flag, so a revoke is an event with evidence rather than an
    # absence -- and a regrant is a new grant, not a resumption.
    if ctx.activity is None:
        return make_error("unavailable", "activity not initialized")
    action = str(envelope.payload.get("action", "")).strip()
    if not action:
        # Read-only query (D2.1): the panel needs the current state before
        # it can render the switch it will later press. Reading is not
        # deciding, so it must not append a ledger row.
        state = await ctx.activity.companion_consent_state()
        return make_conversation_event("project.consent", state)
    try:
        await ctx.activity.record_companion_consent(
            action,
            source_evidence_id=(
                str(envelope.payload["source_evidence_id"])
                if envelope.payload.get("source_evidence_id")
                else None
            ),
        )
    except ValueError as exc:
        return make_error("invalid_request", str(exc))
    state = await ctx.activity.companion_consent_state()
    return make_conversation_event("project.consent", state)


async def project_create(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.activity is None:
        return make_error("unavailable", "activity not initialized")
    title = str(envelope.payload.get("title", "共同故事"))
    # The consent gate is checked here, in the shell-facing path, as well as
    # inside the store. A client can always skip a client-side check, so the
    # rule has to live where it cannot be skipped -- and the error has to
    # name consent so the shell can offer the grant instead of guessing.
    if str(envelope.payload.get("owner", "shared")).strip().casefold() == "companion":
        state = await ctx.activity.companion_consent_state()
        if not state.get("consented"):
            return make_error("consent_required", "companion consent required")
    try:
        proj = await ctx.activity.create_story(
            title=title,
            shared_goal=str(envelope.payload.get("shared_goal", "")),
            source_evidence_id=(
                str(envelope.payload["source_evidence_id"])
                if envelope.payload.get("source_evidence_id")
                else None
            ),
            actor=str(envelope.payload.get("actor", "user")),
            kind=str(envelope.payload.get("kind", "story")),
            owner=str(envelope.payload.get("owner", "shared")),
        )
    except ValueError as exc:
        return make_error("project_error", str(exc))
    return make_conversation_event("project.state", {"project": proj})


async def project_append(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.activity is None:
        return make_error("unavailable", "activity not initialized")
    pid = str(envelope.payload.get("project_id", ""))
    author = str(envelope.payload.get("author", "user"))
    body = str(envelope.payload.get("content", ""))
    try:
        proj = await ctx.activity.append_contribution(
            project_id=pid,
            author=author,
            content=body,
            kind=str(envelope.payload.get("kind", "story")),
            status=str(envelope.payload.get("status", "recorded")),
            source_evidence_id=(
                str(envelope.payload["source_evidence_id"])
                if envelope.payload.get("source_evidence_id")
                else None
            ),
        )
    except ValueError as exc:
        return make_error("project_error", str(exc))
    if proj is None:
        return make_error("project_error", "project not found")
    return make_conversation_event("project.state", {"project": proj})


async def project_get(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.activity is None:
        return make_error("unavailable", "activity not initialized")
    pid = str(envelope.payload.get("project_id", ""))
    proj = await ctx.activity.get_project(pid)
    if proj is None:
        return make_error("project_error", "project not found")
    return make_conversation_event("project.state", {"project": proj})


async def project_list(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.activity is None:
        return make_error("unavailable", "activity not initialized")
    # Owner filter passthrough (D2.1): "共同项目" and "她的作品" are the two
    # lists a user actually wants; the store has had the filter since 0031
    # but the shell-facing path never exposed it. An unknown value is a
    # refusal, not a guess at what the client meant.
    owner_raw = envelope.payload.get("owner")
    owner = str(owner_raw) if isinstance(owner_raw, str) and owner_raw.strip() else None
    try:
        projects = await ctx.activity.list_projects(owner=owner)
    except ValueError as exc:
        return make_error("invalid_request", str(exc))
    return make_conversation_event("project.state", {"projects": projects})


# B4 step runtime. One block for all five commands so the "is it equipped"
# answer is identical everywhere: a shell must be able to tell "not
# available" from "Core is broken".
async def project_step(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.steps is None:
        return make_error("unavailable", "step runtime not initialized")
    from sora.application.activity_execution import StepError

    try:
        if envelope.type == CommandType.PROJECT_STEP_EXECUTE:
            # normalize() is the validating entry point: it trims, checks the
            # activity kind, caps the key length and refuses a companion step
            # with no source evidence. Building a StepCommand here instead
            # would let a payload past all of that.
            normalized = ctx.steps.normalize(
                project_id=str(envelope.payload.get("project_id", "")),
                activity_kind=str(envelope.payload.get("activity_kind", "")),
                actor=str(envelope.payload.get("actor", "user")),
                trigger=str(envelope.payload.get("trigger", "manual")),
                idempotency_key=str(envelope.payload.get("idempotency_key", "")),
                expected_project_revision=envelope.payload.get("expected_project_revision"),
                input_refs=envelope.payload.get("input_refs") or [],
                proposal_id=(
                    str(envelope.payload["proposal_id"])
                    if envelope.payload.get("proposal_id")
                    else None
                ),
            )
            snapshot = await ctx.steps.execute(normalized)
        elif envelope.type == CommandType.PROJECT_STEP_GET:
            snapshot = await ctx.steps.get(
                str(envelope.payload.get("project_id", "")),
                str(envelope.payload.get("step_id", "")),
            )
        elif envelope.type == CommandType.PROJECT_STEP_CANCEL:
            snapshot = await ctx.steps.cancel(
                str(envelope.payload.get("project_id", "")),
                str(envelope.payload.get("step_id", "")),
            )
        elif envelope.type == CommandType.PROJECT_STEP_RETRY:
            snapshot = await ctx.steps.retry(
                str(envelope.payload.get("project_id", "")),
                str(envelope.payload.get("step_id", "")),
                expected_attempt_id=str(envelope.payload.get("expected_attempt_id", "")),
                retry_key=str(envelope.payload.get("retry_key", "")),
            )
        else:
            # The reconnect path: a window that missed broadcasts asks the
            # database what finished, rather than an event log that could
            # disagree with it. The watermark is a pair; a client that sends
            # only the timestamp still works, it just cannot break ties.
            mark = envelope.payload.get("watermark")
            since = envelope.payload.get("since")
            since_row = None
            if isinstance(mark, dict):
                since = mark.get("ended_at")
                since_row = mark.get("row_id")
            # `limit` and `latest` come from the payload. Both used to be bare
            # int() casts: {"limit": "abc"} raised out of the handler and the
            # dispatcher reported internal_error for a malformed request, and
            # {"latest": 10**12} reached the query unbounded.
            limit, error = bounded_int(envelope.payload, "limit", default=50)
            if error is not None:
                return error
            latest_raw = envelope.payload.get("latest")
            if latest_raw is None:
                latest = None
            else:
                latest, error = bounded_int(
                    {"latest": latest_raw}, "latest", default=1
                )
                if error is not None:
                    return error
            # P-226: the store already answers `has_more` (and a `watermark` cursor)
            # for this read. The panel simply never looked it. Adding a second flag
            # would have made two truths about the same page.
            listed = await ctx.steps.list_recent(
                since=str(since) if since else None,
                since_row_id=int(since_row) if since_row is not None else None,
                project_id=str(envelope.payload.get("project_id") or "") or None,
                limit=limit,
                latest=latest,
            )
            return make_conversation_event("project.step.list", listed)
    except StepError as exc:
        # The code rides in the message because ErrorPayload is
        # code+message only; a refusal is not an exception to the shell.
        return make_error("step_error", f"{exc.code}: {exc}")
    except (TypeError, ValueError) as exc:
        return make_error("invalid_request", str(exc))
    return make_conversation_event("project.step.state", {"step": snapshot.to_dict()})


async def project_status(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.activity is None:
        return make_error("unavailable", "activity not initialized")
    pid = str(envelope.payload.get("project_id", ""))
    st = str(envelope.payload.get("status", "active"))
    try:
        proj = await ctx.activity.set_status(
            pid,
            st,
            actor=str(envelope.payload.get("actor", "user")),
            source_evidence_id=(
                str(envelope.payload["source_evidence_id"])
                if envelope.payload.get("source_evidence_id")
                else None
            ),
        )
    except ValueError as exc:
        return make_error("project_error", str(exc))
    if proj is None:
        return make_error("project_error", "project not found")
    return make_conversation_event("project.state", {"project": proj})


async def project_question_add(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.activity is None:
        return make_error("unavailable", "activity not initialized")
    pid = str(envelope.payload.get("project_id", ""))
    question = str(envelope.payload.get("question", ""))
    try:
        question_id = await ctx.activity.add_question(
            pid,
            question,
            actor=str(envelope.payload.get("actor", "user")),
            source_evidence_id=(
                str(envelope.payload["source_evidence_id"])
                if envelope.payload.get("source_evidence_id")
                else None
            ),
        )
        proj = await ctx.activity.get_project(pid)
    except ValueError as exc:
        return make_error("project_error", str(exc))
    if proj is None:
        return make_error("project_error", "project not found")
    return make_conversation_event("project.state", {"project": proj, "question_id": question_id})


async def project_question_status(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.activity is None:
        return make_error("unavailable", "activity not initialized")
    pid = str(envelope.payload.get("project_id", ""))
    question_id = str(envelope.payload.get("question_id", ""))
    try:
        changed = await ctx.activity.update_question_status(
            pid,
            question_id,
            str(envelope.payload.get("status", "answered")),
            actor=str(envelope.payload.get("actor", "user")),
            source_evidence_id=(
                str(envelope.payload["source_evidence_id"])
                if envelope.payload.get("source_evidence_id")
                else None
            ),
        )
        proj = await ctx.activity.get_project(pid)
    except ValueError as exc:
        return make_error("project_error", str(exc))
    if not changed or proj is None:
        return make_error("project_error", "question not found")
    return make_conversation_event("project.state", {"project": proj})


async def project_decision_add(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.activity is None:
        return make_error("unavailable", "activity not initialized")
    pid = str(envelope.payload.get("project_id", ""))
    try:
        decision = await ctx.activity.add_decision(
            pid,
            question=str(envelope.payload.get("question", "")),
            selected_option=str(envelope.payload.get("selected_option", "")),
            rationale=str(envelope.payload.get("rationale", "")),
            actor=str(envelope.payload.get("actor", "user")),
            status=str(envelope.payload.get("status", "accepted")),
            source_evidence_id=(
                str(envelope.payload["source_evidence_id"])
                if envelope.payload.get("source_evidence_id")
                else None
            ),
        )
        proj = await ctx.activity.get_project(pid)
    except ValueError as exc:
        return make_error("project_error", str(exc))
    if proj is None:
        return make_error("project_error", "project not found")
    return make_conversation_event("project.state", {"project": proj, "decision": decision})


async def project_disagree_add(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.activity is None:
        return make_error("unavailable", "activity not initialized")
    pid = str(envelope.payload.get("project_id", ""))
    try:
        disagreement = await ctx.activity.add_disagreement(
            pid,
            topic=str(envelope.payload.get("topic", "")),
            position=str(envelope.payload.get("position", "")),
            actor=str(envelope.payload.get("actor", "companion")),
            source_evidence_id=(
                str(envelope.payload["source_evidence_id"])
                if envelope.payload.get("source_evidence_id")
                else None
            ),
        )
        proj = await ctx.activity.get_project(pid)
    except ValueError as exc:
        return make_error("project_error", str(exc))
    if proj is None:
        return make_error("project_error", "project not found")
    return make_conversation_event(
        "project.state", {"project": proj, "disagreement": disagreement}
    )


async def project_disagree_settle(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.activity is None:
        return make_error("unavailable", "activity not initialized")
    pid = str(envelope.payload.get("project_id", ""))
    disagreement_id = str(envelope.payload.get("disagreement_id", ""))
    try:
        settled = await ctx.activity.settle_disagreement(
            pid,
            disagreement_id,
            actor=str(envelope.payload.get("actor", "user")),
            source_evidence_id=(
                str(envelope.payload["source_evidence_id"])
                if envelope.payload.get("source_evidence_id")
                else None
            ),
        )
        proj = await ctx.activity.get_project(pid)
    except ValueError as exc:
        return make_error("project_error", str(exc))
    if not settled or proj is None:
        return make_error("project_error", "disagreement not found")
    return make_conversation_event("project.state", {"project": proj})


async def project_next_step_set(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.activity is None:
        return make_error("unavailable", "activity not initialized")
    pid = str(envelope.payload.get("project_id", ""))
    try:
        next_step = await ctx.activity.set_next_step(
            pid,
            text_content=str(envelope.payload.get("text", "")),
            actor=str(envelope.payload.get("actor", "user")),
            status=str(envelope.payload.get("status", "proposed")),
            waiting_on=(
                str(envelope.payload["waiting_on"]) if envelope.payload.get("waiting_on") else None
            ),
            source_evidence_id=(
                str(envelope.payload["source_evidence_id"])
                if envelope.payload.get("source_evidence_id")
                else None
            ),
        )
        proj = await ctx.activity.get_project(pid)
    except ValueError as exc:
        return make_error("project_error", str(exc))
    if proj is None:
        return make_error("project_error", "project not found")
    return make_conversation_event("project.state", {"project": proj, "next_step": next_step})


async def activity_outcome_get(ctx: Any, envelope: Envelope) -> Envelope:
    """goals-life §12: what did this attempt actually produce?

    A read. An unknown or unfinished attempt is an error, not a class: the
    taxonomy exists so a result has a name, and "nothing came out" must not
    be the answer to a question that was never answerable.
    """
    if ctx.steps is None:
        return make_error("unavailable", "step runtime not initialized")
    attempt_id = str(envelope.payload.get("attempt_id", "")).strip()
    if not attempt_id:
        return make_error("invalid_request", "attempt_id is required")
    try:
        view = await ctx.steps.classify(attempt_id)
    except LookupError as exc:
        return make_error("project_error", str(exc))
    return make_conversation_event("activity.outcome", {"outcome": view})


HANDLERS = {
    CommandType.ACTIVITY_OUTCOME_GET: activity_outcome_get,
    CommandType.PROJECT_COMPANION_CONSENT: project_companion_consent,
    CommandType.PROJECT_CREATE: project_create,
    CommandType.PROJECT_APPEND: project_append,
    CommandType.PROJECT_GET: project_get,
    CommandType.PROJECT_LIST: project_list,
    CommandType.PROJECT_STEP_EXECUTE: project_step,
    CommandType.PROJECT_STEP_GET: project_step,
    CommandType.PROJECT_STEP_CANCEL: project_step,
    CommandType.PROJECT_STEP_RETRY: project_step,
    CommandType.PROJECT_STEP_LIST: project_step,
    CommandType.PROJECT_STATUS: project_status,
    CommandType.PROJECT_QUESTION_ADD: project_question_add,
    CommandType.PROJECT_QUESTION_STATUS: project_question_status,
    CommandType.PROJECT_DECISION_ADD: project_decision_add,
    CommandType.PROJECT_DISAGREE_ADD: project_disagree_add,
    CommandType.PROJECT_DISAGREE_SETTLE: project_disagree_settle,
    CommandType.PROJECT_NEXT_STEP_SET: project_next_step_set,
}
