from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from sora import __version__
from sora.application.conversation import ConversationStore
from sora.application.onboarding import OnboardingService
from sora.config import PROTOCOL_V, PROVIDER_STATUS
from sora.gateway.admin import admin_dist_dir, register_admin_routes
from sora.ipc.auth import tokens_match
from sora.presence.presentation import PresentationState, default_presentation
from sora.protocol import (
    CommandType,
    Envelope,
    make_conversation_event,
    make_error,
    parse_envelope,
)
from sora.runtime.runs import RunController

EmitFn = Callable[[str, dict[str, Any], int], Awaitable[None]]

logger = logging.getLogger(__name__)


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
        # B4: the mounted content packs (a PackScan) or None when nothing was
        # scanned. `diag.get` reports what verified and what was refused.
        content_packs: Any | None = None,
        # B4 收口：生效的人格选择（PersonaSelection），diag 报告回退原因。
        persona_selection: Any | None = None,
        # 通过校验但转换失败的人格包 ((pack_id, reason), ...)；diag 用它区分
        # 「没装人格包」与「装了但用不了」。`diag.get` 读取。
        persona_pack_failures: Any | None = None,
        step_coordinator: Any | None = None,
        autonomy_policy: Any | None = None,
        # `autonomy_budget` is the **caps** (a BudgetLimits); `autonomy_ledger`
        # is the store that records what has been spent against them. Two
        # different objects with confusingly similar names -- passing the caps
        # where a store is expected is how `background_budget` silently became
        # None (life.py handed it to EnergyStore.background_budget_view, which
        # called `.snapshot()` on limits and had the AttributeError swallowed).
        autonomy_budget: Any | None = None,
        autonomy_ledger: Any | None = None,
        autonomy_config: Any | None = None,
        # F1 chat guard: the chat-scope ledger + its limit resolver. None on
        # the offline profile (no gateway, nothing to report but the fact).
        chat_budget: Any | None = None,
        chat_budget_limits: Any | None = None,
        indexing: Any | None = None,
        emotion: Any | None = None,
        relationship: Any | None = None,
        goals: Any | None = None,
        initiatives: Any | None = None,
        # The PROACTIVE SPEAKER (P-244). It was already assembled in app.py and
        # handed to RunController (for the "welcome back" line), but never held
        # on the context -- so no handler could read why it stayed quiet, and the
        # only remaining evidence was the absence of a message. Declared here
        # because ``initiative.list`` reads it; a handler must not reach a
        # service the context does not name (test_core_context_contract).
        initiative_speaker: Any | None = None,
        # B3 follow-up: the consumer of the turn observation bus. Held on the
        # context because `diag.get` reads it -- a handler must not reach a
        # service the context does not name (test_core_context_contract).
        turn_diagnostics: Any | None = None,
        intentions: Any | None = None,
        # 主动回响生产者（memory_echo）通过 requires 读取经历库。
        episodes: Any | None = None,
        vault_service: Any | None = None,
        # Sealed boot (S2b): what to do once the user unlocks a vault that had no
        # key at startup. Installed after construction (LATE_BOUND) by
        # ``app.run_forever``, which is why it is a callback and not a service.
        on_vault_unlocked: Callable[[], Awaitable[None]] | None = None,
        # Sealed boot (S4): TRUE only on the minimal context served while a
        # key-less boot waits for the unlock, so `vault.status` can tell the shell
        # "this is not a broken Core, it is a locked one". A boolean on the context
        # rather than a flag read from the environment because the assembled
        # runtime must report FALSE without anyone remembering to clear it -- the
        # two contexts are different objects and only one of them is blocked.
        startup_blocked: bool = False,
        #: Why it is blocked, as a closed token the shell maps to its own words.
        #: None when not blocked. Currently only "vault-locked".
        startup_block_reason: str | None = None,
        joint_attention: Any | None = None,
        shared_activity: Any | None = None,
        copresence: Any | None = None,
        temporal: Any | None = None,
        culture: Any | None = None,
        inner: Any | None = None,
        world: Any | None = None,
        skills: Any | None = None,
        # SkillFileStore (H5): the file-backed skill bodies. Handlers own
        # view/disable/delete so the acceptance criterion "用户可以查看、禁用和
        # 删除每个技能" (capability-skill-growth-v1 §15) has a surface at all --
        # before this the store was reachable only from the tool runtime, so
        # nothing in the app could remove a skill she had learned.
        skill_store: Any | None = None,
        simulation: Any | None = None,
        reflection: Any | None = None,
        retention: Any | None = None,
        synthesizer: Any | None = None,
        recognizer: Any | None = None,
        companion_life: Any | None = None,
        needs: Any | None = None,
        agenda: Any | None = None,
        energy: Any | None = None,
        # screen presence (P-134): how long a window has been visible. Live
        # state, never a record about the person -- the handler answers the
        # heartbeat, the initiative speaker reads the minutes.
        presence: Any | None = None,
        # 手动在场状态（Starlit 借题）：用户显式声明，持久化；user_presence.*
        # 处理器与主动性 speaker 读取。
        user_presence: Any | None = None,
        # 健康看板（Super-agent 借题）：每个后台部件的连续失败计数；
        # diag.get 只投影非健康部分。
        health: Any | None = None,
        # 对象仓读口（utterance-ledger §3）：消息行只带引用，`asset.get` 用
        # 它把一段字节取回给壳。None = 没有对象仓（最小上下文）。
        utterance_assets: Any | None = None,
        # her-day slice: the factual record of what she did today; the
        # life.status handler reads it into the card payload.
        life_day: Any | None = None,
        # her diary (audit G-09): one entry per local day, Core-owned.
        diary: Any | None = None,
        diary_writer: Any | None = None,
        # P-203: 她想知道的事 (product spec §2).
        curiosity: Any | None = None,
        curiosity_producer: Any | None = None,
        curiosity_sweep: Any | None = None,
        # clock-change slice (temporal-rituals §5 step 2): the machine's own
        # clock and timezone. The diagnostic surface quotes it, so the zone the
        # machine is in is a fact somebody can look at.
        clock_watch: Any | None = None,
        # retention §4/§13: the capacity read (what is stored, how fast it
        # grows, what a retention policy would shed). The settings page
        # reads it; it is a measurement and it never deletes anything.
        capacity: Any | None = None,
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
        memory: Any | None = None,
    ) -> None:
        self.token = token
        self.data_dir = data_dir
        self._health_fn = health_fn
        self.sqlite_vec = sqlite_vec
        self.providers = dict(providers if providers is not None else PROVIDER_STATUS)
        self.onboarding = onboarding
        self.presentation = presentation or default_presentation()
        # P-317: whether the person pinned her face themselves. Until they do,
        # her mood drives it (presentation.get applies presentation_from_mood).
        # Measured 2026-10-28: nothing in production ever set the face at all --
        # the shell only ever called reset/get, so emotion stayed "neutral"
        # forever while Core computed a real mood every turn.
        self.presentation_emotion_pinned = False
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
        self.goals = goals
        self.initiatives = initiatives
        self.initiative_speaker = initiative_speaker
        self.turn_diagnostics = turn_diagnostics
        self.content_packs = content_packs
        self.persona_selection = persona_selection
        self.persona_pack_failures = persona_pack_failures
        self.intentions = intentions
        self.episodes = episodes
        #: 记忆系统 provider（MemoryPort 实现）：native 或 independent。
        self.memory = memory
        self.vault_service = vault_service
        self.on_vault_unlocked = on_vault_unlocked
        self.startup_blocked = startup_blocked
        self.startup_block_reason = startup_block_reason
        self.joint_attention = joint_attention
        self.shared_activity = shared_activity
        self.copresence = copresence
        self.temporal = temporal
        self.culture = culture
        self.inner = inner
        self.world = world
        self.skills = skills
        self.skill_store = skill_store
        self.simulation = simulation
        self.reflection = reflection
        self.retention = retention
        self.synthesizer = synthesizer
        self.recognizer = recognizer
        # companion-life-slice §1: her own schedule/availability + interests.
        self.companion_life = companion_life
        # needs-signal-slice: eight regulation signals (goals-life §2).
        self.needs = needs
        # agenda-reminder: the plan view + overdue sweep (goals-life §7).
        self.agenda = agenda
        # energy-load: the load read face (goals-life §8). No table of its own.
        self.energy = energy
        # screen presence (P-134): live window-visibility stretches.
        self.presence = presence
        self.user_presence = user_presence
        self.health = health
        self.utterance_assets = utterance_assets
        # her-day slice: 「她的一天」 -- read by life.status for the card.
        self.life_day = life_day
        self.diary = diary
        self.diary_writer = diary_writer
        # P-203: 她想知道的事 -- the queue of questions she has not asked yet.
        self.curiosity = curiosity
        # P-204: the producer that derives questions from rows that already exist.
        self.curiosity_producer = curiosity_producer
        # P-207: the throttled runner, so the surface can report the last sweep.
        self.curiosity_sweep = curiosity_sweep
        # clock-change slice: the machine's own clock and timezone.
        self.clock_watch = clock_watch
        # retention §4/§13: the capacity read.
        self.capacity = capacity
        self.voice_profile = voice_profile
        self.voice_profiles = voice_profiles or []
        # Stage-2 realtime session (omni-voice-plan §7-P2): the factory is
        # None unless configured -- start then reports unavailable honestly.
        self._realtime_factory = realtime_factory
        self._realtime: Any | None = None
        self._realtime_pump: asyncio.Task[None] | None = None
        # 这一通电话属于哪个会话（R2）：每一对确认过的问答都要落回同一个会话，
        # 以前固定传 None，历史被拆成一串两行会话。
        self._realtime_conversation_id: str | None = None
        # R3b: the fast watchdog. Installed after construction (LATE_BOUND) --
        # it asks the speaker and reads runs.has_active_run().
        self.presence_pulse: Any | None = None
        # R4b: 只有 SORA_AUDIENCE=answer 时才存在；autonomy.status 报它的计数。
        self.audience_speaker: Any | None = None
        # R5: 桌面动作的唯一入口。没有原生执行器时端口是 DisabledDesktopPort，
        # 每一次尝试仍然进审计；autonomy.status 报它的计数与最近一条。
        self.desktop_gate: Any | None = None
        # R7: 节目单只在 stage 节奏下存在；autonomy.status 报当前段落与剩余时间。
        self.programme: Any | None = None
        # G9: 话题线只在 stage 节奏下写入；autonomy.status 报它是否有值。
        self.topic_thread: Any | None = None
        # G1: 画面感知只在 SORA_PERCEPTION 打开时存在；autonomy.status 报它的计数。
        self.perception: Any | None = None
        # G1: 游戏代理。没有配引擎时是 DisabledGameAgent，端口本身拒绝。
        self.game_agent: Any | None = None
        # G7: 观众识别。默认关；关着时只读不写，读到的是空。
        self.viewers: Any | None = None
        # G7: 直播情节。只在 stage 节奏下写。
        self.live_story: Any | None = None
        # G7: 直播情节的驱动。分段边界与显著事件由此写入；只在 stage 存在。
        self.live_story_driver: Any | None = None
        # G4: 曲库。歌词时间轴与伴奏的键。
        self.songbook: Any | None = None
        # G4: 歌曲段驱动。只在 stage 节奏存在；autonomy.status 报它的计数。
        self.song_driver: Any | None = None
        # G10: 联动说话者。默认关；关着时任何联动消息都不进回合。
        self.link_bridge: Any | None = None
        # G5: 播出控制。没有配 obs-websocket 时是 None。
        self.broadcast: Any | None = None
        # G5: 播出推进。节目单与 OBS 之间的连接点；只在 stage 且配了 OBS 时存在。
        self.broadcast_sync: Any | None = None
        # G5: 播出警报。观众池的事件触发 OBS 警报源；只在配了 OBS 时存在。
        self.broadcast_alerts: Any | None = None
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
        # The ledger the caps are measured against. Read-only for handlers:
        # nothing here mutates the caps, it reports and reconciles holds.
        self.autonomy_ledger = autonomy_ledger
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
            except Exception:  # noqa: BLE001 - 一个窗口断了不能拖掉别的窗口
                # 这条事件对这个订阅者没送到。静默跳过会让「某个窗口再也收不到
                # 事件」没有任何痕迹：留一条 WARNING，带上事件名，不带载荷
                # （载荷里有用户的话）。
                logger.warning("broadcast emitter failed for %s", type_, exc_info=True)

    @property
    def uptime_ms(self) -> int:
        return int((time.monotonic() - self.started_at) * 1000)

    async def db_ok(self) -> bool:
        return await self._health_fn()


