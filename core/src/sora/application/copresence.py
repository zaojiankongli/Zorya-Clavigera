"""Joint-attention sessions and copresence modes (11.8).

Truth boundary from joint-attention-copresence-v1: entering
``jointly_attending`` REQUIRES committed JointAckEvidence — companion-side
context signals (opening a file, a project version bump) only ever reach
``awaiting_ack``. CoPresence ``focus`` mode feeds the initiative arbiter's
busy gate, so quiet coexistence delays proactive candidates instead of
muting them by ad-hoc flags.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

JOINT_ATTENTION_STATES = frozenset(
    {
        "awaiting_ack",
        "jointly_attending",
        "temporarily_diverged",
        "resumed",
        "completed",
        "abandoned",
    }
)
COPRESENCE_MODES = frozenset({"focus", "ambient", "shared_break", "sleep_timer"})


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class JointAttentionError(Exception):
    pass


class JointAttentionStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def propose(
        self,
        *,
        target_ref: str,
        target_type: str,
        purpose: str = "",
        initiator: str = "companion",
        shared_context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not target_ref.strip():
            raise JointAttentionError("target_ref required")
        if target_type not in {"conversation_topic", "document_range", "project_artifact"}:
            raise JointAttentionError(f"unsupported target type {target_type}")
        session_id = str(uuid.uuid4())
        now = _utc_now()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO joint_attention_sessions
                        (session_id, target_ref, target_type, initiator, purpose,
                         user_ack_state, shared_context, started_at, status)
                    VALUES (:id, :ref, :type, :initiator, :purpose,
                            'awaiting_ack', :ctx, :ts, 'awaiting_ack')
                    """
                ),
                {
                    "id": session_id,
                    "ref": target_ref,
                    "type": target_type,
                    "initiator": initiator,
                    "purpose": purpose,
                    "ctx": json.dumps(shared_context or {}, ensure_ascii=False),
                    "ts": now,
                },
            )
        return await self.get(session_id)

    async def commit_joint_ack(
        self,
        *,
        session_id: str,
        user_action: str,
        target_revision: str = "",
        explicitness: str = "explicit",
        valid_until: str | None = None,
        source_event_id: str | None = None,
    ) -> dict[str, Any]:
        """The ONLY path into ``jointly_attending``; requires an explicit user
        action bound to the session's target (spec section 2)."""
        if explicitness not in {"explicit", "in_app_action"}:
            raise JointAttentionError(f"weak ack signal rejected: {explicitness}")
        if not user_action.strip():
            raise JointAttentionError("user_action required")
        now = _utc_now()
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT status, target_ref FROM joint_attention_sessions "
                        "WHERE session_id = :id"
                    ),
                    {"id": session_id},
                )
            ).first()
            if row is None:
                raise JointAttentionError("session not found")
            if row[0] not in {"awaiting_ack", "temporarily_diverged", "resumed"}:
                raise JointAttentionError(f"session not ackable in state {row[0]}")
            evidence_id = str(uuid.uuid4())
            await conn.execute(
                text(
                    """
                    INSERT INTO joint_ack_evidence
                        (evidence_id, session_id, user_action, target_ref,
                         target_revision, explicitness, valid_from, valid_until,
                         source_event_id, created_at)
                    VALUES (:id, :sid, :action, :ref, :rev, :expl, :from, :until, :src, :ts)
                    """
                ),
                {
                    "id": evidence_id,
                    "sid": session_id,
                    "action": user_action,
                    "ref": row[1],
                    "rev": target_revision,
                    "expl": explicitness,
                    "from": now,
                    "until": valid_until,
                    "src": source_event_id,
                    "ts": now,
                },
            )
            await conn.execute(
                text(
                    """
                    UPDATE joint_attention_sessions
                    SET user_ack_state = 'jointly_attending', status = 'jointly_attending',
                        joint_ack_evidence_id = :eid, last_joint_signal = :ts
                    WHERE session_id = :id
                    """
                ),
                {"eid": evidence_id, "ts": now, "id": session_id},
            )
        return await self.get(session_id)

    async def set_status(self, session_id: str, status: str) -> dict[str, Any]:
        if status not in JOINT_ATTENTION_STATES:
            raise JointAttentionError(f"unknown joint-attention state {status}")
        if status == "jointly_attending":
            raise JointAttentionError("jointly_attending requires commit_joint_ack")
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE joint_attention_sessions SET status = :s, "
                    "last_joint_signal = :ts WHERE session_id = :id"
                ),
                {"s": status, "ts": _utc_now(), "id": session_id},
            )
        return await self.get(session_id)

    async def get(self, session_id: str) -> dict[str, Any]:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT session_id, target_ref, target_type, initiator, purpose,
                               user_ack_state, joint_ack_evidence_id, shared_context,
                               started_at, last_joint_signal, status
                        FROM joint_attention_sessions WHERE session_id = :id
                        """
                    ),
                    {"id": session_id},
                )
            ).first()
        if row is None:
            raise JointAttentionError("session not found")
        return {
            "session_id": row[0],
            "target_ref": row[1],
            "target_type": row[2],
            "initiator": row[3],
            "purpose": row[4],
            "user_ack_state": row[5],
            "joint_ack_evidence_id": row[6],
            "shared_context": json.loads(row[7] or "{}"),
            "started_at": row[8],
            "last_joint_signal": row[9],
            "status": row[10],
        }

    async def active_sessions(self) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT session_id, target_ref, target_type, status, user_ack_state
                        FROM joint_attention_sessions
                        WHERE status IN ('awaiting_ack', 'jointly_attending',
                                         'temporarily_diverged', 'resumed')
                        ORDER BY started_at DESC LIMIT 20
                        """
                    )
                )
            ).all()
        return [
            {
                "session_id": r[0],
                "target_ref": r[1],
                "target_type": r[2],
                "status": r[3],
                "user_ack_state": r[4],
            }
            for r in rows
        ]


class CoPresenceStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def start(self, *, mode: str, declared_activity: str = "") -> dict[str, Any]:
        if mode not in COPRESENCE_MODES:
            raise JointAttentionError(f"unknown copresence mode {mode}")
        # One active session at a time: starting a new one ends the previous.
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE copresence_sessions SET status = 'ended', ended_at = :ts, "
                    "end_reason = 'superseded' WHERE status = 'active'"
                ),
                {"ts": _utc_now()},
            )
            session_id = str(uuid.uuid4())
            await conn.execute(
                text(
                    """
                    INSERT INTO copresence_sessions
                        (session_id, mode, declared_activity, interaction_level, started_at, status)
                    VALUES (:id, :mode, :activity, 'ambient', :ts, 'active')
                    """
                ),
                {"id": session_id, "mode": mode, "activity": declared_activity, "ts": _utc_now()},
            )
        return await self.get(session_id)

    async def end(self, *, reason: str = "user_exit") -> dict[str, Any]:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE copresence_sessions SET status = 'ended', ended_at = :ts, "
                    "end_reason = :reason WHERE status = 'active'"
                ),
                {"ts": _utc_now(), "reason": reason},
            )
        return {"ended": True, "reason": reason}

    async def get(self, session_id: str) -> dict[str, Any]:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT session_id, mode, declared_activity, interaction_level, "
                        "started_at, ended_at, end_reason, status "
                        "FROM copresence_sessions WHERE session_id = :id"
                    ),
                    {"id": session_id},
                )
            ).first()
        if row is None:
            raise JointAttentionError("copresence session not found")
        return {
            "session_id": row[0],
            "mode": row[1],
            "declared_activity": row[2],
            "interaction_level": row[3],
            "started_at": row[4],
            "ended_at": row[5],
            "end_reason": row[6],
            "status": row[7],
        }

    async def active(self) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT session_id, mode, declared_activity, interaction_level, "
                        "started_at, status FROM copresence_sessions "
                        "WHERE status = 'active' ORDER BY started_at DESC LIMIT 1"
                    )
                )
            ).first()
        if row is None:
            return None
        return {
            "session_id": row[0],
            "mode": row[1],
            "declared_activity": row[2],
            "interaction_level": row[3],
            "started_at": row[4],
            "status": row[5],
        }


