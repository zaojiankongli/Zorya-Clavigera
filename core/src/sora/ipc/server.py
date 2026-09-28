from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict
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

EmitFn = Callable[[str, dict[str, Any]], Awaitable[None]]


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
        perception: Any | None = None,
        activity: Any | None = None,
        indexing: Any | None = None,
        emotion: Any | None = None,
        relationship: Any | None = None,
        episodes: Any | None = None,
        goals: Any | None = None,
        initiatives: Any | None = None,
        vault_service: Any | None = None,
        joint_attention: Any | None = None,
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
        voice_profile: str = "disabled",
        voice_profiles: list[dict[str, Any]] | None = None,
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
        self.perception = perception
        self.activity = activity
        self.indexing = indexing
        self.emotion = emotion
        self.relationship = relationship
        self.episodes = episodes
        self.goals = goals
        self.initiatives = initiatives
        self.vault_service = vault_service
        self.joint_attention = joint_attention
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
        self.voice_profile = voice_profile
        self.voice_profiles = voice_profiles or []
        self.care = care
        self.identity = identity
        self.lineage = lineage
        self.migration_fns = migration_fns or {}
        self.backup_fns = backup_fns or {}
        self.paths = paths
        self.gateway = gateway
        self.committer = committer
        self._emitters: list[EmitFn] = []
        self.started_at = time.monotonic()

    def add_emitter(self, emit: EmitFn) -> None:
        if emit not in self._emitters:
            self._emitters.append(emit)

    def remove_emitter(self, emit: EmitFn) -> None:
        try:
            self._emitters.remove(emit)
        except ValueError:
            pass

    async def emit(self, type_: str, payload: dict[str, Any]) -> None:
        # Broadcast to every authenticated window (M1 multi-view consistency).
        for emit in list(self._emitters):
            try:
                await emit(type_, payload)
            except Exception:
                continue

    @property
    def uptime_ms(self) -> int:
        return int((time.monotonic() - self.started_at) * 1000)

    async def db_ok(self) -> bool:
        return await self._health_fn()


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


async def handle_command(ctx: CoreContext, envelope: Envelope) -> Envelope:
    if envelope.v != PROTOCOL_V:
        return make_error("unsupported_protocol", f"unsupported protocol version {envelope.v}")
    if envelope.type == CommandType.HELLO:
        return make_hello_ack(core_version=__version__, data_dir=ctx.data_dir)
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
        return make_hello_ack(core_version=__version__, data_dir=ctx.data_dir)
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
    if envelope.type == CommandType.PROJECT_CREATE:
        if ctx.activity is None:
            return make_error("unavailable", "activity not initialized")
        title = str(envelope.payload.get("title", "共同故事"))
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
        projects = await ctx.activity.list_projects()
        return make_conversation_event("project.state", {"projects": projects})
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
        if envelope.payload.get("queue"):
            segments = await speak_utterance_queue(
                ctx.synthesizer, text_content=text, utterance_id=uid
            )
            res = {"utterance_id": uid, "queued": True, "segments": segments}
        else:
            res = await speak_or_decline(ctx.synthesizer, text=text, utterance_id=uid)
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

        async def _push(type_: str, payload: dict[str, Any]) -> None:
            await ws.send_json(make_conversation_event(type_, payload).model_dump(mode="json"))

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