def _salvage_id(raw: Any) -> uuid.UUID | None:
    """Best-effort 从解析失败的载荷里救回请求 id。

    type 字段校验失败时，同一载荷里的 id 往往是合法的——回显它，客户端
    才能把这条错误对上自己的请求（onboarding 流的 WS 用例钉住这一行为）。
    救不回（载荷不是 dict、id 缺失或不是合法 UUID）就返回 None。
    """
    if not isinstance(raw, dict):
        return None
    try:
        return uuid.UUID(str(raw.get("id")))
    except (ValueError, TypeError, AttributeError):
        return None


def _merged_command_handlers() -> dict[str, Any]:
    """Registered domain handler tables (architecture-evolution §A2).

    Every command is dispatched through these tables; there is no if-chain
    fallback. The merge is flat and collision-loud: two domains claiming one
    command is a wiring mistake, not a shadow.
    """
    from sora.ipc.handlers import (
        autonomy,
        capability,
        care,
        continuity,
        conversation,
        copresence,
        diary,
        inner,
        life,
        memory,
        onboarding,
        presentation,
        project,
        self_model,
        system,
        voice,
    )

    merged: dict[str, Any] = {}
    for module in (
        system,
        presentation,
        conversation,
        memory,
        project,
        self_model,
        autonomy,
        continuity,
        copresence,
        inner,
        voice,
        care,
        onboarding,
        life,
        capability,
        diary,
    ):
        for command, handler in module.HANDLERS.items():
            key = str(command)
            existing = merged.get(key)
            if existing is not None and existing is not handler:
                raise RuntimeError(f"command claimed by two domains: {key}")
            merged[key] = handler
    return merged