class SharedActivityError(Exception):
    pass


SHARED_ACTIVITY_STATES = frozenset({"active", "paused", "completed", "abandoned"})
TURN_POLICIES = frozenset({"alternating", "companion_first", "user_first"})


class SharedActivityStore:
    """SharedActivityState (joint-attention-copresence-v1 section 5).

    Not two independent progress trackers: one row carries both sides'
    steps against one artifact revision, plus waiting_on so a pause keeps
    the handoff point. Contributions record who did what, on which
    revision, and whether the other side confirmed it. Starting requires a
    ``jointly_attending`` joint-attention session — shared activity exists
    only where shared attention has been evidenced (spec section 2/11).
    """

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def start(
        self,
        *,
        joint_attention_id: str,
        participant_roles: dict[str, str],
        turn_policy: str = "alternating",
        artifact_revision: str = "",
    ) -> dict[str, Any]:
        if turn_policy not in TURN_POLICIES:
            raise SharedActivityError(f"unknown turn policy {turn_policy}")
        if set(participant_roles) != {"user", "companion"}:
            raise SharedActivityError("participant_roles must cover user and companion")
        async with self._engine.begin() as conn:
            ja = (
                await conn.execute(
                    text(
                        "SELECT status FROM joint_attention_sessions "
                        "WHERE session_id = :id"
                    ),
                    {"id": joint_attention_id},
                )
            ).first()
            if ja is None:
                raise SharedActivityError("joint attention session not found")
            if ja[0] != "jointly_attending":
                raise SharedActivityError(
                    f"shared activity requires jointly_attending, got {ja[0]}"
                )
            activity_id = str(uuid.uuid4())
            await conn.execute(
                text(
                    """
                    INSERT INTO shared_activities
                        (activity_id, joint_attention_id, participant_roles_json,
                         turn_policy, artifact_revision, waiting_on,
                         shared_progress, status, created_at, updated_at)
                    VALUES (:id, :ja, :roles, :policy, :rev, NULL, 0,
                            'active', :ts, :ts)
                    """
                ),
                {
                    "id": activity_id,
                    "ja": joint_attention_id,
                    "roles": json.dumps(participant_roles, ensure_ascii=False),
                    "policy": turn_policy,
                    "rev": artifact_revision,
                    "ts": _utc_now(),
                },
            )
        return await self.get(activity_id)

    async def contribute(
        self,
        *,
        activity_id: str,
        actor: str,
        step: str,
        artifact_revision: str = "",
        confirmed_by_other: bool = False,
    ) -> dict[str, Any]:
        if actor not in {"user", "companion"}:
            raise SharedActivityError(f"unknown actor {actor}")
        if not step.strip():
            raise SharedActivityError("step required")
        now = _utc_now()
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT status, user_step, companion_step, shared_progress "
                        "FROM shared_activities WHERE activity_id = :id"
                    ),
                    {"id": activity_id},
                )
            ).first()
            if row is None:
                raise SharedActivityError("activity not found")
            if row[0] != "active":
                raise SharedActivityError(f"activity is {row[0]}, not active")
            if actor == "user":
                new_user, new_companion = step, row[2]
            else:
                new_user, new_companion = row[1], step
            await conn.execute(
                text(
                    "UPDATE shared_activities SET user_step = :u, "
                    "companion_step = :c, shared_progress = shared_progress + 1, "
                    "artifact_revision = :rev, updated_at = :ts "
                    "WHERE activity_id = :id"
                ),
                {
                    "u": new_user,
                    "c": new_companion,
                    "rev": artifact_revision or "",
                    "ts": now,
                    "id": activity_id,
                },
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO shared_activity_contributions
                        (contribution_id, activity_id, actor, step,
                         artifact_revision, confirmed_by_other, created_at)
                    VALUES (:cid, :id, :actor, :step, :rev, :conf, :ts)
                    """
                ),
                {
                    "cid": str(uuid.uuid4()),
                    "id": activity_id,
                    "actor": actor,
                    "step": step,
                    "rev": artifact_revision or "",
                    "conf": 1 if confirmed_by_other else 0,
                    "ts": now,
                },
            )
        return await self.get(activity_id)

    async def set_status(
        self, activity_id: str, status: str, *, waiting_on: str | None = None
    ) -> dict[str, Any]:
        if status not in SHARED_ACTIVITY_STATES:
            raise SharedActivityError(f"unknown shared-activity state {status}")
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT status FROM shared_activities WHERE activity_id = :id"
                    ),
                    {"id": activity_id},
                )
            ).first()
            if row is None:
                raise SharedActivityError("activity not found")
            current = str(row[0])
            if status == "active":
                # Only a pause is resumable: fresh activities come from
                # start(), and completed/abandoned are terminal (E9 wired
                # this store to IPC, whose resume command lands here).
                if current != "paused":
                    raise SharedActivityError(
                        f"cannot resume an activity that is {current}"
                    )
            elif status != "paused" and current != "active":
                raise SharedActivityError(
                    f"cannot move a {current} activity to {status}"
                )
            await conn.execute(
                text(
                    "UPDATE shared_activities SET status = :s, waiting_on = :w, "
                    "updated_at = :ts WHERE activity_id = :id"
                ),
                {
                    "s": status,
                    "w": waiting_on if status == "paused" else None,
                    "ts": _utc_now(),
                    "id": activity_id,
                },
            )
        return await self.get(activity_id)

    async def get(self, activity_id: str) -> dict[str, Any]:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT activity_id, joint_attention_id, participant_roles_json,
                               user_step, companion_step, shared_progress, turn_policy,
                               waiting_on, artifact_revision, status, created_at, updated_at
                        FROM shared_activities WHERE activity_id = :id
                        """
                    ),
                    {"id": activity_id},
                )
            ).first()
        if row is None:
            raise SharedActivityError("activity not found")
        return {
            "activity_id": row[0],
            "joint_attention_id": row[1],
            "participant_roles": json.loads(row[2] or "{}"),
            "user_step": row[3],
            "companion_step": row[4],
            "shared_progress": int(row[5]),
            "turn_policy": row[6],
            "waiting_on": row[7],
            "artifact_revision": row[8],
            "status": row[9],
            "created_at": row[10],
            "updated_at": row[11],
        }

    async def list_active(self, *, limit: int = 10) -> list[dict[str, Any]]:
        """Newest-first active/paused activities, for the panel's resume list.

        Terminal states (completed/abandoned) are history, not a surface to
        re-enter; a paused activity stays listed because resume is exactly
        the handoff point a pause was keeping (E9 IPC status command).
        """

        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT activity_id FROM shared_activities
                        WHERE status IN ('active', 'paused')
                        ORDER BY updated_at DESC LIMIT :lim
                        """
                    ),
                    {"lim": max(1, min(int(limit), 50))},
                )
            ).all()
        return [await self.get(str(row[0])) for row in rows]

    async def contributions(self, activity_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT contribution_id, actor, step, artifact_revision,
                               confirmed_by_other, created_at
                        FROM shared_activity_contributions
                        WHERE activity_id = :id
                        ORDER BY created_at DESC LIMIT :lim
                        """
                    ),
                    {"id": activity_id, "lim": limit},
                )
            ).all()
        return [
            {
                "contribution_id": r[0],
                "actor": r[1],
                "step": r[2],
                "artifact_revision": r[3],
                "confirmed_by_other": bool(r[4]),
                "created_at": r[5],
            }
            for r in rows
        ]
