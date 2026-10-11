from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from datetime import UTC, datetime
from itertools import count
from pathlib import Path
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from sora import __version__
from sora.application.conversation import ConversationStore
from sora.application.onboarding import OnboardingError, OnboardingService
from sora.config import PROTOCOL_V, PROVIDER_STATUS
from sora.continuity.lineage import read_backup_state
from sora.gateway.config import disabled_status
from sora.ipc.auth import tokens_match
from sora.presence.presentation import PresentationState, default_presentation
from sora.protocol import (
    CommandType,
    Envelope,
    make_conversation_event,
    make_error,
    make_health_state,
    make_hello_ack,
    make_onboarding_state,
    make_presentation_state,
    parse_envelope,
)
from sora.runtime.runs import RunController

EmitFn = Callable[[str, dict[str, Any], int], Awaitable[None]]

logger = logging.getLogger(__name__)

# Distinct ledger attempt ids per realtime call session (the pump has no
# session id of its own); one counter per process is enough.
_realtime_call_counter = count(1)


def _now_local() -> datetime:
    """Local calendar clock for life-phase derivation (local day matters)."""
    return datetime.now().astimezone()


class CoreContext:
    def __init__(
        self,
        *,
        token: str,
        data_dir: str,
        health_fn: Callable[[], Awaitable[bool]],
        sqlite_vec: str | None = None,
        providers: dict[str, str] | None = None,
        onboarding: OnboardingService | None = None,
        presentation: PresentationState | None = None,
        conversations: ConversationStore | None = None,
        runs: RunController | None = None,
        tools: Any | None = None,
        model_profile: str | None = None,
        cognition: Any | None = None,
        entities: Any | None = None,
        attention: Any | None = None,
        metacog: Any | None = None,
        activity: Any | None = None,
        # B4: the step runtime and the preemption coordinator. Optional so a
        # minimal context (tools, tests) still constructs; the handlers check
        # for None rather than assuming presence.
        steps: Any | None = None,
        step_coordinator: Any | None = None,
        autonomy_policy: Any | None = None,
        autonomy_budget: Any | None = None,
        autonomy_config: Any | None = None,
        # F1 chat guard: the chat-scope ledger + its limit resolver. None on
        # the offline profile (no gateway, nothing to report but the fact).
        chat_budget: Any | None = None,
        chat_budget_limits: Any | None = None,
        indexing: Any | None = None,
        emotion: Any | None = None,
        relationship: Any | None = None,
        episodes: Any | None = None,
        goals: Any | None = None,
        initiatives: Any | None = None,
        vault_service: Any | None = None,
        joint_attention: Any | None = None,
        shared_activity: Any | None = None,
        copresence: Any | None = None,
        temporal: Any | None = None,
        culture: Any | None = None,
        inner: Any | None = None,
        world: Any | None = None,
        skills: Any | None = None,
        simulation: Any | None = None,
        reflection: Any | None = None,
        retention: Any | None = None,
        synthesizer: Any | None = None,
        recognizer: Any | None = None,
        companion_life: Any | None = None,
        voice_profile: str = "disabled",
        voice_profiles: list[dict[str, Any]] | None = None,
        realtime_factory: Any | None = None,
        capability_catalog: Any | None = None,
        # model-face-routing §4.1: the slot -> face_id selection frozen at
        # assembly. Diagnostic surfaces quote this instead of re-reading env.
        selected_faces: dict[str, str] | None = None,
        care: Any | None = None,
        identity: Any | None = None,
        lineage: Any | None = None,
        migration_fns: dict[str, Any] | None = None,
        backup_fns: dict[str, Any] | None = None,
        paths: Any | None = None,
        gateway: Any | None = None,
        committer: Any | None = None,
    ) -> None:
        self.token = token
        self.data_dir = data_dir
        self._health_fn = health_fn
        self.sqlite_vec = sqlite_vec
        self.providers = dict(providers if providers is not None else PROVIDER_STATUS)
        self.onboarding = onboarding
        self.presentation = presentation or default_presentation()
        self.conversations = conversations
        self.runs = runs
        self.tools = tools
        self.model_profile = model_profile or "offline-v1"
        self.cognition = cognition
        self.entities = entities
        self.attention = attention
        self.metacog = metacog
        self.activity = activity
        # B4: the step runtime and the preemption coordinator. Both optional so
        # a minimal context (tools, tests) still constructs; the handlers check
        # for None rather than assuming presence.
        self.steps = steps
        self.step_coordinator = step_coordinator
        self.indexing = indexing
        self.emotion = emotion
        self.relationship = relationship
        self.episodes = episodes
        self.goals = goals
        self.initiatives = initiatives
        self.vault_service = vault_service
        self.joint_attention = joint_attention
        self.shared_activity = shared_activity
        self.copresence = copresence
        self.temporal = temporal
        self.culture = culture
        self.inner = inner
        self.world = world
        self.skills = skills
        self.simulation = simulation
        self.reflection = reflection
        self.retention = retention
        self.synthesizer = synthesizer
        self.recognizer = recognizer
        # companion-life-slice §1: her own schedule/availability + interests.
        self.companion_life = companion_life
        self.voice_profile = voice_profile
        self.voice_profiles = voice_profiles or []
        # Stage-2 realtime session (omni-voice-plan §7-P2): the factory is
        # None unless configured -- start then reports unavailable honestly.
        self._realtime_factory = realtime_factory
        self._realtime: Any | None = None
        self._realtime_pump: asyncio.Task[None] | None = None
        # Top-level capability catalog (two-level registration, plan §7):
        # read-only diagnostic surface; None keeps the command unavailable.
        self.capability_catalog = capability_catalog
        self.selected_faces = selected_faces or {}
        self.care = care
        self.identity = identity
        self.lineage = lineage
        self.migration_fns = migration_fns or {}
        self.backup_fns = backup_fns or {}
        self.paths = paths
        self.gateway = gateway
        self.committer = committer
        # The last autonomy tick's refusal reason, so `autonomy.status` can
        # answer "why is she not doing anything" with a fact. None means "has
        # not ticked yet", which is different from "declined".
        self.autonomy_last_reason: str | None = None
        # The autonomy configuration **actually in force**, captured at startup.
        #
        # The diagnostic must report what is running, not a fresh read of the
        # environment: the heartbeat holds the policy object it was built with,
        # so re-reading env per request would report a policy that is not in
        # effect whenever the environment changed after start. A diagnostic that
        # answers a different question than the one asked is worse than none.
        self.autonomy_policy = autonomy_policy
        self.autonomy_budget = autonomy_budget
        # The ledger behind `autonomy.configure` (R12): decisions are events, so
        # "why did she start acting on her own" has a row to point at.
        self.autonomy_config = autonomy_config
        self.chat_budget = chat_budget
        self.chat_budget_limits = chat_budget_limits
        # Set by the app factory once the heartbeat machinery exists: the write
        # entrance must be able to start the tick loop on demand, or enabling
        # autonomy at runtime would only flip a flag nothing ever reads.
        self.autonomy_start_heartbeat: Callable[[], Any] | None = None
        # Live probe for `autonomy.status`: policy.enabled with no heartbeat
        # means the switch is on but nothing ticks. None when the factory never
        # wired one, which the payload reports as unknown rather than false.
        self.autonomy_heartbeat_running: Callable[[], bool] | None = None
        self._emitters: list[EmitFn] = []
        self.started_at = time.monotonic()
        # One monotonic counter for every broadcast this process makes. It is
        # deliberately *not* per connection: two windows that saw the same event
        # must be able to compare notes, which only works if the number is a
        # property of the event rather than of who received it.
        self._event_seq = 0
        # Identifies this process. A client whose last seq is higher than
        # anything this process has emitted knows the counter restarted, and
        # must re-query rather than ask for events that no longer exist.
        self.boot_id = uuid.uuid4().hex

    def add_emitter(self, emit: EmitFn) -> None:
        if emit not in self._emitters:
            self._emitters.append(emit)

    def remove_emitter(self, emit: EmitFn) -> None:
        try:
            self._emitters.remove(emit)
        except ValueError:
            pass

    @property
    def event_seq(self) -> int:
        """How many broadcasts this process has made. 0 before the first."""

        return self._event_seq

    async def emit(self, type_: str, payload: dict[str, Any]) -> None:
        # Broadcast to every authenticated window (M1 multi-view consistency).
        # The seq is stamped here, in the one funnel all 40-odd broadcast sites
        # pass through, rather than at each call site -- a per-site counter is a
        # counter somebody will forget to increment.
        #
        # Incremented even with no listeners attached: the number describes what
        # the process emitted, not who was listening, and a client that
        # reconnects needs it to mean the same thing every time.
        self._event_seq += 1
        seq = self._event_seq
        for emit in list(self._emitters):
            try:
                await emit(type_, payload, seq)
            except Exception:
                continue

    @property
    def uptime_ms(self) -> int:
        return int((time.monotonic() - self.started_at) * 1000)

    async def db_ok(self) -> bool:
        return await self._health_fn()