_REGISTERED_HANDLERS = _merged_command_handlers()


async def handle_command(ctx: CoreContext, envelope: Envelope) -> Envelope:
    if envelope.v != PROTOCOL_V:
        return make_error("unsupported_protocol", f"unsupported protocol version {envelope.v}")
    registered = _REGISTERED_HANDLERS.get(str(envelope.type))
    if registered is None:
        return make_error("unknown_command", f"unknown command type {envelope.type}")
    try:
        return await registered(ctx, envelope)
    except Exception:
        # One failing command must not take the whole session down. Without this
        # the exception propagated out of the read loop in `create_ipc_app` (which
        # catches only WebSocketDisconnect) and closed the socket: the client saw
        # a dropped connection and could not tell which command failed or why.
        # `asyncio.CancelledError` is not an Exception on 3.8+, so shutdown still
        # unwinds properly.
        #
        # The message is deliberately generic: handler exceptions can carry user
        # text or paths, and this frame is sent to the client.
        logger.exception("ipc handler failed: %s", envelope.type)
        return make_error("internal_error", "command failed")


class CoreContextHolder:
    """The IPC layer's one indirection to the live context.

    WHY THIS EXISTS (sealed boot, S2 of the privacy-vault conversion)
    -----------------------------------------------------------------
    A privacy vault has no page key at startup, so Core has to serve a MINIMAL
    context (paths + vault, no stores) until the user unlocks, and then continue
    in the SAME process with the fully assembled runtime. Two things follow:

    * every request and every command must read the CURRENT context rather than
      one captured when the app was built; and
    * a WebSocket opened during the sealed window must survive the swap -- its
      push emitter has to MOVE to the new context, or events would be appended to
      the old context's emitter list and never reach the client.

    A holder rather than mutating the context in place: the CoreContext contract
    gate (tests/test_core_context_contract.py) allows post-construction writes
    only for LATE_BOUND/SESSION_STATE, each with a stated reason. Re-pointing one
    attribute in a holder keeps that gate's meaning instead of turning it into a
    rubber stamp.
    """

    def __init__(self, current: CoreContext) -> None:
        self.current = current

    def swap(self, current: CoreContext) -> None:
        """Install an assembled runtime, carrying live push emitters over.

        A socket opened during the sealed window registered its emitter on the
        SEALED context. Without moving it, everything emitted before that client's
        next message -- including the vault.state that reports the finished
        conversion -- would land in a context nobody reads any more. (The read loop
        also re-reads ``holder.current`` per message, so the move is idempotent:
        add_emitter de-duplicates and remove_emitter tolerates absence.)
        """
        previous, self.current = self.current, current
        if previous is current:
            return
        for emit in list(previous._emitters):
            current.add_emitter(emit)
        previous._emitters.clear()


