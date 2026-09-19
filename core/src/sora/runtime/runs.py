from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from sora.application.conversation import (
    ConversationStore,
    MessageStatus,
    RunStatus,
    ToolOpState,
)
from sora.persona.assembly import build_persona
from sora.ports.model import ConversationModel

EmitFn = Callable[[str, dict[str, Any]], Awaitable[None]]


@dataclass
class ActiveRun:
    run_id: str
    conversation_id: str
    task: asyncio.Task
    cancelled: bool = False


def assemble_system_prompt(*, nickname: str | None, offline: bool) -> str:
    return build_persona(nickname=nickname, offline=offline).to_prompt()


class RunController:
    def __init__(
        self,
        store: ConversationStore,
        model: ConversationModel,
        emit: EmitFn,
        *,
        stream_timeout_s: float = 60.0,
        max_retries: int = 1,
        cognition: Any | None = None,
        entities: Any | None = None,
        attention: Any | None = None,
        metacog: Any | None = None,
        activity: Any | None = None,
        indexing: Any | None = None,
        emotion: Any | None = None,
        relationship: Any | None = None,
        culture: Any | None = None,
        world: Any | None = None,
        inner: Any | None = None,
        care: Any | None = None,
        identity: Any | None = None,
        reflection: Any | None = None,
        tools: Any | None = None,
        max_tool_rounds: int = 3,
    ) -> None:
        self._store = store
        self._model = model
        self._emit = emit
        self._stream_timeout_s = stream_timeout_s
        self._max_retries = max_retries
        self._cognition = cognition
        self._entities = entities
        self._attention = attention
        self._metacog = metacog
        self._activity = activity
        self._indexing = indexing
        self._emotion = emotion
        self._relationship = relationship
        self._culture = culture
        self._world = world
        self._inner = inner
        self._care = care
        self._identity = identity
        self._reflection = reflection
        self._tools = tools
        self._max_tool_rounds = max_tool_rounds
        self._active: dict[str, ActiveRun] = {}
        self._by_conversation: dict[str, str] = {}

    def active_run_for(self, conversation_id: str) -> str | None:
        return self._by_conversation.get(conversation_id)

    async def cancel(self, run_id: str) -> bool:
        run = await self._store.get_run(run_id)
        if run is None:
            return False
        active = self._active.get(run_id)
        if active:
            active.cancelled = True
            active.task.cancel()
        if run.status in {
            RunStatus.COMPLETE.value,
            RunStatus.CANCELLED.value,
            RunStatus.ERROR.value,
        }:
            return True
        await self._store.set_run_status(run_id, RunStatus.CANCELLED.value, ended=True)
        # Mark incomplete assistant message for this run as cancelled.
        history = await self._store.history(run.conversation_id, limit=500)
        for msg in history:
            if msg.run_id == run_id and msg.status == MessageStatus.STREAMING.value:
                await self._store.set_message_status(msg.id, MessageStatus.CANCELLED.value)
                await self._emit(
                    "conversation.run_state",
                    {
                        "run_id": run_id,
                        "conversation_id": run.conversation_id,
                        "status": RunStatus.CANCELLED.value,
                        "message_id": msg.id,
                    },
                )
        await self._emit(
            "conversation.run_state",
            {
                "run_id": run_id,
                "conversation_id": run.conversation_id,
                "status": RunStatus.CANCELLED.value,
            },
        )
        self._cleanup(run_id)
        return True

    def _cleanup(self, run_id: str) -> None:
        active = self._active.pop(run_id, None)
        if active:
            cid = active.conversation_id
            if self._by_conversation.get(cid) == run_id:
                self._by_conversation.pop(cid, None)

    async def send(
        self,
        *,
        conversation_id: str | None,
        text: str,
        nickname: str | None = None,
        offline: bool | None = None,
    ) -> dict[str, Any]:
        content = text.strip()
        if not content:
            raise ValueError("empty message")
        if conversation_id is None:
            conversation_id = await self._store.create_conversation()

        # offline persona is a property of the model actually in use, not a flag
        # the caller can forget to update (real-model integration 2026-09)
        if offline is None:
            offline = self._model.profile_id == "offline-v1"

        # Single active run per conversation.
        existing = self._by_conversation.get(conversation_id)
        if existing:
            await self.cancel(existing)

        user_msg = await self._store.insert_message(
            conversation_id=conversation_id,
            role="user",
            content=content,
            status=MessageStatus.COMPLETE.value,
        )
        run_id = await self._store.create_run(
            conversation_id=conversation_id,
            provider_profile=self._model.profile_id,
        )
        assistant_msg = await self._store.insert_message(
            conversation_id=conversation_id,
            role="assistant",
            content="",
            status=MessageStatus.STREAMING.value,
            run_id=run_id,
        )
        await self._store.set_run_status(run_id, RunStatus.STREAMING.value)
        await self._emit(
            "conversation.message",
            {
                "id": user_msg,
                "conversation_id": conversation_id,
                "role": "user",
                "content": content,
                "status": MessageStatus.COMPLETE.value,
            },
        )
        await self._emit(
            "conversation.run_state",
            {
                "run_id": run_id,
                "conversation_id": conversation_id,
                "status": RunStatus.STREAMING.value,
                "message_id": assistant_msg,
            },
        )
        # Schema-compatible raw interaction evidence (not Shared Episode).
        await self._store.insert_evidence(
            conversation_id=conversation_id,
            run_id=run_id,
            kind="user_turn",
            source="conversation.send",
            content=content,
        )
        if self._cognition is not None:
            await self._ingest_user_memory(
                conversation_id=conversation_id, run_id=run_id, content=content
            )
        if self._activity is not None:
            await self._maybe_shared_story(conversation_id=conversation_id, content=content)
        if self._emotion is not None:
            try:
                result = await self._emotion.record_user_affect_statement(
                    content=content, event_ref=f"user_msg:{conversation_id}"
                )
                if result:
                    await self._emit("emotion.updated", result)
            except Exception:
                pass
        if self._relationship is not None:
            try:
                rel = await self._relationship.ingest_user_signal(content)
                if rel:
                    await self._emit("relationship.updated", {"trust": rel["trust"]})
            except Exception:
                pass
        if self._culture is not None:
            try:
                from sora.inner.culture import SharedCultureStore

                cue = SharedCultureStore.meme_cue(content)
                if cue:
                    meme = await self._culture.remember_meme(text_content=cue)
                    await self._emit("culture.updated", {"meme": meme})
            except Exception:
                pass
        if self._world is not None:
            try:
                topic = self._world.extract_interest(content)
                if topic:
                    await self._world.add_interest(topic)
                    await self._emit("world.updated", {"interest": topic})
            except Exception:
                pass
        if self._inner is not None:
            try:
                # Companion-private thoughts stay out of user facts by default.
                draft = self._inner.maybe_capture_private(content)
                if draft:
                    await self._inner.add_thought(content=draft, kind="draft")
            except Exception:
                pass
        if self._care is not None:
            try:
                topic = self._care.extract_sensitive(content)
                if topic:
                    await self._care.add_preference(topic=topic, preference=f"用户对{topic}敏感")
                    await self._emit("care.updated", {"topic": topic})
            except Exception:
                pass

        task = asyncio.create_task(
            self._run_stream(
                run_id=run_id,
                conversation_id=conversation_id,
                assistant_msg=assistant_msg,
                user_text=content,
                nickname=nickname,
                offline=offline,
            )
        )
        self._active[run_id] = ActiveRun(run_id=run_id, conversation_id=conversation_id, task=task)
        self._by_conversation[conversation_id] = run_id
        return {
            "conversation_id": conversation_id,
            "run_id": run_id,
            "user_message_id": user_msg,
            "assistant_message_id": assistant_msg,
        }

    async def _run_stream(
        self,
        *,
        run_id: str,
        conversation_id: str,
        assistant_msg: str,
        user_text: str,
        nickname: str | None,
        offline: bool,
    ) -> None:
        system = assemble_system_prompt(nickname=nickname, offline=offline)
        if self._relationship is not None:
            try:
                system += "\n" + await self._relationship.prompt_snippet()
            except Exception:
                pass
        if self._care is not None:
            try:
                system += "\n" + self._care.non_dependency_prompt()
                prefs = await self._care.list_preferences()
                if prefs:
                    tips = "；".join(p["preference"] for p in prefs[:5])
                    system += f"\n用户关怀偏好：{tips}"
            except Exception:
                pass
        if self._reflection is not None:
            try:
                refs = await self._reflection.list_active(limit=3)
                if refs:
                    system += "\n近期反思（非用户事实）：" + "；".join(r["text"] for r in refs[:3])
            except Exception:
                pass
        try:
            tool_notes = await self._store.recent_tool_evidence(4)
            if tool_notes:
                lines = "\n".join(f"- {n['kind']}：{n['content']}" for n in tool_notes)
                system += "\n近期工具记录（历史事实，供参考；不代表本次请求）：\n" + lines
        except Exception:
            pass
        if self._activity is not None:
            try:
                agreements = await self._activity.active_agreements()
                if agreements:
                    lines = "; ".join(a["text"] for a in agreements[:8])
                    system += f"\n相处约定（应遵守）：{lines}"
            except Exception:
                pass
        if self._cognition is not None:
            try:
                retrieved = await self._cognition.search_active(user_text, limit=5)
                action = "answer"
                if self._metacog is not None:
                    top = max((a.confidence for a in retrieved), default=0.0)
                    assessment = await self._metacog.assess(
                        query=user_text, hit_count=len(retrieved), top_confidence=top
                    )
                    action = assessment["decided_action"]
                if retrieved and action == "answer":
                    facts = "; ".join(a.display() for a in retrieved)
                    system = system + f"\n已知用户断言（可能过期，以最新为准）：{facts}"
                elif action == "abstain":
                    system = system + (
                        "\n若用户询问你没有可靠证据的事实，明确说不知道或请求确认，不要编造。"
                    )
                elif action == "clarify":
                    system = system + ("\n若信息可能冲突或证据不足，先向用户确认再陈述。")
            except Exception:
                pass
        hist_rows = await self._store.history(conversation_id, limit=40)
        history = [
            {"role": m.role, "content": m.content}
            for m in hist_rows
            if m.id != assistant_msg and m.content
        ]
        # drop the just-inserted user turn: user_text carries it, keeping both
        # duplicates the message in the provider request (found in review 2026-09-19)
        if history and history[-1]["role"] == "user":
            history.pop()
        tool_defs: list[dict[str, Any]] | None = None
        if self._tools is not None and getattr(self._model, "supports_tools", False):
            from sora.capability.tools import openai_tool_defs

            tool_defs = openai_tool_defs()
            system += (
                "\n你可以调用提供的工具：低风险工具会自动执行并把结果回传给你；"
                "需批准的工具在你调用后会请求用户批准，在你确认前不要假设它已执行。"
            )
        seq = 0
        assembled = ""
        exchange: list[dict[str, Any]] = []
        round_no = 0
        try:

            async def _consume(round_tool_calls: list[dict[str, Any]]) -> None:
                nonlocal assembled, seq
                stream = self._model.stream(
                    system=system,
                    history=history + exchange,
                    user_text=user_text,
                    tools=tool_defs,
                )
                async for chunk in stream:
                    if chunk.tool_call is not None:
                        round_tool_calls.append(chunk.tool_call)
                        continue
                    if chunk.text:
                        assembled += chunk.text
                        await self._store.append_message_content(assistant_msg, chunk.text)
                        await self._emit(
                            "conversation.delta",
                            {
                                "run_id": run_id,
                                "conversation_id": conversation_id,
                                "message_id": assistant_msg,
                                "seq": seq,
                                "text": chunk.text,
                                "done": False,
                            },
                        )
                        seq += 1

            while True:
                round_tool_calls: list[dict[str, Any]] = []
                try:
                    await asyncio.wait_for(
                        _consume(round_tool_calls), timeout=self._stream_timeout_s
                    )
                except TimeoutError:
                    await self._store.set_message_status(
                        assistant_msg,
                        MessageStatus.ERROR.value,
                        content=assembled + "\n（流式超时）",
                    )
                    await self._store.set_run_status(
                        run_id,
                        RunStatus.ERROR.value,
                        error="stream timeout",
                        ended=True,
                    )
                    await self._emit(
                        "conversation.run_state",
                        {
                            "run_id": run_id,
                            "conversation_id": conversation_id,
                            "status": RunStatus.ERROR.value,
                            "error": "stream timeout",
                        },
                    )
                    return

                if not round_tool_calls or self._tools is None:
                    break  # plain completion → finalize

                # bounded model-initiated tool loop (real-model integration)
                round_no += 1
                if round_no > self._max_tool_rounds:
                    note = "\n（工具调用轮次已达上限，本轮停止继续调用工具。）"
                    assembled += note
                    await self._store.append_message_content(assistant_msg, note)
                    await self._emit(
                        "conversation.delta",
                        {
                            "run_id": run_id,
                            "conversation_id": conversation_id,
                            "message_id": assistant_msg,
                            "seq": seq,
                            "text": note,
                            "done": False,
                        },
                    )
                    seq += 1
                    break

                waiting_approval = False
                executed: list[dict[str, Any]] = []
                for tc in round_tool_calls:
                    res = await self._tools.propose(
                        name=str(tc.get("name", "")),
                        args=tc.get("arguments") or {},
                        run_id=run_id,
                    )
                    call_id = str(tc.get("id") or tc.get("name"))
                    if res.get("requires_approval"):
                        waiting_approval = True
                    else:
                        executed.append(
                            {
                                "call_id": call_id,
                                "name": str(tc.get("name", "")),
                                "args": tc.get("arguments") or {},
                                "result": res.get("result"),
                            }
                        )

                if waiting_approval:
                    # honest stop: never assume approval or execution
                    note = (
                        "\n（我发起了需要你批准的工具操作，请通过批准流程确认；"
                        "在你确认前我不会假设它已执行。）"
                    )
                    assembled += note
                    await self._store.append_message_content(assistant_msg, note)
                    await self._emit(
                        "conversation.delta",
                        {
                            "run_id": run_id,
                            "conversation_id": conversation_id,
                            "message_id": assistant_msg,
                            "seq": seq,
                            "text": note,
                            "done": False,
                        },
                    )
                    seq += 1
                    break

                # feed executed results back and continue the same turn
                exchange.append(
                    {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": e["call_id"],
                                "type": "function",
                                "function": {
                                    "name": e["name"],
                                    "arguments": json.dumps(e["args"], ensure_ascii=False),
                                },
                            }
                            for e in executed
                        ],
                    }
                )
                for e in executed:
                    exchange.append(
                        {
                            "role": "tool",
                            "tool_call_id": e["call_id"],
                            "content": json.dumps(
                                {"state": "succeeded", "result": e["result"]},
                                ensure_ascii=False,
                            ),
                        }
                    )
                user_text = ""

            await self._store.set_message_status(
                assistant_msg, MessageStatus.COMPLETE.value, content=assembled
            )
            await self._store.set_run_status(run_id, RunStatus.COMPLETE.value, ended=True)
            await self._store.insert_evidence(
                conversation_id=conversation_id,
                run_id=run_id,
                kind="assistant_turn",
                source=self._model.profile_id,
                content=assembled,
            )
            await self._emit(
                "conversation.delta",
                {
                    "run_id": run_id,
                    "conversation_id": conversation_id,
                    "message_id": assistant_msg,
                    "seq": seq,
                    "text": "",
                    "done": True,
                },
            )
            await self._emit(
                "conversation.message",
                {
                    "id": assistant_msg,
                    "conversation_id": conversation_id,
                    "role": "assistant",
                    "content": assembled,
                    "status": MessageStatus.COMPLETE.value,
                },
            )
        except asyncio.CancelledError:
            # Partial content stays; status cancelled — never claim complete.
            await self._store.set_message_status(assistant_msg, MessageStatus.CANCELLED.value)
            run = await self._store.get_run(run_id)
            if run and run.status not in {RunStatus.CANCELLED.value, RunStatus.COMPLETE.value}:
                await self._store.set_run_status(run_id, RunStatus.CANCELLED.value, ended=True)
            await self._emit(
                "conversation.run_state",
                {
                    "run_id": run_id,
                    "conversation_id": conversation_id,
                    "status": RunStatus.CANCELLED.value,
                    "message_id": assistant_msg,
                },
            )
        except Exception as exc:  # noqa: BLE001
            await self._store.set_message_status(assistant_msg, MessageStatus.ERROR.value)
            await self._store.set_run_status(
                run_id, RunStatus.ERROR.value, error=str(exc), ended=True
            )
            await self._emit(
                "conversation.run_state",
                {
                    "run_id": run_id,
                    "conversation_id": conversation_id,
                    "status": RunStatus.ERROR.value,
                    "error": str(exc),
                },
            )
        finally:
            self._cleanup(run_id)

    async def _ingest_user_memory(
        self, *, conversation_id: str, run_id: str | None, content: str
    ) -> None:
        """Evidence + explicit user-stated assertions only (C0)."""
        from sora.cognition.store import extract_user_assertions

        cog = self._cognition
        try:
            evidence_id = await cog.append_evidence(
                content=content,
                source="conversation.send",
                kind="user_turn",
                conversation_id=conversation_id,
                run_id=run_id,
            )
            for item in extract_user_assertions(content):
                a = await cog.upsert_assertion(
                    subject=item["subject"],
                    predicate=item["predicate"],
                    object=item["object"],
                    source_evidence_id=evidence_id,
                )
                if a is not None and self._indexing is not None:
                    try:
                        await self._indexing.enqueue_from_assertion(a.id)
                    except Exception:
                        pass
            retrieved = await cog.search_active(content, limit=5)
            recent = [{"role": "user", "content": content[-200:]}]
            await cog.save_working_memory(
                conversation_id=conversation_id,
                retrieved=[{"id": a.id, "display": a.display()} for a in retrieved],
                recent=recent,
            )
            meta = None
            if self._metacog is not None:
                top = max((a.confidence for a in retrieved), default=0.0)
                meta = await self._metacog.assess(
                    query=content, hit_count=len(retrieved), top_confidence=top
                )
            entity_labels: list[str] = []
            if self._entities is not None:
                for item in extract_user_assertions(content):
                    if item["predicate"] == "name":
                        ent = await self._entities.resolve_or_create(item["object"])
                        entity_labels.append(ent["canonical_label"])
            if self._attention is not None:
                await self._attention.set_focus(
                    conversation_id=conversation_id,
                    current_entities=entity_labels,
                    retrieved_memories=[a.display() for a in retrieved],
                    open_questions=[meta["decided_action"]] if meta else [],
                )
            await self._emit(
                "memory.updated",
                {
                    "conversation_id": conversation_id,
                    "retrieved": [a.display() for a in retrieved],
                    "metacognition": meta,
                    "entities": entity_labels,
                },
            )
        except Exception:
            # Cognition failure must not break conversation turn.
            pass

    async def _maybe_shared_story(self, *, conversation_id: str, content: str) -> None:
        """Rule-triggered shared story project (C0)."""
        act = self._activity
        try:
            if any(k in content for k in ("一起写", "共写", "写个故事", "共同故事", "合作写")):
                projects = await act.list_projects(limit=5)
                story = next((p for p in projects if p["status"] == "active"), None)
                if story is None:
                    story = await act.create_story(title="共同故事")
                else:
                    story = await act.get_project(story["project_id"])
                if story:
                    await act.append_contribution(
                        project_id=story["project_id"], author="user", content=content
                    )
                    await self._emit(
                        "project.updated",
                        {
                            "project_id": story["project_id"],
                            "current_version": (await act.get_project(story["project_id"]))[
                                "current_version"
                            ],
                        },
                    )
        except Exception:
            pass

    async def run_save_note(
        self,
        *,
        notes_dir: Any,
        text: str,
        idempotency_key: str,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        """Legacy helper — prefer ToolRuntime.propose/approve for M1 tools."""
        op_id = str(uuid4())
        args_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        state, is_new = await self._store.claim_tool_operation(
            operation_id=op_id,
            run_id=run_id,
            name="save_note",
            args_hash=args_hash,
            idempotency_key=idempotency_key,
            initial_state=ToolOpState.RUNNING.value,
        )
        if not is_new:
            return {"operation_id": op_id, "state": state, "duplicate": True}
        path = notes_dir / f"{idempotency_key}.json"
        notes_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"text": text, "idempotency_key": idempotency_key}, ensure_ascii=False),
            encoding="utf-8",
        )
        await self._store.finish_tool_operation(op_id, state=ToolOpState.SUCCEEDED.value)
        return {"operation_id": op_id, "state": ToolOpState.SUCCEEDED.value, "duplicate": False}