async def _autonomy_status_payload(ctx: CoreContext) -> dict[str, Any]:
    """One shared payload for autonomy.status and the configure receipt.

    Both answers must describe the *same* state: a configure reply that echoed
    something other than what status would say next would let the shell show a
    switch that disagrees with the gates actually in force.
    """

    from sora.application.activity_autonomy import diagnose, work_is_pending

    status = diagnose(
        now=datetime.now(UTC),
        policy=ctx.autonomy_policy,
        steps=ctx.steps,
        # Without this the payload would report every configuration gate
        # green and say nothing about there being no work, which is the one
        # answer that most needs saying.
        work_pending=await work_is_pending(ctx.initiatives),
        vault_open=(
            True
            if ctx.vault_service is None
            else ctx.vault_service.status().state in {"unlocked", "missing"}
        ),
        busy=bool(ctx.runs.has_active_run()) if ctx.runs is not None else False,
        pending_tools=(
            int(await ctx.conversations.count_proposed_tools())
            if getattr(ctx, "conversations", None) is not None
            else 0
        ),
        last_reason=ctx.autonomy_last_reason,
    )
    # Whether the tick loop actually exists. The policy being enabled without a
    # heartbeat means the switch is on but nothing ticks -- with on-demand
    # start that is a start failure worth surfacing, not a state to hide.
    heartbeat_running = (
        bool(ctx.autonomy_heartbeat_running())
        if ctx.autonomy_heartbeat_running is not None
        else None
    )
    status["heartbeat_running"] = heartbeat_running
    # The latest recorded decision, so both the status view and the configure
    # receipt can show the evidence behind the current switch position. A store
    # that cannot answer reports None rather than pretending no decision exists.
    if ctx.autonomy_config is not None:
        try:
            last = await ctx.autonomy_config.last_event()
        except Exception:  # noqa: BLE001 - a status view must not raise
            last = None
        status["last_event"] = last.to_dict() if last is not None else None
    budget = ctx.autonomy_budget
    status["budget"] = (
        {
            "request_count": budget.request_count,
            "input_tokens": budget.input_tokens,
            "output_tokens": budget.output_tokens,
        }
        if budget is not None
        else None
    )
    # F1 chat guard visibility: the limits in force plus what today's chat
    # turns have actually spent, straight from the ledger. None means the
    # offline profile -- no gateway, so no budget exists to describe.
    status["chat_budget"] = None
    if ctx.chat_budget is not None:
        limits = ctx.chat_budget_limits() if ctx.chat_budget_limits is not None else None
        try:
            snap = await ctx.chat_budget.snapshot(scope="chat")
            today = snap.get("held", {})
        except Exception:  # noqa: BLE001 - a status view must not raise
            today = None
        status["chat_budget"] = {
            "limits": (
                {
                    "request_count": limits.request_count,
                    "input_tokens": limits.input_tokens,
                    "output_tokens": limits.output_tokens,
                }
                if limits is not None
                else None
            ),
            "today": today,
        }
    # model-face-routing §4.1: the frozen slot -> face selection, so a
    # diagnostic never has to re-derive routing from raw environment.
    status["selected_faces"] = dict(ctx.selected_faces)
    return status


async def _onboarding_reply(ctx: CoreContext, envelope: Envelope) -> Envelope:
    if ctx.onboarding is None:
        return make_error("unavailable", "onboarding not initialized")
    try:
        svc = ctx.onboarding
        if envelope.type == CommandType.ONBOARDING_STATUS:
            snap = await svc.snapshot()
        elif envelope.type == CommandType.ONBOARDING_SET_VAULT:
            snap = await svc.set_vault(
                mode=str(envelope.payload.get("mode", "")),
                password=envelope.payload.get("password"),
            )
        elif envelope.type == CommandType.ONBOARDING_SET_NICKNAME:
            snap = await svc.set_nickname(nickname=str(envelope.payload.get("nickname", "")))
        elif envelope.type == CommandType.ONBOARDING_SKIP_NICKNAME:
            snap = await svc.skip_nickname()
        elif envelope.type == CommandType.ONBOARDING_ACK_CAPABILITIES:
            snap = await svc.ack_capabilities()
        elif envelope.type == CommandType.ONBOARDING_COMPLETE:
            snap = await svc.complete()
        else:
            return make_error("unknown_command", f"unknown command type {envelope.type}")
    except OnboardingError as exc:
        return make_error("onboarding_error", str(exc))
    return make_onboarding_state(asdict(snap))


async def _tts_style_line(ctx) -> str | None:
    """Mood + relationship temperature, one compact line; None = no opinion.

    Reads are best-effort: any failure yields None and synthesis proceeds
    exactly as before -- style is an enrichment, never a dependency.
    """
    mood = None
    relationship = None
    try:
        if ctx.emotion is not None:
            mood = await ctx.emotion.current_mood()
    except Exception:  # noqa: BLE001
        mood = None
    try:
        if ctx.relationship is not None:
            relationship = await ctx.relationship.relationship()
    except Exception:  # noqa: BLE001
        relationship = None
    parts: list[str] = []
    if isinstance(mood, dict):
        valence = float(mood.get("valence", 0.0))
        arousal = float(mood.get("arousal", 0.0))
        tone = "平静"
        if valence > 0.2:
            tone = "偏愉快"
        elif valence < -0.2:
            tone = "偏低落"
        if arousal > 0.4:
            tone += "、有活力"
        elif arousal < -0.4:
            tone += "、放松"
        parts.append(f"此刻情绪：{tone}")
    if isinstance(relationship, dict):
        temperature = relationship.get("temperature")
        if isinstance(temperature, (int, float)):
            warmth = "亲近" if float(temperature) >= 0.5 else "自然"
            parts.append(f"关系：{warmth}")
    if not parts:
        return None
    return "语音风格参考（不改动台词本身）：" + "；".join(parts)