def create_ipc_app(ctx: CoreContext, restart_fn: Any = None) -> FastAPI:
    """A fixed context: the long-standing entry point (tests, single-context runs)."""
    return create_ipc_app_over(CoreContextHolder(ctx), restart_fn)


def create_ipc_app_over(holder: CoreContextHolder, restart_fn: Any = None) -> FastAPI:
    """The same app, but every request and command reads ``holder.current``.

    See CoreContextHolder for why the swap must be visible per-message.
    """
    app = FastAPI(title="sora-core", version=__version__, docs_url=None, redoc_url=None)
    register_admin_routes(app, holder, admin_dist_dir(), restart_fn)

    @app.get("/health")
    async def http_health() -> dict[str, Any]:
        ctx = holder.current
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
        ctx = holder.current
        if ctx.onboarding is None:
            return {"error": "unavailable"}
        snap = await ctx.onboarding.snapshot()
        return asdict(snap)

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        await ws.accept()
        ctx = holder.current
        try:
            raw = await ws.receive_json()
        except WebSocketDisconnect:
            return
        except Exception:  # noqa: BLE001 - 未认证的坏首帧
            # 首帧读不出来就关掉这条连接（还没认证，不回应答）。但要留一条日志：
            # 否则「连接刚建立就断开」在服务端完全没有线索。
            logger.warning("websocket handshake frame unreadable; closing", exc_info=True)
            await ws.close(code=4401)
            return
        try:
            envelope = parse_envelope(raw)
        except ValidationError:
            await ws.send_json(
                make_error("bad_request", "invalid envelope", reply_to=_salvage_id(raw)).model_dump(
                    mode="json"
                )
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

        # The emitter lives on ONE context; ``attached`` remembers which. The current
        # context is re-read on every message, so a sealed boot that swaps
        # holder.current mid-connection moves the emitter with it.
        attached = ctx
        ctx.add_emitter(_push)
        try:
            while True:
                try:
                    raw = await ws.receive_json()
                except (json.JSONDecodeError, KeyError, UnicodeDecodeError):
                    # 非 JSON 帧与二进制帧：回一条 bad_request 继续读，和 schema 不合法
                    # 的帧同样处理。让解码异常冒出循环等于一条坏消息点名关掉整条连接，
                    # 壳只会看到连接断了，不知道是哪一条坏了。
                    await ws.send_json(
                        make_error("bad_request", "frame is not json").model_dump(mode="json")
                    )
                    continue
                try:
                    envelope = parse_envelope(raw)
                except ValidationError as exc:
                    await ws.send_json(
                        make_error(
                            "bad_request",
                            f"invalid envelope: {exc.error_count()} errors",
                            reply_to=_salvage_id(raw),
                        ).model_dump(mode="json")
                    )
                    continue
                ctx = holder.current
                if ctx is not attached:
                    # Sealed boot finished while this socket was open (S2): the
                    # runtime was assembled and installed. The emitter has to move
                    # with it, or this client would simply stop receiving events.
                    attached.remove_emitter(_push)
                    ctx.add_emitter(_push)
                    attached = ctx
                reply = await handle_command(ctx, envelope)
                reply.reply_to = envelope.id
                await ws.send_json(reply.model_dump(mode="json"))
        except WebSocketDisconnect:
            return
        finally:
            # ``ctx`` is the context the emitter is attached to: the loop keeps it in
            # step with ``attached`` on every iteration.
            ctx.remove_emitter(_push)

    return app
