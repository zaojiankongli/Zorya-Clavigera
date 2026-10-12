"""Joint attention and shared activity sessions.

Moved verbatim from server.py's if-chain (architecture-evolution §A2, R1).
"""

from __future__ import annotations

import logging
from typing import Any

from sora.protocol import (
    CommandType,
    Envelope,
    make_conversation_event,
    make_error,
)

logger = logging.getLogger(__name__)


async def joint_attention(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.joint_attention is None or ctx.copresence is None:
        return make_error("unavailable", "copresence not initialized")
    from sora.application.copresence import JointAttentionError

    try:
        if envelope.type == CommandType.JOINT_ATTENTION_PROPOSE:
            state = await ctx.joint_attention.propose(
                target_ref=str(envelope.payload.get("target_ref", "")),
                target_type=str(envelope.payload.get("target_type", "")),
                purpose=str(envelope.payload.get("purpose", "")),
                initiator=str(envelope.payload.get("initiator", "user")),
                shared_context=envelope.payload.get("shared_context"),
            )
            return make_conversation_event("joint.state", {"session": state})
        if envelope.type == CommandType.JOINT_ATTENTION_ACK:
            state = await ctx.joint_attention.commit_joint_ack(
                session_id=str(envelope.payload.get("session_id", "")),
                user_action=str(envelope.payload.get("user_action", "")),
                target_revision=str(envelope.payload.get("target_revision", "")),
                explicitness=str(envelope.payload.get("explicitness", "explicit")),
                source_event_id=envelope.payload.get("source_event_id"),
            )
            return make_conversation_event("joint.state", {"session": state})
        if envelope.type == CommandType.JOINT_ATTENTION_STATUS:
            sid = envelope.payload.get("session_id")
            if sid:
                state = await ctx.joint_attention.get(str(sid))
            else:
                state = {"sessions": await ctx.joint_attention.active_sessions()}
            return make_conversation_event("joint.state", {"session": state})
        if envelope.type == CommandType.COPRESENCE_START:
            state = await ctx.copresence.start(
                mode=str(envelope.payload.get("mode", "")),
                declared_activity=str(envelope.payload.get("declared_activity", "")),
            )
            return make_conversation_event("copresence.state", {"session": state})
        if envelope.type == CommandType.COPRESENCE_END:
            state = await ctx.copresence.end(
                reason=str(envelope.payload.get("reason", "user_exit"))
            )
            return make_conversation_event("copresence.state", state)
        state = await ctx.copresence.active()
        return make_conversation_event("copresence.state", {"session": state})
    except JointAttentionError as exc:
        return make_error("copresence_error", str(exc))


async def shared_activity(ctx: Any, envelope: Envelope) -> Envelope:
    if ctx.shared_activity is None:
        return make_error("unavailable", "shared activity not initialized")
    from sora.application.copresence import SharedActivityError

    try:
        if envelope.type == CommandType.SHARED_ACTIVITY_START:
            state = await ctx.shared_activity.start(
                joint_attention_id=str(envelope.payload.get("joint_attention_id", "")),
                participant_roles={
                    "user": str(envelope.payload.get("user_role", "user")),
                    "companion": str(envelope.payload.get("companion_role", "companion")),
                },
                turn_policy=str(envelope.payload.get("turn_policy", "alternating")),
                artifact_revision=str(envelope.payload.get("artifact_revision", "")),
            )
            return make_conversation_event("shared.activity.state", {"activity": state})
        if envelope.type == CommandType.SHARED_ACTIVITY_CONTRIBUTE:
            state = await ctx.shared_activity.contribute(
                activity_id=str(envelope.payload.get("activity_id", "")),
                actor=str(envelope.payload.get("actor", "user")),
                step=str(envelope.payload.get("step", "")),
                artifact_revision=str(envelope.payload.get("artifact_revision", "")),
                confirmed_by_other=bool(envelope.payload.get("confirmed_by_other", False)),
            )
            return make_conversation_event("shared.activity.state", {"activity": state})
        if envelope.type == CommandType.SHARED_ACTIVITY_PAUSE:
            state = await ctx.shared_activity.set_status(
                str(envelope.payload.get("activity_id", "")),
                "paused",
                waiting_on=str(envelope.payload.get("waiting_on") or "") or None,
            )
            return make_conversation_event("shared.activity.state", {"activity": state})
        if envelope.type == CommandType.SHARED_ACTIVITY_RESUME:
            state = await ctx.shared_activity.set_status(
                str(envelope.payload.get("activity_id", "")), "active"
            )
            return make_conversation_event("shared.activity.state", {"activity": state})
        activity_id = str(envelope.payload.get("activity_id", ""))
        if activity_id:
            state = await ctx.shared_activity.get(activity_id)
            return make_conversation_event("shared.activity.state", {"activity": state})
        contributions = await ctx.shared_activity.list_active()
        return make_conversation_event("shared.activity.state", {"activities": contributions})
    except SharedActivityError as exc:
        return make_error("shared_activity_error", str(exc))


HANDLERS = {
    CommandType.JOINT_ATTENTION_PROPOSE: joint_attention,
    CommandType.JOINT_ATTENTION_ACK: joint_attention,
    CommandType.JOINT_ATTENTION_STATUS: joint_attention,
    CommandType.COPRESENCE_START: joint_attention,
    CommandType.COPRESENCE_END: joint_attention,
    CommandType.COPRESENCE_STATUS: joint_attention,
    CommandType.SHARED_ACTIVITY_START: shared_activity,
    CommandType.SHARED_ACTIVITY_CONTRIBUTE: shared_activity,
    CommandType.SHARED_ACTIVITY_STATUS: shared_activity,
    CommandType.SHARED_ACTIVITY_PAUSE: shared_activity,
    CommandType.SHARED_ACTIVITY_RESUME: shared_activity,
}