async def handle_command(ctx: CoreContext, envelope: Envelope) -> Envelope:
    if envelope.v != PROTOCOL_V:
        return make_error("unsupported_protocol", f"unsupported protocol version {envelope.v}")
    if envelope.type == CommandType.HELLO:
        return make_hello_ack(
            core_version=__version__,
            data_dir=ctx.data_dir,
            boot_id=ctx.boot_id,
            event_seq=ctx.event_seq,
        )
    if envelope.type == CommandType.HEALTH_GET:
        db_ok = await ctx.db_ok()
        return make_health_state(
            core_version=__version__,
            db_ok=db_ok,
            providers=dict(ctx.providers),
            uptime_ms=ctx.uptime_ms,
            sqlite_vec=ctx.sqlite_vec,
            model_profile=ctx.model_profile,
        )
    if envelope.type == CommandType.AUTH:
        # The websocket handshake doubles as the hello: this is where a window
        # learns which process it is talking to and how far that process has got,
        # which is what makes a later gap answerable.
        return make_hello_ack(
            core_version=__version__,
            data_dir=ctx.data_dir,
            boot_id=ctx.boot_id,
            event_seq=ctx.event_seq,
        )
    if envelope.type == "gateway.status":
        state = ctx.gateway.status() if ctx.gateway is not None else disabled_status()
        return make_conversation_event("gateway.state", state)
    if envelope.type.startswith("onboarding."):
        return await _onboarding_reply(ctx, envelope)
    if envelope.type == CommandType.PRESENTATION_SET:
        try:
            ctx.presentation = ctx.presentation.apply_patch(dict(envelope.payload))
        except ValueError as exc:
            return make_error("presentation_error", str(exc))
        return make_presentation_state(ctx.presentation.to_payload())
    if envelope.type == CommandType.PRESENTATION_RESET:
        ctx.presentation = default_presentation(renderer=ctx.presentation.renderer)
        return make_presentation_state(ctx.presentation.to_payload())
    if envelope.type == CommandType.PRESENTATION_GET:
        return make_presentation_state(ctx.presentation.to_payload())
    if envelope.type == CommandType.CONVERSATION_SEND:
        # Speech-authority gate (model-face-routing §4.4): a live realtime
        # session OWNS the floor -- a typed turn here would dispatch a second
        # model turn whose audio plays over the call. Refuse loudly; the user
        # intent (typing during a call) is better served by ending the call
        # first than by silently racing it. Checked before the initialization
        # guards: a stale sessions marker must answer this question even when
        # other subsystems are half-initialized in a minimal context.
        if ctx._realtime is not None:
            return make_error(
                "voice_error",
                "语音通话进行中，暂不能发送文字消息；请先结束通话（voice.omni.stop）。",
            )
        if ctx.runs is None or ctx.conversations is None:
            return make_error("unavailable", "conversation not initialized")
        text = str(envelope.payload.get("text", ""))
        cid = envelope.payload.get("conversation_id")
        nickname = None
        if ctx.onboarding is not None:
            try:
                snap = await ctx.onboarding.snapshot()
                nickname = snap.nickname
            except Exception:
                nickname = None
        try:
            started = await ctx.runs.send(
                conversation_id=str(cid) if cid else None,
                text=text,
                nickname=nickname,
            )
        except ValueError as exc:
            return make_error("conversation_error", str(exc))
        return make_conversation_event("conversation.ack", started)
    if envelope.type == CommandType.CONVERSATION_CANCEL:
        if ctx.runs is None:
            return make_error("unavailable", "conversation not initialized")
        run_id = str(envelope.payload.get("run_id", ""))
        ok = await ctx.runs.cancel(run_id)
        return make_conversation_event(
            "conversation.run_state",
            {"run_id": run_id, "status": "cancelled" if ok else "unknown"},
        )
    if envelope.type == CommandType.CONVERSATION_HISTORY:
        if ctx.conversations is None:
            return make_error("unavailable", "conversation not initialized")
        cid = str(envelope.payload.get("conversation_id", ""))
        limit = int(envelope.payload.get("limit", 100) or 100)
        rows = await ctx.conversations.history(cid, limit=limit)
        messages = [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "status": m.status,
                "run_id": m.run_id,
                "seq": m.seq,
                "created_at": m.created_at,
            }
            for m in rows
        ]
        return make_conversation_event(
            "conversation.history_state",
            {"conversation_id": cid, "messages": messages},
        )
    if envelope.type == CommandType.TOOL_SAVE_NOTE:
        if ctx.tools is None:
            return make_error("unavailable", "tools not initialized")
        text = str(envelope.payload.get("text", ""))
        key = str(envelope.payload.get("idempotency_key", "")) or None
        result = await ctx.tools.propose(
            name="save_note",
            args={"text": text, "idempotency_key": key or ""},
            idempotency_key=key,
        )
        return make_conversation_event("tool.result", result)
    if envelope.type == CommandType.TOOL_PROPOSE:
        if ctx.tools is None:
            return make_error("unavailable", "tools not initialized")
        name = str(envelope.payload.get("name", ""))
        args = dict(envelope.payload.get("args") or {})
        key = envelope.payload.get("idempotency_key")
        result = await ctx.tools.propose(
            name=name, args=args, idempotency_key=str(key) if key else None
        )
        return make_conversation_event("tool.result", result)
    if envelope.type == CommandType.TOOL_APPROVE:
        if ctx.tools is None:
            return make_error("unavailable", "tools not initialized")
        oid = str(envelope.payload.get("operation_id", ""))
        result = await ctx.tools.approve(oid)
        return make_conversation_event("tool.result", result)
    if envelope.type == CommandType.TOOL_REJECT:
        if ctx.tools is None:
            return make_error("unavailable", "tools not initialized")
        oid = str(envelope.payload.get("operation_id", ""))
        result = await ctx.tools.reject(oid)
        return make_conversation_event("tool.result", result)
    if envelope.type == CommandType.TOOL_MANIFEST:
        from sora.capability.tools import list_tool_manifest

        return make_conversation_event("tool.result", {"manifest": list_tool_manifest()})
    if envelope.type == CommandType.CORE_SNAPSHOT:
        if ctx.conversations is None:
            return make_error("unavailable", "conversation not initialized")
        cid = envelope.payload.get("conversation_id")
        snap = (
            await ctx.gateway.desktop_snapshot()
            if not cid and ctx.gateway is not None
            else await ctx.conversations.snapshot(str(cid) if cid else None)
        )
        snap["presentation"] = ctx.presentation.to_payload()
        snap["meta"] = {
            "core_version": __version__,
            "model_profile": ctx.model_profile,
            "voice_profile": ctx.voice_profile,
            "providers": dict(ctx.providers),
        }
        if ctx.committer is not None:
            try:
                cognitive = await ctx.committer.snapshot()
                snap["cognitive"] = {
                    "revision": cognitive.revision,
                    "memory_revision": cognitive.memory_revision,
                    "updated_at": cognitive.current_time,
                }
            except Exception:
                snap["cognitive"] = None
        if ctx.onboarding is not None:
            try:
                snap["onboarding"] = asdict(await ctx.onboarding.snapshot())
            except Exception:
                snap["onboarding"] = None
        if ctx.cognition is not None:
            try:
                snap["user_facts"] = await ctx.cognition.user_model_facts()
                snap["working_memory"] = await ctx.cognition.load_working_memory()
            except Exception:
                snap["user_facts"] = None
        if ctx.emotion is not None:
            try:
                snap["mood"] = await ctx.emotion.current_mood()
                snap["emotions"] = await ctx.emotion.recent_emotions(limit=3)
            except Exception:
                snap["mood"] = None
        if ctx.relationship is not None:
            try:
                snap["relationship"] = await ctx.relationship.relationship()
                snap["identity"] = await ctx.relationship.identity()
            except Exception:
                snap["relationship"] = None
        if ctx.goals is not None:
            try:
                snap["goals"] = await ctx.goals.list_goals(status="active")
            except Exception:
                snap["goals"] = None
        if ctx.culture is not None:
            try:
                snap["memes"] = await ctx.culture.list_memes()
            except Exception:
                snap["memes"] = None
        if ctx.reflection is not None:
            try:
                snap["reflections"] = await ctx.reflection.list_active(limit=3)
            except Exception:
                snap["reflections"] = None
        return make_conversation_event("core.snapshot_state", snap)
    if envelope.type == CommandType.MODEL_PROFILES:
        from sora.ports.model_profiles import list_profiles

        return make_conversation_event("model.profiles_state", {"profiles": list_profiles()})
    if envelope.type == CommandType.MEMORY_SEARCH:
        if ctx.cognition is None:
            return make_error("unavailable", "cognition not initialized")
        q = str(envelope.payload.get("query", ""))
        hits = await ctx.cognition.search_active(q, limit=int(envelope.payload.get("limit", 8)))
        return make_conversation_event(
            "memory.state",
            {
                "query": q,
                "hits": [
                    {
                        "id": a.id,
                        "subject": a.subject,
                        "predicate": a.predicate,
                        "object": a.object,
                        "display": a.display(),
                        "confidence": a.confidence,
                        "source_evidence_id": a.source_evidence_id,
                        "created_at": a.created_at,
                    }
                    for a in hits
                ],
            },
        )
    if envelope.type == CommandType.MEMORY_FORGET:
        if ctx.cognition is None:
            return make_error("unavailable", "cognition not initialized")
        aid = str(envelope.payload.get("assertion_id", ""))
        ok = (
            await ctx.runs.forget_memory(aid)
            if ctx.runs is not None
            else await ctx.cognition.forget_assertion(aid)
        )
        return make_conversation_event("memory.state", {"forgotten": ok, "assertion_id": aid})
    if envelope.type == CommandType.MEMORY_EXPLAIN:
        if ctx.cognition is None:
            return make_error("unavailable", "cognition not initialized")
        detail = await ctx.cognition.explain(str(envelope.payload.get("assertion_id", "")))
        return make_conversation_event("memory.state", {"explanation": detail})
    if envelope.type == CommandType.MEMORY_WORKING:
        if ctx.cognition is None:
            return make_error("unavailable", "cognition not initialized")
        wm = await ctx.cognition.load_working_memory()
        facts = await ctx.cognition.user_model_facts()
        return make_conversation_event("memory.state", {"working": wm, "user_facts": facts})
    if envelope.type == CommandType.ENTITY_RESOLVE:
        if ctx.entities is None:
            return make_error("unavailable", "entities not initialized")
        label = str(envelope.payload.get("label", ""))
        etype = str(envelope.payload.get("type", "person"))
        try:
            ent = await ctx.entities.resolve_or_create(label, entity_type=etype)
        except ValueError as exc:
            return make_error("entity_error", str(exc))
        return make_conversation_event("cognition.state", {"entity": ent})
    if envelope.type == CommandType.ATTENTION_GET:
        if ctx.attention is None:
            return make_error("unavailable", "attention not initialized")
        focus = await ctx.attention.get_focus()
        return make_conversation_event("cognition.state", {"attention": focus})
    if envelope.type == CommandType.METACOG_CLAIMS:
        if ctx.metacog is None:
            return make_error("unavailable", "metacognition not initialized")
        claims = await ctx.metacog.last_claims(limit=int(envelope.payload.get("limit", 10)))
        return make_conversation_event("cognition.state", {"claims": claims})
    if envelope.type == CommandType.PROJECT_COMPANION_CONSENT:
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
    if envelope.type == CommandType.PROJECT_CREATE:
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
    if envelope.type == CommandType.PROJECT_APPEND:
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
    if envelope.type == CommandType.PROJECT_GET:
        if ctx.activity is None:
            return make_error("unavailable", "activity not initialized")
        pid = str(envelope.payload.get("project_id", ""))
        proj = await ctx.activity.get_project(pid)
        if proj is None:
            return make_error("project_error", "project not found")
        return make_conversation_event("project.state", {"project": proj})
    if envelope.type == CommandType.PROJECT_LIST:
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
    if envelope.type in {
        CommandType.PROJECT_STEP_EXECUTE,
        CommandType.PROJECT_STEP_GET,
        CommandType.PROJECT_STEP_CANCEL,
        CommandType.PROJECT_STEP_RETRY,
        CommandType.PROJECT_STEP_LIST,
    }:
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
                listed = await ctx.steps.list_recent(
                    since=str(since) if since else None,
                    since_row_id=int(since_row) if since_row is not None else None,
                    project_id=str(envelope.payload.get("project_id") or "") or None,
                    limit=int(envelope.payload.get("limit", 50)),
                    latest=(
                        int(envelope.payload["latest"])
                        if envelope.payload.get("latest") is not None
                        else None
                    ),
                )
                return make_conversation_event("project.step.list", listed)
        except StepError as exc:
            # The code rides in the message because ErrorPayload is
            # code+message only; a refusal is not an exception to the shell.
            return make_error("step_error", f"{exc.code}: {exc}")
        except (TypeError, ValueError) as exc:
            return make_error("invalid_request", str(exc))
        return make_conversation_event("project.step.state", {"step": snapshot.to_dict()})
    if envelope.type == CommandType.EVIDENCE_RECENT:
        if ctx.cognition is None:
            return make_error("unavailable", "cognition not initialized")
        cid = str(envelope.payload.get("conversation_id", "")).strip()
        if not cid:
            # Not "everything recent, anywhere": a picker's scope is the
            # conversation on screen, and the unscoped shape sorts the whole
            # ledger. Requiring it keeps this an index range read.
            return make_error("invalid_request", "conversation_id required")
        try:
            limit = int(envelope.payload.get("limit", 8))
        except (TypeError, ValueError):
            return make_error("invalid_request", "limit must be a number")
        # Citable only: evidence the user forgot stays in the raw ledger for
        # management but must not be pickable as the ground for new work.
        items = await ctx.cognition.recent_citable_evidence(
            conversation_id=cid, limit=limit
        )
        return make_conversation_event("evidence.recent", {"items": items})
    if envelope.type == CommandType.PROJECT_STATUS:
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
    if envelope.type == CommandType.PROJECT_QUESTION_ADD:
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
        return make_conversation_event(
            "project.state", {"project": proj, "question_id": question_id}
        )
    if envelope.type == CommandType.PROJECT_QUESTION_STATUS:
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
    if envelope.type == CommandType.PROJECT_DECISION_ADD:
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
        return make_conversation_event(
            "project.state", {"project": proj, "decision": decision}
        )
    if envelope.type == CommandType.PROJECT_NEXT_STEP_SET:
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
                    str(envelope.payload["waiting_on"])
                    if envelope.payload.get("waiting_on")
                    else None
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
        return make_conversation_event(
            "project.state", {"project": proj, "next_step": next_step}
        )
    if envelope.type == CommandType.AGREEMENT_LIST:
        if ctx.activity is None:
            return make_error("unavailable", "activity not initialized")
        ags = await ctx.activity.active_agreements()
        return make_conversation_event("agreement.state", {"agreements": ags})
    if envelope.type == CommandType.AGREEMENT_ADD:
        if ctx.activity is None:
            return make_error("unavailable", "activity not initialized")
        text_content = str(envelope.payload.get("text", "")).strip()
        if not text_content:
            return make_error("agreement_error", "text required")
        try:
            ag = await ctx.activity.propose_agreement(
                text_content=text_content,
                source=str(envelope.payload.get("source", "user")),
                actor=str(envelope.payload.get("actor", "user")),
                source_evidence_id=(
                    str(envelope.payload["source_evidence_id"])
                    if envelope.payload.get("source_evidence_id")
                    else None
                ),
            )
        except ValueError as exc:
            return make_error("agreement_error", str(exc))
        return make_conversation_event("agreement.state", {"agreement": ag})
    if envelope.type == CommandType.AGREEMENT_SUPERSEDE:
        if ctx.activity is None:
            return make_error("unavailable", "activity not initialized")
        aid = str(envelope.payload.get("agreement_id", ""))
        new_text = envelope.payload.get("text")
        try:
            res = await ctx.activity.supersede_agreement(
                aid,
                str(new_text) if new_text else None,
                actor=str(envelope.payload.get("actor", "user")),
                source_evidence_id=(
                    str(envelope.payload["source_evidence_id"])
                    if envelope.payload.get("source_evidence_id")
                    else None
                ),
            )
        except ValueError as exc:
            return make_error("agreement_error", str(exc))
        return make_conversation_event("agreement.state", res)
    if envelope.type == CommandType.INDEX_DRAIN:
        if ctx.indexing is None:
            return make_error("unavailable", "indexing not initialized")
        sid = str(envelope.payload.get("space_id", "assertions-v1"))
        res = await ctx.indexing.drain_outbox(space_id=sid)
        stats = await ctx.indexing.stats(sid)
        return make_conversation_event("index.state", {"drain": res, "stats": stats})
    if envelope.type == CommandType.INDEX_REBUILD:
        if ctx.indexing is None:
            return make_error("unavailable", "indexing not initialized")
        sid = str(envelope.payload.get("space_id", "assertions-v1"))
        try:
            res = await ctx.indexing.rebuild_index(space_id=sid)
        except ValueError as exc:
            return make_error("index_error", str(exc))
        return make_conversation_event("index.state", {"rebuild": res})
    if envelope.type == CommandType.INDEX_STATS:
        if ctx.indexing is None:
            return make_error("unavailable", "indexing not initialized")
        sid = str(envelope.payload.get("space_id", "assertions-v1"))
        stats = await ctx.indexing.stats(sid)
        return make_conversation_event("index.state", {"stats": stats})
    if envelope.type == CommandType.EMOTION_GET:
        if ctx.emotion is None:
            return make_error("unavailable", "emotion not initialized")
        episodes = await ctx.emotion.recent_emotions()
        mood = await ctx.emotion.current_mood()
        from sora.cognition.emotion import presentation_from_mood

        return make_conversation_event(
            "emotion.state",
            {
                "episodes": episodes,
                "mood": mood,
                "suggested_presentation": presentation_from_mood(mood),
            },
        )
    if envelope.type == CommandType.MOOD_GET:
        if ctx.emotion is None:
            return make_error("unavailable", "emotion not initialized")
        mood = await ctx.emotion.current_mood()
        return make_conversation_event("emotion.state", {"mood": mood})
    if envelope.type == CommandType.RELATIONSHIP_GET:
        if ctx.relationship is None:
            return make_error("unavailable", "relationship not initialized")
        rel = await ctx.relationship.relationship()
        return make_conversation_event("relationship.state", {"relationship": rel})
    if envelope.type == CommandType.LIFE_STATUS:
        # The derived phase is a pure function of the local clock plus the
        # stored override -- never raises, always answers something.
        if ctx.companion_life is None:
            return make_error("unavailable", "companion life not initialized")
        status = await ctx.companion_life.status(_now_local())
        return make_conversation_event("life.state", {"life": status})
    if envelope.type == CommandType.LIFE_OVERRIDE_SET:
        if ctx.companion_life is None:
            return make_error("unavailable", "companion life not initialized")
        kind = str(envelope.payload.get("kind", "")).strip()
        note = envelope.payload.get("note")
        days_raw = envelope.payload.get("days")
        from datetime import timedelta as _td

        try:
            until = (
                _now_local() + _td(days=float(days_raw))
                if days_raw not in (None, "")
                else None
            )
            status = await ctx.companion_life.set_override(
                kind=kind,
                note=str(note) if note else None,
                until=until,
            )
        except ValueError as exc:
            return make_error("life_error", str(exc))
        return make_conversation_event("life.state", {"life": status})
    if envelope.type == CommandType.LIFE_OVERRIDE_CLEAR:
        if ctx.companion_life is None:
            return make_error("unavailable", "companion life not initialized")
        status = await ctx.companion_life.clear_override()
        return make_conversation_event("life.state", {"life": status})
    if envelope.type == CommandType.LIFE_WORKDAY_SET:
        if ctx.companion_life is None:
            return make_error("unavailable", "companion life not initialized")
        try:
            status = await ctx.companion_life.set_workday(
                start=str(envelope.payload.get("start", "")),
                end=str(envelope.payload.get("end", "")),
            )
        except ValueError as exc:
            return make_error("life_error", str(exc))
        return make_conversation_event("life.state", {"life": status})
    if envelope.type == CommandType.LIFE_INTEREST_ADD:
        if ctx.companion_life is None:
            return make_error("unavailable", "companion life not initialized")
        try:
            created = await ctx.companion_life.add_interest(
                label=str(envelope.payload.get("label", "")),
                kind=str(envelope.payload.get("kind", "hobby")),
                note=envelope.payload.get("note"),
            )
        except ValueError as exc:
            return make_error("life_error", str(exc))
        status = await ctx.companion_life.status(_now_local())
        return make_conversation_event("life.state", {"life": status, "added": created})
    if envelope.type == CommandType.LIFE_INTEREST_TOUCH:
        if ctx.companion_life is None:
            return make_error("unavailable", "companion life not initialized")
        touched = await ctx.companion_life.touch_interest(
            label=str(envelope.payload.get("label", ""))
        )
        return make_conversation_event("life.state", {"touched": touched})
    if envelope.type == CommandType.IDENTITY_GET:
        if ctx.relationship is None:
            return make_error("unavailable", "relationship not initialized")
        ident = await ctx.relationship.identity()
        return make_conversation_event("relationship.state", {"identity": ident})
    if envelope.type == CommandType.GOAL_CREATE:
        if ctx.goals is None:
            return make_error("unavailable", "goals not initialized")
        title = str(envelope.payload.get("title", "未命名目标"))
        kind = str(envelope.payload.get("kind", "project"))
        steps = envelope.payload.get("steps") or []
        goal = await ctx.goals.create_goal(title=title, kind=kind, steps=[str(s) for s in steps])
        return make_conversation_event("goal.state", {"goal": goal})
    if envelope.type == CommandType.GOAL_LIST:
        if ctx.goals is None:
            return make_error("unavailable", "goals not initialized")
        st = envelope.payload.get("status")
        goals = await ctx.goals.list_goals(status=str(st) if st is not None else "active")
        return make_conversation_event("goal.state", {"goals": goals})
    if envelope.type == CommandType.GOAL_ADVANCE:
        if ctx.goals is None:
            return make_error("unavailable", "goals not initialized")
        gid = str(envelope.payload.get("goal_id", ""))
        goal = await ctx.goals.advance_goal(gid)
        if goal is None:
            return make_error("goal_error", "not found")
        return make_conversation_event("goal.state", {"goal": goal})
    if envelope.type == CommandType.GOAL_STATUS:
        if ctx.goals is None:
            return make_error("unavailable", "goals not initialized")
        gid = str(envelope.payload.get("goal_id", ""))
        try:
            goal = await ctx.goals.set_goal_status(
                gid, str(envelope.payload.get("status", "active"))
            )
        except ValueError as exc:
            return make_error("goal_error", str(exc))
        return make_conversation_event("goal.state", {"goal": goal})
    if envelope.type == CommandType.AUTONOMY_CONFIGURE:
        # R12: the write entrance for the switch and the budget. Read-only
        # before this, the only way to change either was an environment
        # variable and a restart, which left "stop her now" with no
        # user-reachable answer. Every decision lands in the ledger as an
        # event, mirroring the consent gate, and a disable preempts the step
        # in flight through the same coordinator a user turn uses.
        if ctx.steps is None or ctx.autonomy_config is None:
            return make_error("unavailable", "autonomy runtime not initialized")
        if ctx.autonomy_policy is None or ctx.autonomy_budget is None:
            # Same refusal as the read side: a context that never captured a
            # policy has no running autonomy to reconfigure, and guessing one
            # from the environment here would configure nothing that runs.
            return make_error(
                "unavailable", "autonomy policy not captured; run through the app factory"
            )
        from sora.application.autonomy_config import (
            normalize_budget_dimension,
            normalize_hours,
        )

        enabled = envelope.payload.get("enabled")
        if not isinstance(enabled, bool):
            return make_error("invalid_request", "enabled must be a boolean")
        try:
            start, end = normalize_hours(
                envelope.payload.get("allowed_start_hour"),
                envelope.payload.get("allowed_end_hour"),
                current_start=int(ctx.autonomy_policy.allowed_start_hour),
                current_end=int(ctx.autonomy_policy.allowed_end_hour),
            )
            budget_changes: dict[str, int] = {}
            for dimension in ("request_count", "input_tokens", "output_tokens"):
                if envelope.payload.get(dimension) is not None:
                    budget_changes[dimension] = normalize_budget_dimension(
                        envelope.payload[dimension], dimension
                    )
        except ValueError as exc:
            return make_error("invalid_request", str(exc))
        event = await ctx.autonomy_config.record(
            enabled=enabled,
            allowed_start_hour=start,
            allowed_end_hour=end,
            request_count=budget_changes.get("request_count"),
            input_tokens=budget_changes.get("input_tokens"),
            output_tokens=budget_changes.get("output_tokens"),
            source_evidence_id=(
                str(envelope.payload["source_evidence_id"])
                if envelope.payload.get("source_evidence_id")
                else None
            ),
        )
        # Fold the full ledger over the values currently in force. The fold is
        # idempotent for these semantics -- the last event always owns the
        # switch and the hours, and absent budget dimensions inherit -- so
        # reading the ledger once here and adopting its snapshot keeps the
        # context, the step service and the diagnostic on one object instead
        # of three copies that can disagree.
        effective = await ctx.autonomy_config.effective(ctx.autonomy_policy, ctx.autonomy_budget)
        was_enabled = bool(ctx.autonomy_policy.enabled)
        now_enabled = bool(effective.policy.enabled)
        ctx.autonomy_policy = effective.policy
        ctx.autonomy_budget = effective.budget
        # Budget semantics: "no new reservations beyond the new cap". Existing
        # holds keep their encumbrance; the next reserve is measured against
        # the new ceiling. Nothing already spent is refunded.
        ctx.steps.update_budget_limits(effective.budget)
        if was_enabled and not now_enabled and ctx.step_coordinator is not None:
            # Constraint ①: turning her off mid-step preempts through the
            # existing path. The attempt ends interrupted, the reservation
            # stays unknown (the call may already be billed), the project
            # stays active -- being switched off is not being cancelled.
            await ctx.step_coordinator.invalidate(reason="autonomy_disabled")
        if not was_enabled and now_enabled and ctx.autonomy_start_heartbeat is not None:
            # Without this, enabling at runtime would only flip a flag nothing
            # ever reads: the heartbeat did not exist because startup did not
            # create it. Starting it is best-effort -- the ledger already has
            # the decision, so a failed start is visible in `autonomy.status`
            # as heartbeat_running=false rather than silently undoing the user.
            try:
                ctx.autonomy_start_heartbeat()
            except Exception:  # noqa: BLE001 - scheduling must not fail the reply
                logger.warning("autonomy.configure could not start the heartbeat")
        status = await _autonomy_status_payload(ctx)
        status["last_event"] = event.to_dict()
        return make_conversation_event("autonomy.state", status)
    if envelope.type == CommandType.AUTONOMY_STATUS:
        # Read-only. The switch and the budget are environment variables read
        # once at startup, so without this the only way to answer "why is she
        # never acting on her own" is to read the source.
        if ctx.steps is None:
            return make_error("unavailable", "step runtime not initialized")
        if ctx.autonomy_policy is None:
            # A context that never captured a policy has no running autonomy to
            # describe. Reporting a re-read of the environment here would be a
            # guess dressed as an observation.
            return make_error(
                "unavailable", "autonomy policy not captured; run through the app factory"
            )
        status = await _autonomy_status_payload(ctx)
        return make_conversation_event("autonomy.state", status)
    if envelope.type == CommandType.INITIATIVE_LIST:
        if ctx.initiatives is None:
            return make_error("unavailable", "initiatives not initialized")
        items = await ctx.initiatives.list_proposed()
        return make_conversation_event("initiative.state", {"candidates": items})
    if envelope.type == CommandType.INITIATIVE_ARBITRATE:
        if ctx.initiatives is None:
            return make_error("unavailable", "initiatives not initialized")
        cid = str(envelope.payload.get("candidate_id", ""))
        if not cid:
            return make_error("initiative_error", "candidate_id required")
        from sora.application.life import InitiativeArbiter

        # 11.8: focus copresence delays proactive candidates — the shell's
        # busy flag cannot override the explicit quiet-coexistence mode.
        focus_busy = False
        if ctx.copresence is not None:
            active = await ctx.copresence.active()
            focus_busy = active is not None and active.get("mode") == "focus"
        decision = await ctx.initiatives.arbitrate(
            cid,
            arbiter=InitiativeArbiter(),
            busy=bool(envelope.payload.get("busy", False)) or focus_busy,
            pending_tools=int(envelope.payload.get("pending_tools", 0)),
        )
        return make_conversation_event(
            "initiative.state",
            {
                "candidate_id": decision.candidate_id,
                "allowed": decision.allowed,
                "reason": decision.reason,
            },
        )
    if envelope.type == CommandType.INITIATIVE_DECIDE:
        if ctx.initiatives is None:
            return make_error("unavailable", "initiatives not initialized")
        cid = str(envelope.payload.get("candidate_id", ""))
        accept = bool(envelope.payload.get("accept", False))
        res = await ctx.initiatives.decide(cid, accept=accept)
        return make_conversation_event("initiative.state", res)
    if envelope.type in {
        CommandType.VAULT_STATUS,
        CommandType.VAULT_UNLOCK,
        CommandType.VAULT_LOCK,
    }:
        if ctx.vault_service is None:
            return make_error("unavailable", "vault service not initialized")
        from sora.application.vault_service import VaultServiceError

        # Design §6.2 fixes the order: invalidate, then cancel, then unload the
        # key. The previous code did the opposite -- it locked first and closed
        # the gate afterwards -- which left a window where the VMK was already
        # gone but a stamp with a matching generation was still honoured, so a
        # step dispatched in that window was authorised against a key that no
        # longer existed and failed as a confusing provider error.
        #
        # Invalidating first is also fail-closed: if lock() then raises, the gate
        # stays shut and the next unlock is a deliberate act rather than a
        # side effect of a failed call.
        if envelope.type == CommandType.VAULT_LOCK and ctx.step_coordinator is not None:
            # `close=True` rather than a plain bump: a generation can happen to
            # match, but the keys are going away, so no further dispatch may be
            # accepted at all. A bump would only refuse *results*.
            try:
                await ctx.step_coordinator.invalidate(reason="vault_lock", close=True)
            except Exception:  # noqa: BLE001 - locking must not fail on this
                pass
        try:
            if envelope.type == CommandType.VAULT_STATUS:
                status = ctx.vault_service.status()
            elif envelope.type == CommandType.VAULT_UNLOCK:
                password = envelope.payload.get("password")
                status = await ctx.vault_service.unlock(
                    password=str(password) if password is not None else None
                )
            else:
                status = await ctx.vault_service.lock(
                    reason=str(envelope.payload.get("reason", "manual"))
                )
        except VaultServiceError as exc:
            return make_error("vault_error", str(exc))
        return make_conversation_event("vault.state", status.to_payload())
    if envelope.type in {
        CommandType.JOINT_ATTENTION_PROPOSE,
        CommandType.JOINT_ATTENTION_ACK,
        CommandType.JOINT_ATTENTION_STATUS,
        CommandType.COPRESENCE_START,
        CommandType.COPRESENCE_END,
        CommandType.COPRESENCE_STATUS,
    }:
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
    if envelope.type in {
        CommandType.SHARED_ACTIVITY_START,
        CommandType.SHARED_ACTIVITY_CONTRIBUTE,
        CommandType.SHARED_ACTIVITY_STATUS,
        CommandType.SHARED_ACTIVITY_PAUSE,
        CommandType.SHARED_ACTIVITY_RESUME,
    }:
        if ctx.shared_activity is None:
            return make_error("unavailable", "shared activity not initialized")
        from sora.application.copresence import SharedActivityError

        try:
            if envelope.type == CommandType.SHARED_ACTIVITY_START:
                state = await ctx.shared_activity.start(
                    joint_attention_id=str(envelope.payload.get("joint_attention_id", "")),
                    participant_roles={
                        "user": str(envelope.payload.get("user_role", "user")),
                        "companion": str(
                            envelope.payload.get("companion_role", "companion")
                        ),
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
            return make_conversation_event(
                "shared.activity.state", {"activities": contributions}
            )
        except SharedActivityError as exc:
            return make_error("shared_activity_error", str(exc))
    if envelope.type == CommandType.CULTURE_MEME_LIST:
        if ctx.culture is None:
            return make_error("unavailable", "culture not initialized")
        items = await ctx.culture.list_memes()
        return make_conversation_event("culture.state", {"memes": items})
    if envelope.type == CommandType.CULTURE_MEME_ADD:
        if ctx.culture is None:
            return make_error("unavailable", "culture not initialized")
        meme = await ctx.culture.remember_meme(text_content=str(envelope.payload.get("text", "")))
        return make_conversation_event("culture.state", {"meme": meme})
    if envelope.type == CommandType.INNER_LIST:
        if ctx.inner is None:
            return make_error("unavailable", "inner not initialized")
        items = await ctx.inner.list_private()
        return make_conversation_event("inner.state", {"thoughts": items})
    if envelope.type == CommandType.INNER_SHARE:
        if ctx.inner is None:
            return make_error("unavailable", "inner not initialized")
        res = await ctx.inner.decide_share(str(envelope.payload.get("thought_id", "")), share=True)
        return make_conversation_event("inner.state", res)
    if envelope.type == CommandType.INNER_HIDE:
        if ctx.inner is None:
            return make_error("unavailable", "inner not initialized")
        res = await ctx.inner.decide_share(str(envelope.payload.get("thought_id", "")), share=False)
        return make_conversation_event("inner.state", res)
    if envelope.type == CommandType.WORLD_INTEREST_LIST:
        if ctx.world is None:
            return make_error("unavailable", "world not initialized")
        return make_conversation_event(
            "world.state", {"interests": await ctx.world.list_interests()}
        )
    if envelope.type == CommandType.WORLD_CLAIM_LIST:
        if ctx.world is None:
            return make_error("unavailable", "world not initialized")
        await ctx.world.expire_old_claims()
        return make_conversation_event("world.state", {"claims": await ctx.world.active_claims()})
    if envelope.type == CommandType.SKILL_LIST:
        if ctx.skills is None:
            return make_error("unavailable", "skills not initialized")
        return make_conversation_event(
            "skill.state", {"capabilities": await ctx.skills.list_capabilities()}
        )
    if envelope.type == CommandType.SIM_PLAN:
        if ctx.simulation is None or ctx.goals is None:
            return make_error("unavailable", "simulation not initialized")
        gid = str(envelope.payload.get("goal_id", ""))
        goal = await ctx.goals.get_goal(gid)
        if goal is None:
            return make_error("sim_error", "goal not found")
        pending = [s["text"] for s in goal["steps"] if s["status"] == "pending"]
        sim = await ctx.simulation.plan_goal(goal_title=goal["title"], pending_steps=pending)
        return make_conversation_event("sim.state", {"simulation": sim})
    if envelope.type == CommandType.SIM_LIST:
        if ctx.simulation is None:
            return make_error("unavailable", "simulation not initialized")
        return make_conversation_event(
            "sim.state", {"simulations": await ctx.simulation.list_simulations()}
        )
    if envelope.type == CommandType.TEMPORAL_LANDMARK_LIST:
        if ctx.temporal is None:
            return make_error("unavailable", "temporal not initialized")
        return make_conversation_event(
            "temporal.state", {"landmarks": await ctx.temporal.list_landmarks()}
        )
    if envelope.type == CommandType.TEMPORAL_LANDMARK_ADD:
        if ctx.temporal is None:
            return make_error("unavailable", "temporal not initialized")
        lm = await ctx.temporal.record_landmark(
            label=str(envelope.payload.get("label", "")),
            kind=str(envelope.payload.get("kind", "milestone")),
        )
        return make_conversation_event("temporal.state", {"landmark": lm})
    if envelope.type == CommandType.REFLECTION_LIST:
        if ctx.reflection is None:
            return make_error("unavailable", "reflection not initialized")
        return make_conversation_event(
            "reflection.state", {"reflections": await ctx.reflection.list_active()}
        )
    if envelope.type == CommandType.REFLECTION_INDUCT:
        if ctx.reflection is None:
            return make_error("unavailable", "reflection not initialized")
        created = await ctx.reflection.maybe_induct_from_assertions()
        return make_conversation_event(
            "reflection.state",
            {"created": created, "reflections": await ctx.reflection.list_active()},
        )
    if envelope.type == CommandType.REFLECTION_CANDIDATES:
        if ctx.reflection is None:
            return make_error("unavailable", "reflection not initialized")
        # The review surface: observations that exist but nobody has agreed are
        # hers. They are never in `reflection.list`'s default answer.
        # Reply type is the command name, like every other command read: the shell
        # matches `expect` against it, and an event name here reads as a mismatch.
        return make_conversation_event(
            "reflection.candidates",
            {"candidates": await ctx.reflection.list_provisional()},
        )
    if envelope.type == CommandType.REFLECTION_PROMOTE:
        if ctx.reflection is None:
            return make_error("unavailable", "reflection not initialized")
        res = await ctx.reflection.promote(
            reflection_id=str(envelope.payload.get("reflection_id", ""))
        )
        if res is None:
            return make_error(
                "reflection_error", "no provisional reflection with that id"
            )
        return make_conversation_event(
            "reflection.promote",
            {"promoted": res, "reflections": await ctx.reflection.list_active()},
        )
    if envelope.type == CommandType.REFLECTION_REJECT:
        if ctx.reflection is None:
            return make_error("unavailable", "reflection not initialized")
        # The other half of the review surface (C3-c): a person declines the
        # observation, and it leaves the queue without ever reaching the prompt.
        # Reply type is the command name, same contract as promote.
        res = await ctx.reflection.reject(
            reflection_id=str(envelope.payload.get("reflection_id", ""))
        )
        if res is None:
            return make_error(
                "reflection_error", "no provisional reflection with that id"
            )
        return make_conversation_event(
            "reflection.reject",
            {"rejected": res, "reflections": await ctx.reflection.list_active()},
        )
    if envelope.type == CommandType.RETENTION_APPLY:
        if ctx.retention is None:
            return make_error("unavailable", "retention not initialized")
        actions = await ctx.retention.apply_retention()
        return make_conversation_event("reflection.state", {"retention": actions})
    if envelope.type == CommandType.VOICE_PROFILES:
        return make_conversation_event(
            "voice.state",
            {"active_profile": ctx.voice_profile, "profiles": ctx.voice_profiles},
        )
    if envelope.type == CommandType.VOICE_SPEAK:
        from sora.ports.voice import speak_or_decline, speak_utterance_queue

        if ctx.synthesizer is None:
            return make_error("unavailable", "voice not initialized")
        text = str(envelope.payload.get("text", ""))
        uid = str(envelope.payload.get("utterance_id", "utt"))
        # Context projection "style_line" (context-unification §2.3): one
        # compact line of how this should sound, from the same emotion and
        # relationship state the chat turns read. Unavailable states yield
        # no style line and the payload stays byte-identical with before.
        style = await _tts_style_line(ctx)
        if envelope.payload.get("queue"):
            segments = await speak_utterance_queue(
                ctx.synthesizer, text_content=text, utterance_id=uid,
                style_instruction=style,
            )
            res = {"utterance_id": uid, "queued": True, "segments": segments}
        else:
            res = await speak_or_decline(
                ctx.synthesizer, text=text, utterance_id=uid,
                style_instruction=style,
            )
        return make_conversation_event("voice.state", res)
    if envelope.type == CommandType.VOICE_TRANSCRIBE:
        from sora.ports.voice import transcribe_or_decline

        if ctx.recognizer is None:
            return make_error("unavailable", "voice not initialized")
        import base64 as _b64

        try:
            audio = _b64.b64decode(str(envelope.payload.get("audio_base64", "")))
        except Exception:  # noqa: BLE001 - malformed base64 from client
            return make_error("voice_error", "invalid audio encoding")
        mime = str(envelope.payload.get("mime_type", "audio/webm"))
        res = await transcribe_or_decline(ctx.recognizer, audio=audio, mime_type=mime)
        return make_conversation_event("voice.state", res)
    if envelope.type == CommandType.CAPABILITIES_LIST:
        if ctx.capability_catalog is None:
            return make_error("unavailable", "capability catalog not assembled")
        return make_conversation_event(
            "cognition.state",
            {
                "capabilities": ctx.capability_catalog.overview(),
                "selected_faces": dict(ctx.selected_faces),
            },
        )
    if envelope.type == CommandType.VOICE_OMNI_START:
        if ctx._realtime_factory is None:
            return make_error("unavailable", "omni realtime not configured")
        if ctx._realtime is not None:
            return make_error("voice_error", "omni realtime session already active")
        # Speech-authority gate the other way (model-face-routing §4.4):
        # starting a call while a chat turn is streaming would play TTS/omni
        # audio and call audio over each other. Refuse with a pointer to the
        # cancel command rather than silently queuing behind the turn.
        # getattr guard: minimal contexts (tests, partial assembly) may hold a
        # runs controller without the tracking surface; refusing to start on a
        # missing method would turn a wiring detail into a user-facing error.
        runs_has_active = getattr(ctx.runs, "has_active_run", None)
        if callable(runs_has_active) and runs_has_active():
            return make_error(
                "voice_error",
                "当前有回复正在生成，暂不能开始语音通话；请先结束该回合"
                "（conversation.cancel）再试。",
            )

        async def _broadcast(kind: str, payload: dict) -> None:
            await ctx.emit("voice.state", payload)

        # Bound method creation: keep a reference so the pump can be cancelled.
        session = ctx._realtime_factory()
        if session is None:
            return make_error("unavailable", "omni realtime not configured")
        # Context snapshot (context-unification §2.1): the session's
        # instructions come from the SAME prompt assembly a text turn uses,
        # plus the cognitive revision for invalidation.
        snapshot = {"instructions": None, "context_revision": 0}
        if ctx.runs is not None:
            with contextlib.suppress(Exception):
                snapshot = await ctx.runs.realtime_context_snapshot()
        try:
            await session.start(
                snapshot.get("instructions"),
                context_revision=int(snapshot.get("context_revision") or 0),
            )
        except Exception as exc:  # noqa: BLE001 - sanitized boundary
            logger.warning("omni realtime start failed: %s", type(exc).__name__)
            return make_error("voice_error", "omni realtime start failed")
        ctx._realtime = session

        async def _account_realtime_usage(payload: dict) -> None:
            # Realtime usage enters the SAME chat-scope ledger as text turns
            # (model-face-routing §4.5): one settled row per response.done,
            # the attempt id names this pump instance so replays stay
            # distinct. Best-effort by contract -- accounting must never break
            # the call it is measuring; a refusal here (exhausted) still
            # records the spend and lets the in-flight audio finish, per
            # "never silently choke audio" (the gate belongs at start, not
            # mid-response).
            if ctx.chat_budget is None or ctx.chat_budget_limits is None:
                return
            try:
                from sora.ports.model import ModelUsage, _usage_from_payload

                # Realtime reports OpenAI Realtime field names
                # (input_tokens/output_tokens); the shared parser speaks the
                # chat-completions pair (prompt_tokens/completion_tokens).
                # Normalize first so both wire families parse.
                normalized = dict(payload)
                if "input_tokens" in normalized and "prompt_tokens" not in normalized:
                    normalized["prompt_tokens"] = normalized["input_tokens"]
                if "output_tokens" in normalized and "completion_tokens" not in normalized:
                    normalized["completion_tokens"] = normalized["output_tokens"]
                usage: ModelUsage | None = _usage_from_payload(normalized)
                if usage is None and isinstance(
                    normalized.get("total_tokens"), int
                ):
                    # Realtime shape {"total_tokens": N} only (the shape our
                    # own omni test uses): neither token side is known, but
                    # the response itself is a fact -- record the request and
                    # leave token dimensions at their reservation (unmeasured
                    # is not zero). Skipping the row would lose even the
                    # request count.
                    usage = ModelUsage(request_count=1)
                if usage is None:
                    return
                attempt = f"call:{call_seq}:{usage_seq[0]}"
                usage_seq[0] += 1
                await ctx.chat_budget.reserve(
                    attempt_id=attempt,
                    scope="chat",
                    limits=ctx.chat_budget_limits(),
                    units={
                        "request_count": 1,
                        "input_tokens": usage.input_tokens or 0,
                        "output_tokens": usage.output_tokens or 0,
                    },
                )
                await ctx.chat_budget.settle(attempt_id=attempt, usage=usage)
            except Exception:  # noqa: BLE001 - ledger failure must not kill audio
                logger.warning("realtime usage accounting failed", exc_info=True)

        call_seq = next(_realtime_call_counter)
        usage_seq = [0]

        async def _pump() -> None:
            # VoiceEvent -> voice.state broadcasts. Persistence is exchange-
            # pair based: the realtime model IS the speech authority
            # (voice-architecture §2.2), so Core must not start a second
            # model turn via conversation.send. When an assistant transcript
            # completes, the confirmed input+assistant pair is committed via
            # commit_external_exchange -- same message rows, same cognitive
            # ingest, same fences as a keyboard turn, but no model stream.
            pending_input: list[str] = []

            async for event in session.events():
                if event.kind == "input_transcript":
                    text = event.data.strip()
                    if text:
                        pending_input.append(text)
                elif event.kind == "audio":
                    await _broadcast(
                        "voice.state",
                        {
                            "omni": True,
                            "audio_base64": event.data,
                            "encoding": "pcm_s16le",
                            "sample_rate": 24000,
                        },
                    )
                elif event.kind == "assistant_transcript":
                    await _broadcast(
                        "voice.state",
                        {"omni": True, "event": "assistant_transcript",
                         "text": event.data},
                    )
                    # The terminal done event closes the exchange pair; commit
                    # only when an input transcript was confirmed before it.
                    if session._assistant_done and pending_input and ctx.runs is not None:
                        user_text = pending_input.pop(0)
                        with contextlib.suppress(Exception):
                            result = await ctx.runs.commit_external_exchange(
                                conversation_id=None,
                                user_text=user_text,
                                assistant_text=session._assistant_transcript,
                            )
                            # Context invalidation (context-unification §2.2):
                            # the cognitive commit bumped the revision; the
                            # live session was started at an older snapshot,
                            # so notify it with a compact delta via its
                            # update_context channel. Failure degrades to a
                            # stale-but-working session, never an error.
                            committed_rev = 0
                            if isinstance(result, dict):
                                committed_rev = int(
                                    (result.get("committed") or {}).get("revision")
                                    or 0
                                )
                            if (
                                committed_rev
                                and getattr(session, "_snapshot_revision", 0)
                                and committed_rev > session._snapshot_revision
                            ):
                                session._snapshot_revision = committed_rev
                                with contextlib.suppress(Exception):
                                    await session.update_context(
                                        "（系统提示：刚才的对话已记入长期记忆，"
                                        "认知状态已更新到 revision "
                                        f"{committed_rev}；如相关请自然使用。）"
                                    )
                elif event.kind in ("input_speech_started", "input_speech_stopped"):
                    await _broadcast(
                        "voice.state",
                        {"omni": True, "event": event.kind},
                    )
                elif event.kind == "usage":
                    await _account_realtime_usage(event.payload)
                    await _broadcast("voice.state", {"omni": True, "usage": event.payload})
                elif event.kind == "error":
                    await _broadcast("voice.state", {"omni": True, "error": event.payload})
                elif event.kind == "session_ended":
                    break
            ctx._realtime = None
            ctx._realtime_pump = None
            await _broadcast("voice.state", {"omni": True, "event": "session_ended"})

        ctx._realtime_pump = asyncio.create_task(_pump(), name="omni-realtime-pump")
        return make_conversation_event("voice.state", {"omni": True, "started": True})
    if envelope.type == CommandType.VOICE_OMNI_AUDIO:
        if ctx._realtime is None:
            return make_error("unavailable", "omni realtime session not active")
        import base64 as _b64o

        try:
            audio = _b64o.b64decode(str(envelope.payload.get("audio_base64", "")))
        except Exception:  # noqa: BLE001
            return make_error("voice_error", "invalid audio encoding")
        try:
            await ctx._realtime.send_audio(audio)
        except Exception:  # noqa: BLE001
            return make_error("voice_error", "omni realtime send failed")
        return make_conversation_event("voice.state", {"omni": True, "sent": True})
    if envelope.type == CommandType.VOICE_OMNI_INTERRUPT:
        if ctx._realtime is not None:
            await ctx._realtime.interrupt()
        return make_conversation_event("voice.state", {"omni": True, "interrupted": True})
    if envelope.type == CommandType.VOICE_OMNI_CLOSE:
        session = ctx._realtime
        pump = ctx._realtime_pump
        ctx._realtime = None
        ctx._realtime_pump = None
        if session is not None:
            await session.close()
        if pump is not None:
            pump.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await pump
        return make_conversation_event("voice.state", {"omni": True, "closed": True})
    if envelope.type == CommandType.CARE_PREF_LIST:
        if ctx.care is None:
            return make_error("unavailable", "care not initialized")
        return make_conversation_event(
            "care.state",
            {
                "preferences": await ctx.care.list_preferences(),
                "boundary": ctx.care.non_dependency_prompt(),
            },
        )
    if envelope.type == CommandType.CARE_RESOURCE_LIST:
        if ctx.care is None:
            return make_error("unavailable", "care not initialized")
        region = envelope.payload.get("region")
        return make_conversation_event(
            "care.state",
            {"resources": await ctx.care.list_resources(str(region) if region else None)},
        )
    if envelope.type == CommandType.IDENTITY_GET:
        if ctx.identity is None:
            return make_error("unavailable", "identity not initialized")
        return make_conversation_event("identity.state", {"latest": await ctx.identity.latest()})
    if envelope.type == CommandType.IDENTITY_DRIFT:
        if ctx.identity is None:
            return make_error("unavailable", "identity not initialized")
        stance = str(envelope.payload.get("stance", ""))
        if not stance:
            return make_error("identity_error", "stance required")
        res = await ctx.identity.detect_drift(stance)
        return make_conversation_event("identity.state", res)
    if envelope.type in {
        CommandType.IDENTITY_HISTORY,
        CommandType.IDENTITY_COMPARE,
        CommandType.IDENTITY_REVERT,
    }:
        if ctx.identity is None:
            return make_error("unavailable", "identity not initialized")
        try:
            if envelope.type == CommandType.IDENTITY_HISTORY:
                raw_limit = envelope.payload.get("limit", 20)
                res = await ctx.identity.history(limit=int(raw_limit or 20))
                return make_conversation_event("identity.state", {"history": res})
            if envelope.type == CommandType.IDENTITY_COMPARE:
                res = await ctx.identity.compare(
                    from_version=int(envelope.payload.get("from_version") or 0),
                    to_version=int(envelope.payload.get("to_version") or 0),
                )
                return make_conversation_event("identity.state", {"comparison": res})
            res = await ctx.identity.revert(
                target_version=int(envelope.payload.get("target_version") or 0),
                note=str(envelope.payload.get("note", "")),
            )
            return make_conversation_event("identity.state", {"reverted": res})
        except (ValueError, TypeError) as exc:
            return make_error("identity_error", str(exc))
    # The backup functions are synchronous: they run the SQLite backup API,
    # SHA-256 whole files and copy trees. Calling them inline stalled the event loop
    # for the whole operation (measured 0 sampler ticks during backup.create, i.e.
    # a full stall of up to ~106 ms on an 8 MiB database, and more as it grows).
    # They run in a worker thread so the WS keeps reading and streaming continues.
    if envelope.type == CommandType.BACKUP_CREATE:
        fn = ctx.backup_fns.get("create")
        if fn is None:
            return make_error("unavailable", "backup not initialized")
        return make_conversation_event("backup.state", {"backup": await asyncio.to_thread(fn)})
    if envelope.type == CommandType.BACKUP_LIST:
        fn = ctx.backup_fns.get("list")
        if fn is None:
            return make_error("unavailable", "backup not initialized")
        return make_conversation_event(
            "backup.state", {"backups": await asyncio.to_thread(fn)}
        )
    if envelope.type == CommandType.BACKUP_VERIFY:
        fn = ctx.backup_fns.get("verify")
        if fn is None:
            return make_error("unavailable", "backup not initialized")
        bid = str(envelope.payload.get("backup_id", ""))
        return make_conversation_event(
            "backup.state", {"verify": await asyncio.to_thread(fn, bid)}
        )
    if envelope.type == CommandType.BACKUP_RESTORE:
        fn = ctx.backup_fns.get("restore")
        if fn is None:
            return make_error("unavailable", "backup not initialized")
        bid = str(envelope.payload.get("backup_id", ""))
        confirm = bool(envelope.payload.get("confirm_overwrite", False))
        res = await asyncio.to_thread(fn, bid, confirm_overwrite=confirm)
        return make_conversation_event("backup.state", {"restore": res})
    if envelope.type == CommandType.BACKUP_INSPECT:
        fn = ctx.backup_fns.get("inspect")
        if fn is None:
            return make_error("unavailable", "backup not initialized")
        bid = str(envelope.payload.get("backup_id", ""))
        return make_conversation_event(
            "backup.state", {"inspect": await asyncio.to_thread(fn, bid)}
        )
    if envelope.type == CommandType.LINEAGE_GET:
        if ctx.lineage is None:
            return make_error("unavailable", "lineage not initialized")
        manifest = await ctx.lineage.ensure()
        return make_conversation_event(
            "lineage.state",
            {"manifest": manifest, "state_digest": await ctx.lineage.state_digest()},
        )
    if envelope.type == CommandType.LINEAGE_FORK:
        if ctx.lineage is None:
            return make_error("unavailable", "lineage not initialized")
        reason = str(envelope.payload.get("reason", ""))
        if not reason:
            return make_error("lineage_error", "reason required")
        manifest = await ctx.lineage.fork(reason)
        return make_conversation_event(
            "lineage.state",
            {"manifest": manifest, "state_digest": await ctx.lineage.state_digest()},
        )
    if envelope.type == CommandType.FORK_DETECT:
        if ctx.lineage is None:
            return make_error("unavailable", "lineage not initialized")
        bid = str(envelope.payload.get("backup_id", ""))
        man_path = Path(ctx.paths.backups) / f"state-{bid}.manifest.json" if ctx.paths else None
        if man_path is None or not man_path.exists():
            return make_error("lineage_error", "backup manifest missing")
        manifest = json.loads(man_path.read_text(encoding="utf-8"))
        db_path = Path(ctx.paths.backups) / str(manifest.get("database_file", ""))
        if not db_path.exists():
            return make_error("lineage_error", "backup database missing")
        candidate = read_backup_state(db_path)
        check = await ctx.lineage.detect(candidate)
        return make_conversation_event("lineage.state", {"fork_check": check, "backup_id": bid})
    if envelope.type == CommandType.LINEAGE_RETIRE:
        if ctx.lineage is None:
            return make_error("unavailable", "lineage not initialized")
        reason = str(envelope.payload.get("reason", ""))
        if not reason:
            return make_error("lineage_error", "reason required")
        manifest = await ctx.lineage.set_instance_state("retired", reason=reason)
        return make_conversation_event(
            "lineage.state",
            {"manifest": manifest, "state_digest": await ctx.lineage.state_digest()},
        )
    if envelope.type == CommandType.MIGRATION_PREPARE:
        fn = ctx.migration_fns.get("prepare")
        if fn is None:
            return make_error("unavailable", "migration not initialized")
        note = str(envelope.payload.get("note", ""))
        return make_conversation_event("migration.state", await fn(note))
    if envelope.type == CommandType.MIGRATION_VERIFY:
        fn = ctx.migration_fns.get("verify")
        if fn is None:
            return make_error("unavailable", "migration not initialized")
        package_dir = str(envelope.payload.get("package_dir", ""))
        token = str(envelope.payload.get("token", ""))
        if not package_dir or not token:
            return make_error("migration_error", "package_dir and token required")
        return make_conversation_event("migration.state", {"verify": fn(Path(package_dir), token)})
    if envelope.type == CommandType.DIAG_GET:
        db_ok = await ctx.db_ok()
        return make_conversation_event(
            "diag.state",
            {
                "core_version": __version__,
                "db_ok": db_ok,
                "providers": dict(ctx.providers),
                "model_profile": ctx.model_profile,
                "voice_profile": ctx.voice_profile,
                "sqlite_vec": ctx.sqlite_vec,
                "data_dir": ctx.data_dir,
                "uptime_ms": ctx.uptime_ms,
            },
        )
    return make_error("unknown_command", f"unknown command type {envelope.type}")


def create_ipc_app(ctx: CoreContext) -> FastAPI:
    app = FastAPI(title="sora-core", version=__version__, docs_url=None, redoc_url=None)

    @app.get("/health")
    async def http_health() -> dict[str, Any]:
        db_ok = await ctx.db_ok()
        return {
            "status": "ok" if db_ok else "degraded",
            "core_version": __version__,
            "db_ok": db_ok,
            "providers": dict(ctx.providers),
            "uptime_ms": ctx.uptime_ms,
            "sqlite_vec": ctx.sqlite_vec,
            "model_profile": ctx.model_profile,
            "voice_profile": ctx.voice_profile,
        }

    @app.get("/onboarding")
    async def http_onboarding() -> dict[str, Any]:
        if ctx.onboarding is None:
            return {"error": "unavailable"}
        snap = await ctx.onboarding.snapshot()
        return asdict(snap)

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        await ws.accept()
        try:
            raw = await ws.receive_json()
        except Exception:
            await ws.close(code=4401)
            return
        try:
            envelope = parse_envelope(raw)
        except ValidationError:
            await ws.send_json(
                make_error("bad_request", "invalid envelope").model_dump(mode="json")
            )
            await ws.close(code=4401)
            return
        provided = envelope.payload.get("token")
        if envelope.type != CommandType.AUTH or not tokens_match(
            ctx.token, str(provided) if provided else None
        ):
            error = make_error("unauthorized", "invalid or missing token")
            error.reply_to = envelope.id
            await ws.send_json(error.model_dump(mode="json"))
            await ws.close(code=4401)
            return
        ack = await handle_command(ctx, envelope)
        ack.reply_to = envelope.id
        await ws.send_json(ack.model_dump(mode="json"))

        async def _push(type_: str, payload: dict[str, Any], seq: int) -> None:
            # The seq belongs on the envelope, which is the wire format, rather
            # than duplicated inside the payload where the two could disagree.
            event = make_conversation_event(type_, payload)
            event.seq = seq
            await ws.send_json(event.model_dump(mode="json"))

        ctx.add_emitter(_push)
        try:
            while True:
                raw = await ws.receive_json()
                try:
                    envelope = parse_envelope(raw)
                except ValidationError as exc:
                    await ws.send_json(
                        make_error(
                            "bad_request", f"invalid envelope: {exc.error_count()} errors"
                        ).model_dump(mode="json")
                    )
                    continue
                reply = await handle_command(ctx, envelope)
                reply.reply_to = envelope.id
                await ws.send_json(reply.model_dump(mode="json"))
        except WebSocketDisconnect:
            return
        finally:
            ctx.remove_emitter(_push)

    return app
