from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from sora.config import PROTOCOL_REVISION, PROTOCOL_V


class CommandType(StrEnum):
    HELLO = "hello"
    HEALTH_GET = "health.get"
    AUTH = "auth"
    ONBOARDING_STATUS = "onboarding.status"
    ONBOARDING_SET_VAULT = "onboarding.set_vault"
    ONBOARDING_SET_NICKNAME = "onboarding.set_nickname"
    ONBOARDING_SKIP_NICKNAME = "onboarding.skip_nickname"
    ONBOARDING_ACK_CAPABILITIES = "onboarding.ack_capabilities"
    ONBOARDING_COMPLETE = "onboarding.complete"
    PRESENTATION_SET = "presentation.set"
    PRESENTATION_RESET = "presentation.reset"
    PRESENTATION_GET = "presentation.get"
    CONVERSATION_SEND = "conversation.send"
    CONVERSATION_CANCEL = "conversation.cancel"
    CONVERSATION_HISTORY = "conversation.history"
    CONVERSATION_SEARCH = "conversation.search"
    CONVERSATION_NEW = "conversation.new"
    CONVERSATION_LIST = "conversation.list"
    CURIOSITY_LIST = "curiosity.list"
    CURIOSITY_ADD = "curiosity.add"
    CURIOSITY_DECIDE = "curiosity.decide"
    CURIOSITY_SWEEP = "curiosity.sweep"
    TOOL_SAVE_NOTE = "tool.save_note"
    TOOL_PROPOSE = "tool.propose"
    TOOL_APPROVE = "tool.approve"
    TOOL_REJECT = "tool.reject"
    TOOL_MANIFEST = "tool.manifest"
    TOOL_APPROVALS = "tool.approvals"
    CORE_SNAPSHOT = "core.snapshot"
    MODEL_PROFILES = "model.profiles"
    MEMORY_SEARCH = "memory.search"
    MEMORY_FORGET = "memory.forget"
    MEMORY_EXPLAIN = "memory.explain"
    MEMORY_WORKING = "memory.working"
    MEMORY_PROVIDER_STATUS = "memory.provider_status"
    MEMORY_SUPPRESSIONS = "memory.suppressions"
    MEMORY_INSIGHTS = "memory.insights"
    MEMORY_IMPORT = "memory.import"
    MEMORY_CANDIDATES = "memory.candidates"
    MEMORY_PERSON = "memory.person"
    MEMORY_REVIEW_CANDIDATE = "memory.review_candidate"
    ENTITY_RESOLVE = "entity.resolve"
    ATTENTION_GET = "attention.get"
    METACOG_CLAIMS = "metacog.claims"
    PROJECT_CREATE = "project.create"
    PROJECT_APPEND = "project.append"
    PROJECT_GET = "project.get"
    PROJECT_LIST = "project.list"
    PROJECT_STATUS = "project.status"
    PROJECT_QUESTION_ADD = "project.question.add"
    PROJECT_QUESTION_STATUS = "project.question.status"
    PROJECT_DECISION_ADD = "project.decision.add"
    PROJECT_DISAGREE_ADD = "project.disagree.add"
    PROJECT_DISAGREE_SETTLE = "project.disagree.settle"
    PROJECT_NEXT_STEP_SET = "project.next_step.set"
    PROJECT_COMPANION_CONSENT = "project.companion.consent"
    PROJECT_STEP_EXECUTE = "project.step.execute"
    PROJECT_STEP_GET = "project.step.get"
    PROJECT_STEP_CANCEL = "project.step.cancel"
    PROJECT_STEP_RETRY = "project.step.retry"
    PROJECT_STEP_LIST = "project.step.list"
    ACTIVITY_OUTCOME_GET = "activity.outcome.get"
    EVIDENCE_RECENT = "evidence.recent"
    LIFE_STATUS = "life.status"
    # The READ command behind gateway.state (P-142). It was dispatched under a bare
    # string and never declared, so the generated schema/TS did not know it existed --
    # the shell called it anyway, and nothing could tell it apart from a typo.
    GATEWAY_STATUS = "gateway.status"
    # Her diary (audit G-09): the Core half has one entry per local day; the
    # surface reads it here.
    DIARY_TODAY = "diary.today"
    DIARY_RECENT = "diary.recent"
    DIARY_GET = "diary.get"
    # P-244: write today's page on request. Offline this is the RECORD page.
    DIARY_WRITE_NOW = "diary.write"
    LIFE_OVERRIDE_SET = "life.override.set"
    LIFE_OVERRIDE_CLEAR = "life.override.clear"
    LIFE_WORKDAY_SET = "life.workday.set"
    LIFE_INTEREST_ADD = "life.interest.add"
    LIFE_INTEREST_REMOVE = "life.interest.remove"
    LIFE_INTEREST_TOUCH = "life.interest.touch"
    NEEDS_GET = "needs.get"
    AGENDA_VIEW = "agenda.view"
    AGENDA_SWEEP = "agenda.sweep"
    ENERGY_GET = "energy.get"
    # The screen-presence heartbeat (P-134): the shell reports whether one of
    # its windows is visible, and how long that has been true. Chosen over
    # key/mouse telemetry on purpose -- it observes the WINDOW, not the person.
    PRESENCE_REPORT = "presence.report"
    # The read face (P-137): what Core currently believes about screen presence.
    # Without it the new signal is write-only -- the shell and the e2e journeys
    # could not prove a heartbeat ever landed.
    PRESENCE_STATUS = "presence.status"
    # 手动在场状态（Starlit 借题）：用户显式声明 available/busy/away。
    USER_PRESENCE_GET = "user_presence.get"
    USER_PRESENCE_SET = "user_presence.set"
    AGREEMENT_LIST = "agreement.list"
    AGREEMENT_ADD = "agreement.add"
    AGREEMENT_SUPERSEDE = "agreement.supersede"
    INDEX_DRAIN = "index.drain"
    INDEX_REBUILD = "index.rebuild"
    INDEX_STATS = "index.stats"
    EMOTION_GET = "emotion.get"
    MOOD_GET = "mood.get"
    RELATIONSHIP_GET = "relationship.get"
    # How she calls the person, settable by them (audit G-03's last piece).
    # The setting writes the same name fact the chat path writes, so a later
    # "叫我小策" in conversation still wins -- one source of truth.
    RELATIONSHIP_CALL_NAME_GET = "relationship.call_name.get"
    RELATIONSHIP_CALL_NAME_SET = "relationship.call_name.set"
    IDENTITY_GET = "identity.get"
    GOAL_CREATE = "goal.create"
    GOAL_LIST = "goal.list"
    GOAL_ADVANCE = "goal.advance"
    GOAL_STATUS = "goal.status"
    GOAL_PROPOSE = "goal.propose"
    GOAL_ACCEPT = "goal.accept"
    GOAL_EXPLAIN = "goal.explain"
    INITIATIVE_LIST = "initiative.list"
    INITIATIVE_DECIDE = "initiative.decide"
    INITIATIVE_ARBITRATE = "initiative.arbitrate"
    # 开口模式（Super-agent record-only 借题）：读取随 initiative.list 的
    # payload 一起下发，写只有 set。
    INITIATIVE_MODE_SET = "initiative.mode.set"
    AUTONOMY_STATUS = "autonomy.status"
    AUTONOMY_CONFIGURE = "autonomy.configure"
    AUTONOMY_RECONCILE = "autonomy.reconcile"
    VAULT_STATUS = "vault.status"
    VAULT_UNLOCK = "vault.unlock"
    VAULT_LOCK = "vault.lock"
    VAULT_REKEY = "vault.rekey"
    #: Queue a plaintext -> encrypted conversion for the NEXT start (11.6).
    #:
    #: There is deliberately no "convert now": measured 2026-10-18, an engine that
    #: merely exists (no connection checked out) lets the file swap succeed and then
    #: can never open the database again ("file is not a database") because
    #: ``create_engine`` decides plaintext-vs-encrypted when it is built. So the
    #: command stages a marker and the boot path performs it before the engine opens.
    VAULT_STAGE_CONVERSION = "vault.stage_conversion"
    JOINT_ATTENTION_PROPOSE = "joint.propose"
    JOINT_ATTENTION_ACK = "joint.ack"
    JOINT_ATTENTION_STATUS = "joint.status"
    COPRESENCE_START = "copresence.start"
    COPRESENCE_END = "copresence.end"
    COPRESENCE_STATUS = "copresence.status"
    SHARED_ACTIVITY_START = "shared.activity.start"
    SHARED_ACTIVITY_CONTRIBUTE = "shared.activity.contribute"
    SHARED_ACTIVITY_STATUS = "shared.activity.status"
    SHARED_ACTIVITY_PAUSE = "shared.activity.pause"
    SHARED_ACTIVITY_RESUME = "shared.activity.resume"
    CULTURE_MEME_LIST = "culture.meme.list"
    CULTURE_MEME_ADD = "culture.meme.add"
    CULTURE_MEME_RETIRE = "culture.meme.retire"
    INNER_LIST = "inner.list"
    INNER_SHARE = "inner.share"
    INNER_HIDE = "inner.hide"
    INNER_SPACE_SET = "inner.space.set"
    INNER_FORGET = "inner.forget"
    WORLD_INTEREST_LIST = "world.interest.list"
    WORLD_CLAIM_LIST = "world.claim.list"
    SKILL_LIST = "skill.list"
    SKILL_ENABLE = "skill.enable"
    SKILL_DISABLE = "skill.disable"
    SKILL_DELETE = "skill.delete"
    SKILL_EXPLAIN = "skill.explain"
    SKILL_COMPETENCE = "skill.competence"
    SIM_PLAN = "sim.plan"
    SIM_LIST = "sim.list"
    TEMPORAL_LANDMARK_LIST = "temporal.landmark.list"
    TEMPORAL_LANDMARK_ADD = "temporal.landmark.add"
    TEMPORAL_LANDMARK_REMOVE = "temporal.landmark.remove"
    TEMPORAL_RITUAL_LIST = "temporal.ritual.list"
    TEMPORAL_RITUAL_CREATE = "temporal.ritual.create"
    TEMPORAL_RITUAL_CONFIRM = "temporal.ritual.confirm"
    TEMPORAL_RITUAL_SKIP = "temporal.ritual.skip"
    TEMPORAL_RITUAL_PAUSE = "temporal.ritual.pause"
    TEMPORAL_RITUAL_RESUME = "temporal.ritual.resume"
    TEMPORAL_RITUAL_UPDATE = "temporal.ritual.update"
    REFLECTION_LIST = "reflection.list"
    REFLECTION_INDUCT = "reflection.induct"
    REFLECTION_CANDIDATES = "reflection.candidates"
    REFLECTION_PROMOTE = "reflection.promote"
    REFLECTION_REJECT = "reflection.reject"
    RETENTION_APPLY = "retention.apply"
    VOICE_PROFILES = "voice.profiles"
    VOICE_SPEAK = "voice.speak"
    VOICE_TRANSCRIBE = "voice.transcribe"
    # 对象仓里那一段字节（消息行只带引用）。历史里的一条语音/图片没有这条
    # 读命令就永远打不开——引用在壳手上，字节在 Core 手上。
    ASSET_GET = "asset.get"
    VOICE_OMNI_START = "voice.omni.start"
    VOICE_OMNI_AUDIO = "voice.omni.send_audio"
    VOICE_OMNI_INTERRUPT = "voice.omni.interrupt"
    VOICE_OMNI_CLOSE = "voice.omni.close"
    CAPABILITIES_LIST = "capabilities.list"
    CARE_PREF_LIST = "care.pref.list"
    CARE_RESOURCE_LIST = "care.resource.list"
    IDENTITY_SNAPSHOT = "identity.snapshot"
    IDENTITY_DRIFT = "identity.drift"
    IDENTITY_HISTORY = "identity.history"
    IDENTITY_COMPARE = "identity.compare"
    IDENTITY_REVERT = "identity.revert"
    BACKUP_CREATE = "backup.create"
    BACKUP_LIST = "backup.list"
    BACKUP_VERIFY = "backup.verify"
    BACKUP_RESTORE = "backup.restore"
    BACKUP_INSPECT = "backup.inspect"
    LINEAGE_GET = "lineage.get"
    LINEAGE_FORK = "lineage.fork"
    LINEAGE_RETIRE = "lineage.retire"
    FORK_DETECT = "fork.detect"
    MIGRATION_PREPARE = "migration.prepare"
    MIGRATION_VERIFY = "migration.verify"
    DIAG_GET = "diag.get"
    #: retention §4/§13: what the machine is storing, how fast that grows, and
    #: what a retention policy would shed. A READ: it measures and it never
    #: deletes anything.
    CAPACITY_GET = "capacity.get"
    #: retention §10/§11: read the retention policies (with the preview of
    #: what each would shed), and change one. Setting a policy writes the row
    #: the retention run reads -- one place, one answer.
    RETENTION_GET = "retention.get"
    RETENTION_SET = "retention.set"


class EventType(StrEnum):
    HELLO_ACK = "hello.ack"
    HEALTH_STATE = "health.state"
    ONBOARDING_STATE = "onboarding.state"
    PRESENTATION_STATE = "presentation.state"
    CONVERSATION_ACK = "conversation.ack"
    CONVERSATION_DELTA = "conversation.delta"
    CONVERSATION_MESSAGE = "conversation.message"
    # Her "wait a moment" line while a slow turn is still generating (audit
    # G-02): a STATUS event, not a message -- it explains the pause without
    # becoming a bubble that would sit before/after the reply, and it leaves no
    # row behind (a message row here would reorder against the reply).
    CONVERSATION_TYPING = "conversation.typing"
    CONVERSATION_RUN_STATE = "conversation.run_state"
    # One diary entry was written (audit G-09): a local day got its page.
    DIARY_STATE = "diary.state"
    CONVERSATION_HISTORY_STATE = "conversation.history_state"
    CONVERSATION_SEARCH_STATE = "conversation.search_state"
    CONVERSATION_NEW_STATE = "conversation.new_state"
    CONVERSATION_LIST_STATE = "conversation.list_state"
    TOOL_RESULT = "tool.result"
    TOOL_APPROVAL = "tool.approval_required"
    CORE_SNAPSHOT_STATE = "core.snapshot_state"
    MODEL_PROFILES_STATE = "model.profiles_state"
    MEMORY_STATE = "memory.state"
    COGNITION_STATE = "cognition.state"
    PROJECT_STATE = "project.state"
    ACTIVITY_OUTCOME_STATE = "activity.outcome"
    LIFE_STATE = "life.state"
    CURIOSITY_STATE = "curiosity.state"
    LIFE_SNAPSHOT_CHANGED = "life.snapshot_changed"
    NEEDS_STATE = "needs.state"
    AGENDA_STATE = "agenda.state"
    ENERGY_STATE = "energy.state"
    # Answer to presence.report: the continuous visible minutes Core measured.
    PRESENCE_STATE = "presence.state"
    # Answer to user_presence.get/set: the user's declared available/busy/away.
    USER_PRESENCE_STATE = "user_presence.state"
    #: retention §4/§13: the capacity read -- what the machine is storing, how
    #: fast that grows, and what a retention policy would shed. A READ.
    CAPACITY_STATE = "capacity.state"
    #: The retention policies and what each of them would shed.
    RETENTION_STATE = "retention.state"
    AGREEMENT_STATE = "agreement.state"
    INDEX_STATE = "index.state"
    EMOTION_STATE = "emotion.state"
    RELATIONSHIP_STATE = "relationship.state"
    # The person's chosen name, read back after a get/set (P-119).
    RELATIONSHIP_CALL_NAME = "relationship.call_name"
    GOAL_STATE = "goal.state"
    GOAL_EXPLAIN = "goal.explain"
    INITIATIVE_STATE = "initiative.state"
    INITIATIVE_SURFACE = "initiative.surface"
    VAULT_STATE = "vault.state"
    # Emitted by `vault.stage_conversion`'s handler when the conversion has been
    # queued for the next start. The command above was declared in 216a1f5's
    # vault slice but this event was not, and `test_every_emitted_event_is_declared`
    # caught it in the next full run: the payload reached the wire undeclared, so
    # the TS union (and therefore the shell) could not name it.
    VAULT_CONVERSION = "vault.conversion"
    JOINT_ATTENTION_STATE = "joint.state"
    COPRESENCE_STATE = "copresence.state"
    CULTURE_STATE = "culture.state"
    INNER_STATE = "inner.state"
    WORLD_STATE = "world.state"
    SKILL_STATE = "skill.state"
    SKILL_LIMIT = "skill.limit"
    SKILL_COMPETENCE_STATE = "skill.competence.state"
    SIM_STATE = "sim.state"
    TEMPORAL_STATE = "temporal.state"
    REFLECTION_STATE = "reflection.state"
    VOICE_STATE = "voice.state"
    #: 流式语音下行的一帧（live-presence R1）：Core 在文本边到边到达时切句合成，
    #: 每帧带 utterance_id 与全局 sequence，壳按 sequence 顺序播放。
    VOICE_AUDIO = "voice.audio"
    #: 歌曲段的一次演出（live-presence G4）：整曲先合成，按时间轴逐行推进。
    #: song.start 带曲目与时间轴，song.audio 分块送整曲 PCM（壳拼成单个段播放），
    #: song.lyric 每换一行一条，song.end 报结束原因（finished/segment_left/stopped）。
    SONG_START = "song.start"
    SONG_AUDIO = "song.audio"
    SONG_LYRIC = "song.lyric"
    SONG_END = "song.end"
    # 对象仓一段字节的读取结果（asset.get 的答复）。
    ASSET_STATE = "asset.state"
    CARE_STATE = "care.state"
    IDENTITY_STATE = "identity.state"
    BACKUP_STATE = "backup.state"
    LINEAGE_STATE = "lineage.state"
    MIGRATION_STATE = "migration.state"
    DIAG_STATE = "diag.state"
    # Events that were emitted for months without declarations -- the S7
    # scan (test_protocol_surface) found 18 of them; declared retroactively
    # with no wire change (the strings were always on the wire).
    AUTONOMY_STATE = "autonomy.state"
    CARE_UPDATED = "care.updated"
    CULTURE_UPDATED = "culture.updated"
    EMOTION_UPDATED = "emotion.updated"
    EVIDENCE_RECENT = "evidence.recent"
    GATEWAY_STATE = "gateway.state"
    MEMORY_UPDATED = "memory.updated"
    PROJECT_CONSENT = "project.consent"
    PROJECT_STEP_LIST = "project.step.list"
    PROJECT_STEP_STATE = "project.step.state"
    PROJECT_UPDATED = "project.updated"
    REFLECTION_CANDIDATES = "reflection.candidates"
    REFLECTION_PROMOTE = "reflection.promote"
    REFLECTION_REJECT = "reflection.reject"
    RELATIONSHIP_UPDATED = "relationship.updated"
    SHARED_ACTIVITY_STATE = "shared.activity.state"
    SHELL_OPEN_URL = "shell.open_url"
    WORLD_UPDATED = "world.updated"
    ERROR = "error"


class Envelope(BaseModel):
    v: Literal[1] = PROTOCOL_V
    revision: int = PROTOCOL_REVISION
    # type 收紧为两枚举的并集：拼错的类型在信封边界（parse_envelope /
    # model_validate）就被 ValidationError 拒绝并映射成 bad_request，而不是
    # 穿过边界后在 dispatch 表里查空。StrEnum 按值校验，线上仍是纯字符串。
    type: CommandType | EventType
    id: UUID = Field(default_factory=uuid4)
    reply_to: UUID | None = None
    conversation_id: UUID | None = None
    run_id: UUID | None = None
    seq: int = 0
    state_revision: int = 0
    payload: dict[str, Any] = Field(default_factory=dict)


class HelloAckPayload(BaseModel):
    core_version: str
    protocol_v: int
    protocol_revision: int
    data_dir: str
    # Which Core process this is, and how many broadcasts it has already made.
    # Together they turn "my last seq was 40" into an answerable question: if the
    # boot_id still matches, the gap is catchable; if it does not, the counter
    # was reset and the client must re-query rather than ask for events that no
    # longer exist (design §9, multi-window M1).
    boot_id: str = ""
    event_seq: int = 0


class HealthStatePayload(BaseModel):
    status: str
    core_version: str
    db_ok: bool
    providers: dict[str, str]
    uptime_ms: int
    sqlite_vec: str | None = None
    model_profile: str | None = None


class ErrorPayload(BaseModel):
    code: str
    message: str


def make_hello_command() -> Envelope:
    return Envelope(type=CommandType.HELLO, payload={})


def make_health_get_command() -> Envelope:
    return Envelope(type=CommandType.HEALTH_GET, payload={})


def make_hello_ack(
    *, core_version: str, data_dir: str, boot_id: str = "", event_seq: int = 0
) -> Envelope:
    payload = HelloAckPayload(
        core_version=core_version,
        protocol_v=PROTOCOL_V,
        protocol_revision=PROTOCOL_REVISION,
        data_dir=data_dir,
        boot_id=boot_id,
        event_seq=event_seq,
    )
    return Envelope(type=EventType.HELLO_ACK, payload=payload.model_dump())


def make_health_state(
    *,
    core_version: str,
    db_ok: bool,
    providers: dict[str, str],
    uptime_ms: int,
    sqlite_vec: str | None = None,
    model_profile: str | None = None,
) -> Envelope:
    payload = HealthStatePayload(
        status="ok" if db_ok else "degraded",
        core_version=core_version,
        db_ok=db_ok,
        providers=providers,
        uptime_ms=uptime_ms,
        sqlite_vec=sqlite_vec,
        model_profile=model_profile,
    )
    return Envelope(type=EventType.HEALTH_STATE, payload=payload.model_dump())


def make_error(
    code: str, message: str, reply_to: UUID | None = None
) -> Envelope:
    error = Envelope(
        type=EventType.ERROR, payload=ErrorPayload(code=code, message=message).model_dump()
    )
    if reply_to is not None:
        error.reply_to = reply_to
    return error


def make_onboarding_state(payload: dict[str, Any]) -> Envelope:
    return Envelope(type=EventType.ONBOARDING_STATE, payload=payload)


def make_presentation_state(payload: dict[str, Any]) -> Envelope:
    return Envelope(type=EventType.PRESENTATION_STATE, payload=payload)


def make_conversation_event(type_: CommandType | EventType, payload: dict[str, Any]) -> Envelope:
    return Envelope(type=type_, payload=payload)


def parse_envelope(raw: dict[str, Any] | str | bytes | bytearray) -> Envelope:
    # bytearray 先归一成 bytes：model_validate_json 对它抛 TypeError，
    # 不是 ValidationError，ipc/server 的捕获面接不住。
    if isinstance(raw, bytearray):
        raw = bytes(raw)
    if isinstance(raw, str | bytes):
        return Envelope.model_validate_json(raw)
    return Envelope.model_validate(raw)
