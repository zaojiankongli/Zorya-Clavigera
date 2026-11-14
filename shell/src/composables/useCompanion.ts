import { invoke, isTauri } from "@tauri-apps/api/core";
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { appendUtterance, clearUtterances, getPlaybackGeneration, isSpeaking, playEncodedAudio, stopSpeaking } from "../audio/speak";
import { VadGate, computeRms } from "../audio/vad";
import { stripInjectedFences } from "../security/fence";
import { describeCoreError, describeRunError } from "../lib/coreErrorText";
import { describeTechnicalFailure } from "../lib/userFacingError";
import { payloadText } from "../lib/payloadText";
import type { PresentationState } from "../avatar/types";
import type { SendFn, ToolApprovalItem } from "../components/SettingsPanel.vue";

export type Onboarding = {
  state: string; vault_mode: string | null; vault_exists: boolean; nickname: string | null;
  providers: Record<string, string>; sqlite_vec: string | null; data_dir: string;
};

// W1/W4 (measured 2026-10-19, U1 -- docs/compose/spec/sealed-window-u1-measured-20261019.md):
// while a key-less boot WAITS for the vault unlock, Core is READY but has no store, so
// every store-backed command answers `unavailable`. The shell must show an unlock screen
// then, and it learns that from Core's OWN report -- `startup_blocked` on `vault.state` --
// rather than by matching an error code, which would be a second vocabulary for a fact
// Core already knows.
//   startup_block_reason: the closed set Core owns (currently only "vault-locked").
//   conversion_needs_unlock: a privacy vault can land a staged conversion, but the next
//     start stops at the password prompt first -- the panel has to say so (W4) instead of
//     promising the plain "next start".
export type VaultSnapshot = {
  exists: boolean;
  state: string;
  mode: string | null;
  locked: boolean;
  last_error: string | null;
  db_encrypted: boolean | null;
  // Which key opened the live database (P-16): "vault" | "env" | null.
  db_key_source?: string | null;
  startup_blocked?: boolean;
  startup_block_reason?: string | null;
  conversion_needs_unlock?: boolean;
};
type WebviewDataDirNotice = {
  // "fallback" (profile moved) or "unavailable" (neither path writable).
  kind: string;
  fallback?: string | null;
  default?: string | null;
};
type CoreStatus = {
  phase: string; error: string | null;
  ready: { host: string; port: number; token: string; version: string; data_dir: string } | null;
  // P-07: present only when the WebView2 profile directory was moved or is unusable.
  // Rust carries the structured fact; the Chinese sentence lives here (same boundary
  // rule as coreErrorText: Core/rust produces codes, the shell produces user text).
  webview_data_dir?: WebviewDataDirNotice | null;
};
type Health = { status: string; db_ok: boolean; providers: Record<string, string>; core_version: string };
/** One goal row as Core returns it (goal.list / goal.state). */
// P-190: the store truncates two collections, and a bare number there is invisible to
// every consumer -- the reader of a component has no way to see that the list they are
// handed is a slice. Named here, with the reason, so a future reader can find them and
// so tests can check no NEW bare cap sneaks in.
//
// RECENT_STEPS_MAX: the activity card only ever needs the newest steps (its summary is
// "what she just did" + "what is next"), and the list is prepended to, so 8 is plenty.
const RECENT_STEPS_MAX = 8;
// INITIATIVE_CANDIDATES_MAX: the initiative surface is a nudge, not an inbox; keeping
// more than 20 pending suggestions would turn her voice into a backlog.
const INITIATIVE_CANDIDATES_MAX = 20;

export type GoalRow = {
  goal_id: string;
  title: string;
  kind?: string;
  status?: string;
  owner?: string;
  success_criteria?: string;
  parent_id?: string | null;
  steps?: { status?: string; title?: string; body?: string }[];
  // P-176: how far the plan has come. Core derives both from goal_steps, so they
  // cannot disagree with each other; 0/0 means "no plan", not "finished".
  steps_total?: number;
  steps_done?: number;
  // P-180: Core sends this on every goal row (list_goals / get_goal). The
  // 最近做完 line was a run-on list of titles with no dates -- recent with no
  // clock is a memory test.
  updated_at?: string;
  // Why a goal failed or was abandoned, when it was recorded that way (Core
  // refuses both without a reason). Absent for a goal still moving: no reason
  // is not a claim, it is just nothing to report yet.
  reason?: string | null;
};

/** §14's explanation: the goal, the ancestor chain, the next concrete step. */
export type GoalExplanation = {
  goal?: GoalRow;
  lineage?: { goal_id: string; title: string; kind?: string }[];
  next_step?: { title?: string; body?: string; status?: string } | null;
  active_goal_count?: number;
};

export type ChatMessage = {
  id: string;
  role: string;
  content: string;
  status: string;
  run_id?: string;
  // When this message happened (ISO). History rows carry Core's created_at; a
  // message that arrives live is stamped when it reaches the window -- which is
  // within a second of Core creating it. A real chat shows times, and without
  // them "三天前那条" is a guess.
  at?: string;
  // Present only when this assistant message's run ENDED IN ERROR. The text is the
  // shell's, derived from the run's reason code (RUN_ERROR_TEXT): Core persists the
  // bubble empty, so without this a provider timeout renders as nothing at all.
  errorText?: string;
  // Why she opened her mouth (audit G-11): set only on proactive lines, so the
  // bubble can say 「她先开口：你回来了。」 instead of looking self-summoned.
  // Core persists it on the row (migration 0056), so a reload keeps the why.
  initiative_reason?: string | null;
  // The rest of the ruler's four candidate elements (P-125): the event it
  // relates to, when it stopped being valid, and what she hoped would happen.
  // The bubble shows the reason inline; the full four live in its tooltip, so
  // the chat stays quiet.
  initiative_relates_to?: string | null;
  // The related event in words (P-127): the shell has no store to resolve the
  // id itself, so Core writes the readable form on the row when she speaks.
  initiative_relates_to_text?: string | null;
  initiative_expires_at?: string | null;
  initiative_wanted_outcome?: string | null;
  // 话语台账（0041）：这句话是怎么到达人的。text 是打字；voice 是她这一回合
  // 带回了语音（omni 终帧），call 是语音通话里说的话。缺省当 text。
  modality?: string | null;
  // 这条消息引用的对象仓资产（字节不在消息行里）。有它才画得出「说了什么」。
  media_assets?: { asset_id?: string; object_key?: string; media_type?: string }[] | null;
};
type Reply = { type: string; payload: Record<string, unknown>; reply_to?: string; seq?: number };
export type StepEvent = {
  step_id: string;
  project_id: string;
  activity_kind: string;
  trigger: string;
  phase: string;
  reason_code: string | null;
  completed_artifact_id: string | null;
  ended_at: string | null;
  created_at: string;
};

export type ReflectionCandidate = {
  reflection_id: string;
  kind: string;
  text: string;
  evidence: string[];
  confidence: number;
  created_at: string;
};

/** A relationship agreement (11.5): 「我们之间的约定」. */
export type Agreement = {
  agreement_id: string;
  text: string;
  source?: string;
  actor?: string;
  created_at?: string;
};

export type InitiativeCandidate = {
  candidate_id: string;
  kind: string;
  reason: string;
  state: string;
  expires_at: string;
  // The candidate's own payload: for the "her next step has stalled" kind it
  // carries the project_id and next_step_id the proposal is about. That is what
  // lets the panel say what happened to it after the user accepted.
  payload?: { project_id?: string; next_step_id?: string; text?: string };
};

// The gate's word per candidate, decided by Core (initiative.arbitrate):
// cooldown / quiet hours / daily budget live there, never here.
export type InitiativeVerdict = { allowed: boolean; reason: string };

/**
 * Why she has not spoken today (P-244), decided by Core.
 *
 * The panel could only ever show what she SAID, so "she said nothing" had no
 * surface: an empty candidate list means everything and therefore nothing.
 * ``last`` is null when she has not declined yet today.
 */
export type InitiativeSilence = {
  day: string;
  recorded_day: string | null;
  reasons: { reason: string; count: number }[];
  last: { reason: string; at: string; since?: string; trigger?: string | null } | null;
  spoken_today: number;
};

/** 只记录模式下「她本会说什么」的一条（Super-agent record-only 借题）。 */
export type InitiativeWould = {
  at: string;
  initiative_id: string;
  line: string;
};

/** One line of her own words from the private space (P-33). */
// One of our memes (shared-culture §2). The person declares one with
// 「记住这个梗：……」 and it is kept; times_used is how often it has been used
// since. It is NOT a shared thing yet unless both sides use it.
export type CultureMeme = {
  item_id: string;
  kind: string;
  text: string;
  status: string;
  times_used: number;
  created_at: string;
};

// A thing the person recorded as shared history (temporal-rituals §7): a
// project finished, a first meeting, a date they named. Core has kept these
// for a long time and she can reach them (P-68); the shell could neither
// show one nor add one.
export type TemporalLandmark = {
  landmark_id: string;
  label: string;
  kind: string;
  occurred_at: string;
};

// A ritual you agreed on (temporal-rituals §8): something repeatable that
// both of you accepted. Core keeps it, asks about it, and can be told to
// leave it alone (P-71).
export type TemporalRitual = {
  ritual_id: string;
  title: string;
  schedule_hint: string;
  occurrence_id: string | null;
  scheduled_for: string | null;
  state: string;
  due: boolean;
  missed: boolean;
};

export type InnerThought = {
  thought_id: string;
  kind: string;
  content: string;
  visibility: string;
  status: string;
  created_at: string;
  /** Set when the thought's sources are gone: the content is not showable. */
  redacted?: string;
};

// One diary page as Core stores it (audit G-09): one row per local day, and
// the tags are the readings it was written under, not the shell's guesses.
// P-220: every limit this file sends is a named constant with a reason. A bare number
// in a payload is a decision nobody wrote down -- and the panel once asked for 12
// memory hits when Core's own default was 8, with nothing anywhere saying why.
export const SHELL_LIMITS = {
  // The queue is a nudge, not an inbox: 50 is far more than she ever holds.
  curiosity: 50,
  // Threads a person actually returns to; the picker is a shortcut, not an archive.
  threads: 20,
  // The diary list on the main window: recent pages, newest first.
  diary: 10,
} as const;

// P-211/P-212: the kind Core stores (CHECK-constrained on its side). `source` is the
// profile that wrote a page, so nothing compares it against a word any more.
export const DIARY_KIND_RECORD = "record";

export type DiaryEntry = {
  id: string;
  day: string;
  stage: string;
  mood: string;
  activity: string;
  anchors: string[];
  content: string;
  source: string;
  // P-211: the data fact (written | record), so the card does not have to compare the
  // free-text `source` against a word Core happens to write.
  source_kind?: string;
  created_at: string;
};

// One learned skill as Core reports it (skill.list → `capabilities`). `name` is
// the ledger key (`skill:<id>`), which is why the panel shows the id without
// the prefix rather than re-deriving one.
export type SkillCapability = {
  capability_id: string;
  name: string;
  version: string;
  status: string;
  risk: string;
  // null = never measured. Distinct from 0, and the panel must say so.
  confidence: number | null;
  can_claim: boolean;
};

// Core's answer to "why can't she claim this?" (skill.explain → `skill.limit`).
//
// This exists because `can_claim: false` alone is not an answer a person can act
// on: "没登记过", "你不让我用", "没试过" and "试过但不行" all render as the same
// word. `reason` is a closed set Core owns; `detail` is her sentence about it.
// The surface renders `detail` and never re-derives a reason from `can_claim`,
// because two places computing the same verdict is how they come to disagree.
export type SkillLimit = {
  skill_id: string;
  known: boolean;
  can_claim: boolean;
  reason: string;
  detail: string;
  status: string | null;
  confidence: number | null;
  measured: boolean;
  threshold: number;
  capability_id: string | null;
};

// The evidence behind a verdict (skill.competence → `skill.competence.state`).
//
// `SkillLimit` says *why* she cannot claim a skill; this says *what the record
// shows* -- how many trials, how they went, when it was last checked. The panel
// shows it next to the reason so "3 successes, 1 failure" is visible instead of
// being summarised into a sentence the user has to trust.
//
// `unavailable_fields` is not decoration. Core's spec §7 lists ten profile
// fields; eight now carry real data and two do not. The missing two are *named*
// here rather than sent as zeroes: showing `calibration_error: 0` would read as
// "measured, perfectly calibrated". That is still unmeasured.
//
// `known_limits` used to be in that list and is not any more: Core derives it
// from the same fields the claim gate refuses for, so it is real data now. An
// EMPTY array means "no limit currently applies" -- a measurement -- which is
// why this type requires the field rather than treating absence as clean.
export type SkillCompetence = {
  skill_id: string;
  known: boolean;
  capability_id: string | null;
  status: string | null;
  version: string | null;
  confidence: number | null;
  measured: boolean;
  threshold: number;
  trial_count: number;
  success_count: number;
  failure_count: number;
  partial_success_count: number;
  consecutive_failures: number;
  last_verified_at: string | null;
  requested_environment: string | null;
  environment_profile: string | null;
  // Identifiers of the limits that currently apply, e.g. "never_measured" or
  // "below_threshold". Rendered as-is; the panel must not map them to its own
  // sentences, because Core owns the closed set and a second vocabulary is how
  // the two come to disagree.
  known_limits: string[];
  unavailable_fields: string[];
};

export const initiativeKindLabel = (kind: string) =>
  ({
    ask: "想问你",
    act: "想推进",
    wait: "在等待",
    silence: "安静陪伴",
    care: "关心提醒",
    care_offer: "主动分忧", // companion-life-slice §3: CLOSE-stage offer to take over a stalled user/shared step
    follow_up: "跟进项目",
    project_follow_up: "跟进项目",
    intention_due: "到期约定",
    project_next_step_stalled: "跟进项目",
    inner_share: "心里话",
  })[kind] ?? kind;

/**
 * Why she stayed quiet, in a sentence a person would use.
 *
 * Core owns a CLOSED set of reasons (sora.application.life.INITIATIVE_REASONS);
 * the shell owns the sentence, exactly as RUN_ERROR_TEXT owns the sentence for
 * a failed turn. The raw code ("quiet_hours") is a system talking about itself
 * in the user's face -- she is a person, and a person says "这个点她不开口".
 */
export const initiativeReasonText = (reason: string) =>
  ({
    allowed: "她觉得现在可以说",
    expired: "这件事已经过去了",
    busy: "她正忙着",
    pending_tools: "还有一件事没办完",
    quiet_hours: "这个点她不开口",
    daily_budget: "今天说得已经够多",
    cooldown: "刚说过，先缓一缓",
    state: "时机还没到",
  })[reason] ?? "时机还没到";

/**
 * Why she has not said anything today (P-244), in a person's words.
 *
 * A SEPARATE table from ``initiativeReasonText`` on purpose: that one explains a
 * verdict about a candidate that EXISTS, this one explains why none was picked
 * at all. They share only the word "cooldown", and merging them would let the
 * one's fallback quietly answer for the other -- exactly why the fallback here
 * says the honest generic thing rather than an invented specific one.
 *
 * Keys mirror sora.application.initiative_speaker.InitiativeSpeaker
 * .SILENCE_REASONS; a missing key must not crash a panel, hence the fallback.
 */
export const initiativeSilenceText = (reason: string) =>
  ({
    daily_cap: "今天说得已经够多",
    cooldown: "刚说过，先缓一缓",
    no_entry: "这个时候她没有想说的话",
    signal_window: "时机不对",
    hour_window: "这个点她不开口",
    empty_variant: "这句话还没备好",
    episode_spoken: "这件事已经说过了",
    no_user_message: "你还没开过口",
    busy: "她正忙着",
    no_stage: "你们还没熟到这个份上",
    no_trigger: "这一刻没有理由开口",
    repeat: "这句话最近说过了",
    user_valley: "这个点你在休息",
    user_busy: "你说你在忙",
    user_away: "你说你离开了",
    record_only: "只记录，没有开口",
    off: "她把主动开口关上了",
    rejudged_out: "这句话这会儿不合适",
    cap_recheck: "今天说得已经够多",
    programme_break: "这一段在休息",
    filtered: "这句话不该被听见，她收回了",
    hour_cap: "这一小时的额度用完了",
  })[reason] ?? "她选择先安静";

export interface UserFact {
  id: string;
  predicate: string;
  object: string;
  confidence: number;
  updated_at: string;
}

export function useCompanion(
  surface: "main" | "float" | "overlay" = "main",
  // 自动朗读的所有权。默认归主窗；桌面陪伴模式下原生 body primary 切到浮窗，
  // 调用方把「这个窗口当前可见」作为所有权交进来。
  options: { isVoiceOwner?: () => boolean } = {},
) {
  const isVoiceOwner = options.isVoiceOwner ?? (() => surface === "main");
  const status = ref<CoreStatus | null>(null);
  // P-07 (measured 2026-10-19): when the default WebView2 profile dir is not writable
  // the shell points WebView2 at <data_root>/webview so a window exists at all. That
  // deliberately gives up the old profile (localStorage, cache), and before this it
  // happened silently. Report it as a dismissible notice, not an error: the app works.
  const webviewNotice = computed(() => {
    const notice = status.value?.webview_data_dir;
    if (!notice) return null;
    if (notice.kind === "fallback") {
      return {
        sentence: "桌面窗口的档案目录已切到数据目录：默认位置不可写，本地界面偏好（主题缓存等）会从新档案开始。",
        detail: notice.fallback ?? null,
      };
    }
    if (notice.kind === "unavailable") {
      return {
        sentence: "默认档案目录与回退目录都不可写，桌面窗口可能无法显示。",
        detail: notice.fallback ?? null,
      };
    }
    return null;
  });
  const health = ref<Health | null>(null);
  const onboarding = ref<Onboarding | null>(null);
  const presentation = ref<PresentationState | null>(null);
  // 三档天气（Starlit 借题）：Core 的 emotion.get 给出档位，壳只渲染，不自行推导。
  const moodWeather = ref<{ band: string; label: string } | null>(null);
  const wsState = ref("idle");
  const error = ref("");
  // Goals (11.5): Core has had propose -> accept -> explain over IPC for a long
  // time, and the shell used NONE of it, so her proposals and her reasons were
  // invisible. These three refs are the whole surface.
  const goals = ref<GoalRow[]>([]);
  // 「她现在在忙什么」：她**自己**的目标与她**自己**项目的下一步。两样都是她写下的
  // 文字（不是系统替她总结的句子），所以这一面只是把散在三个面板里的事实收到一处，
  // 不新增任何关于她的断言。
  const herGoals = ref<GoalRow[]>([]);
  const herQuestions = ref<
    { project_id: string; project_title: string; question: string }[]
  >([]);
  // 「她还没写完的」: her own half-written drafts, read back from Core (P-56).
  // The words are HERS -- a draft that cannot be read any more says so
  // instead of rendering as a blank line.
  const herImpulses = ref<
    { thought_id: string; content: string; readable: boolean }[]
  >([]);
  const herNextSteps = ref<{ project_id: string; title: string; text: string }[]>([]);
  // 「我们之间的约定」: Core has had agreement.list / agreement.add /
  // agreement.supersede for a long time and the shell used NONE of them, so the
  // user could neither see the agreements nor make one -- and §11.5 says the
  // agreements steer how she listens, suggests and stays silent.
  const agreements = ref<Agreement[]>([]);
  const agreementBusy = ref(false);
  const agreementError = ref("");
  const goalProposals = ref<GoalRow[]>([]);
  // Finished goals. They leave the working list on purpose -- a done goal is not
  // work in progress -- but they must not VANISH: a click on 做完了 that empties
  // the screen reads as "the app swallowed it", which is the same class of defect
  // as the loading bubble.
  const goalsCompleted = ref<GoalRow[]>([]);
  // Goals that were given up on. They leave the working list, but they do not
  // vanish: a goal that was abandoned, with the reason, is a fact about us --
  // hiding it would read as "the app swallowed it" (the same reasoning the
  // finished list follows).
  const goalsAbandoned = ref<GoalRow[]>([]);
  // §3: 「用户目标、她的目标和共同目标不能混成一个待办列表」. The store can
  // answer for ONE owner at a time; the card is where that separation becomes
  // visible. "all" is the default because a person arriving at the card has not
  // decided whose list they are looking at yet.
  const goalOwnerFilter = ref<"all" | "user" | "companion" | "shared">("all");
  const goalExplanation = ref<GoalExplanation | null>(null);
  // Whether an explanation was ASKED for. Core answers null when there is
  // nothing to explain (no active goal), and "asked and got nothing" must not
  // look like "never asked".
  const goalExplained = ref(false);
  const goalBusy = ref(false);
  const goalError = ref("");
  // P-193: how many rows a history page asks for, and whether the oldest page has been
// reached. The panel shows 看更早的 only while there may be more.
const HISTORY_PAGE = 100;
// P-196: the message the chat should scroll to and mark. Set by a search hit's
// 「跳到对话」; cleared by the panel after it has scrolled once.
const focusMessageId = ref<string | null>(null);
const historyExhausted = ref(true);
const loadingOlder = ref(false);
const messages = ref<ChatMessage[]>([]);

/// P-203: 她想知道的事 -- the questions she holds and has not asked yet. The count is
/// Core's own total (never the slice), so the panel can say how many more there are.
const curiosities = ref<{ id: string; text: string; source: string; created_at: string }[]>([]);
// P-213: what she already asked, and what the person set aside. Both are part of the
// record -- a queue that only shows open questions hides the conversation.
const curiosityDecided = ref<
  { id: string; text: string; status: string; decided_at: string | null }[]
>([]);
// P-214: the TRUE count of decided rows, so the list can say how many it is not showing.
const curiosityDecidedTotal = ref(0);
const curiosityTotal = ref(0);
// P-207: when the sweep last ran (Core's answer, null = never). Without this the panel
// cannot tell "she has nothing to ask" from "she never got to look".
const curiositySweepAt = ref<string | null>(null);
const curiositySweepAdded = ref(0);
const curiosityError = ref("");

/// P-238: the queue had no way IN from the person; this is that door.
async function addCuriosity(text: string): Promise<void> {
  await send("curiosity.add", { text, source: "person" }, ["curiosity.state"]);
  await refreshCuriosities();
}

async function refreshCuriosities(): Promise<void> {
  try {
    const reply = await send("curiosity.list", { limit: SHELL_LIMITS.curiosity }, ["curiosity.state"]);
    curiosities.value =
      (reply.payload.questions as { id: string; text: string; source: string; created_at: string }[]) ?? [];
    curiosityTotal.value = Number(reply.payload.total ?? 0);
    const sweep = (reply.payload.sweep ?? {}) as { at?: string | null; added?: number };
    curiosityDecided.value =
      (reply.payload.decided as
        | { id: string; text: string; status: string; decided_at: string | null }[]
        | undefined) ?? [];
    curiosityDecidedTotal.value = Number(reply.payload.decided_total ?? 0);
    curiositySweepAt.value = sweep.at ?? null;
    curiositySweepAdded.value = Number(sweep.added ?? 0);
    curiosityError.value = "";
  } catch (cause) {
    // The card is a reading; a failed read must not look like "she wonders nothing".
    curiosityError.value = String(cause);
  }
}

async function decideCuriosity(id: string, ask: boolean): Promise<void> {
  await send("curiosity.decide", { curiosity_id: id, ask }, ["curiosity.state"]);
  await refreshCuriosities();
}

/// P-198: the threads a person can go back to, newest first.
const conversations = ref<{ id: string; title: string; updated_at: string }[]>([]);
// P-233: whether the thread picker is showing a slice.
const conversationsMore = ref(false);
async function refreshConversations(): Promise<void> {
  const reply = await send("conversation.list", { limit: SHELL_LIMITS.threads }, ["conversation.list_state"]);
  // P-233: Core answers from a limit+1 read, so the picker can say whether the list
  // it offers is every thread.
  conversationsMore.value = Boolean(reply.payload.more);
  conversations.value =
    (reply.payload.conversations as { id: string; title: string; updated_at: string }[]) ?? [];
}

/// P-198: switch to one of them. A plain history read REPLACES the panel (the paging
/// flag is absent), which is exactly right: this window now shows another thread.
async function switchConversation(id: string): Promise<void> {
  if (!id || id === conversationId.value) return;
  conversationId.value = id;
  focusMessageId.value = null;
  await send("conversation.history", { conversation_id: id }, ["conversation.history_state"]);
}

/// P-197: begin a new conversation. Core creates it and answers with its id; the panel
/// empties because this window now belongs to a different thread, not because anything
/// was deleted. The old thread stays readable (search still finds it).
async function startNewConversation(): Promise<void> {
  const reply = await send("conversation.new", {}, ["conversation.new_state"]);
  const cid = reply.payload.conversation_id as string | undefined;
  if (!cid) return;
  conversationId.value = cid;
  messages.value = [];
  focusMessageId.value = null;
  historyExhausted.value = true;
  markHistorySpoken();
}

/// P-196: bring one message into view. If the panel already holds it, only mark it;
/// otherwise load the window that ends at it (the same read as P-194) and mark the
/// row it landed on. Cleared afterwards so a re-render does not keep the highlight.
async function jumpToMessage(seq: number): Promise<void> {
  if (!seq) return;
  const held = messages.value.find((m) => (m as { seq?: number }).seq === seq);
  if (!held) {
    const window = await loadAround(seq, 9);
    if (window.length) messages.value = window;
  }
  const target = messages.value.find((m) => (m as { seq?: number }).seq === seq);
  if (target) focusMessageId.value = target.id;
}

function clearFocusMessage(): void {
  focusMessageId.value = null;
}

/// P-194: the lines around one message (a search hit). Asks for the page that ENDS at
/// that message -- `before_seq` is exclusive, so +1 includes the hit itself -- and
/// returns the rows without touching the chat the person is looking at.
async function loadAround(seq: number, size = 7): Promise<ChatMessage[]> {
  if (!seq) return [];
  const reply = await send(
    "conversation.history",
    { conversation_id: conversationId.value, before_seq: seq + 1, limit: size },
    ["conversation.history_state"],
  );
  return ((reply.payload.messages as ChatMessage[]) || []);
}

/// P-193: ask Core for the page before the oldest message the panel holds. The reply
/// carries `before: true`, which tells the event handler to prepend instead of
/// replacing. Nothing happens while a page is already in flight, and nothing is asked
/// once the oldest page has been reached.
async function loadOlder(): Promise<void> {
  if (loadingOlder.value || historyExhausted.value) return;
  const oldest = messages.value.find((m) => typeof (m as { seq?: number }).seq === "number");
  const oldestSeq = (oldest as { seq?: number } | undefined)?.seq ?? 0;
  if (!oldestSeq) {
    historyExhausted.value = true;
    return;
  }
  loadingOlder.value = true;
  try {
    await send(
      "conversation.history",
      { conversation_id: conversationId.value, before_seq: oldestSeq, limit: HISTORY_PAGE },
      ["conversation.history_state"],
    );
  } finally {
    loadingOlder.value = false;
  }
}
  const conversationId = ref<string | null>(null);
  const activeRunId = ref<string | null>(null);
  // Her WORDS for a slow pause (audit G-02): a status line under her name, not
  // a message bubble. Cleared as soon as the first byte (or the run) lands.
  const typingLine = ref<string | null>(null);
  // The busy line (P-131): she said "wait, I am in the middle of something"
  // when the person wrote while she was busy. It is NOT tied to a run -- the
  // message is parked, so there is no run to be responding in -- and it is why
  // the status line has to render without `responding`.
  const awayLine = ref<string | null>(null);
// P-162: realtime voice events (voice.state with omni: true) are BROADCASTS, not
// replies, so a caller that wants them has no request to point at. This is a tiny
// listener registry: the call composable subscribes, the socket dispatches.
// P-171: Core already pushes the facts it holds about the PERSON (user-subject
// assertions, bounded) in every snapshot -- and the shell read none of them, so the
// only way to find out what she believes about you was to guess a search query.
// These are facts about the person, not her inner state: showing them is the
// "memory is auditable" half of the forget path that already existed.
const userFacts = ref<UserFact[]>([]);

// P-172: the snapshot is read once per connection, so the list went stale the moment
// she learned something new (measured: nine facts written, one row on screen). The
// narrow read is memory.working, which already carries user_facts -- re-reading it
// when the memory view is opened makes the list describe the store, not the boot.
// A read that was issued BEFORE a write must never land after it: the view-open
// refresh and the post-forget refresh can overlap, and last-write-wins put a forgotten
// fact back on screen (measured: "1 !== 0" right after a confirmed forget). Each read
// takes a ticket; only the newest ticket may replace the list.
let factsTicket = 0;
async function refreshUserFacts() {
  const mine = ++factsTicket;
  const reply = await request("memory.working", {});
  // request() swallows a failure and returns null: keep the last good list then, so
  // a transient error does not read as "she forgot everything about you".
  if (!reply || mine !== factsTicket) return;
  userFacts.value = (reply.payload.user_facts as UserFact[] | null) ?? [];
}

// Forgetting asks Core, then re-reads: the list is never patched ahead of the answer.
async function forgetUserFact(assertionId: string) {
  await send("memory.forget", { assertion_id: assertionId }, ["memory.state"]);
  await refreshUserFacts();
}

const omniHandlers = new Set<(payload: Record<string, unknown>) => void>();
function onOmniEvent(handler: (payload: Record<string, unknown>) => void): () => void {
  omniHandlers.add(handler);
  return () => { omniHandlers.delete(handler); };
}
  const sending = ref(false);
  const pendingApprovals = ref<ToolApprovalItem[]>([]);
  const lastToolResult = ref<Record<string, unknown> | null>(null);
  const lastOpenUrl = ref<string | null>(null);
  const profiles = ref<Array<Record<string, unknown>>>([]);
  // D2-b: her recent finished steps, newest first — the 近况 card's data. The
  // broadcast updates it live; a (re)connect re-reads the authoritative rows,
  // which is how a window that missed events heals (R6's rule: the query, not
  // an event log, is the recovery path).
  const recentSteps = ref<StepEvent[]>([]);
  let lastBootId = "";
  let lastSeq = 0;

  function absorbStep(step: StepEvent | null | undefined) {
    if (!step?.step_id) return;
    const rest = recentSteps.value.filter((item) => item.step_id !== step.step_id);
    recentSteps.value = [step, ...rest].slice(0, RECENT_STEPS_MAX);
    // A succeeded step is what a reflection candidate is made from (C3.2), so the
    // review surface re-reads here — from the same authoritative query, not from
    // the broadcast body, which carries no reflections.
    if (step.phase === "succeeded") void refreshReflectionCandidates();
    // A step of HERS that did not finish leaves a draft in her private space
    // (P-38). The step's terminal event is the only signal the shell gets, so
    // this is where her drawer gets re-read -- otherwise the card would keep
    // showing a state that stopped being true.
    void refreshInnerThoughts();
    // A meme the person declared lands here too (the same terminal event).
    void refreshCultureMemes();
  }

  // C3-b: observations she produced from real work, waiting for someone to agree
  // they are hers. They are never in the authoritative list until promoted.
  const reflectionCandidates = ref<ReflectionCandidate[]>([]);

  async function refreshReflectionCandidates() {
    try {
      const reply = await send("reflection.candidates", {}, ["reflection.candidates"]);
      reflectionCandidates.value =
        (reply.payload.candidates as ReflectionCandidate[]) ?? [];
    } catch { /* 评审面读不到不影响聊天；事实仍在 Core */ }
  }

  async function promoteReflection(reflectionId: string) {
    await send("reflection.promote", { reflection_id: reflectionId }, ["reflection.promote"]);
    await refreshReflectionCandidates();
  }

  // C3-c: the other judgement a person can make — "this is not hers". The
  // candidate leaves the queue and never reaches the prompt; Core keeps the
  // row as the ledger of what was declined.
  async function rejectReflection(reflectionId: string) {
    await send("reflection.reject", { reflection_id: reflectionId }, ["reflection.reject"]);
    await refreshReflectionCandidates();
  }

  // P-33: her private space. 「她还没说的」 and 「她告诉你的」 are two halves of
  // ONE read (Core's inner.list answers both), so a thought can never show up
  // in two places at once -- and the shell never owns the list, it mirrors it.
  const innerThoughts = ref<InnerThought[]>([]);
  const sharedThoughts = ref<InnerThought[]>([]);
  const innerError = ref("");
  // Whether she keeps her private thoughts at all (inner-life §11). The
  // person can close her private space; then she stops keeping things and
  // nothing uses what she already kept. The switch has to show its state --
  // a switch you cannot see is not a switch.
  const innerSpaceEnabled = ref(true);
  // The memes the person established (shared-culture §2). They are kept by
  // Core; the shell only mirrors the list.
  const cultureMemes = ref<CultureMeme[]>([]);

  async function refreshCultureMemes() {
    try {
      const reply = await send("culture.meme.list", {}, ["culture.state"]);
      cultureMemes.value = (reply.payload.memes as CultureMeme[] | undefined) ?? [];
    } catch {
      // The memes are a side surface: a failed read must not break the chat.
      cultureMemes.value = [];
    }
  }

  /** Take one of our memes back. Core retires the row; we re-read the list. */
  async function retireMeme(itemId: string) {
    try {
      await send("culture.meme.retire", { item_id: itemId }, ["culture.state"]);
      await refreshCultureMemes();
    } catch (cause) {
      innerError.value = String(cause);
    }
  }

  // The moments the person recorded as shared history (temporal-rituals §7).
  // Core keeps them and she can reach them (P-68); the shell mirrors the
  // list and can add one.
  const landmarks = ref<TemporalLandmark[]>([]);
  const landmarkError = ref("");

  async function refreshLandmarks() {
    try {
      const reply = await send("temporal.landmark.list", {}, ["temporal.state"]);
      landmarks.value = (reply.payload.landmarks as TemporalLandmark[] | undefined) ?? [];
    } catch {
      // A side surface: a failed read must not break the chat.
      landmarks.value = [];
    }
  }

  /** Record one thing we went through together (temporal-rituals §7). */
  async function addLandmark(label: string) {
    const text = label.trim();
    if (!text) return false;
    landmarkError.value = "";
    try {
      await send("temporal.landmark.add", { label: text }, ["temporal.state"]);
      await refreshLandmarks();
      return true;
    } catch (cause) {
      landmarkError.value = describeTechnicalFailure("这一条没能记下来", cause);
      return false;
    }
  }

  /** Take one back: the row goes away -- and so does her reach for it (P-70). */
  async function removeLandmark(landmarkId: string) {
    if (!landmarkId) return false;
    landmarkError.value = "";
    try {
      await send("temporal.landmark.remove", { landmark_id: landmarkId }, ["temporal.state"]);
      await refreshLandmarks();
      return true;
    } catch (cause) {
      landmarkError.value = describeTechnicalFailure("这一条没能收起来", cause);
      return false;
    }
  }

  // The rituals you agreed on (temporal-rituals §8). Core keeps them and
  // asks about them (P-71); the shell mirrors the list and can drive them.
  const rituals = ref<TemporalRitual[]>([]);
  const ritualError = ref("");

  async function refreshRituals() {
    try {
      const reply = await send("temporal.ritual.list", {}, ["temporal.state"]);
      rituals.value = (reply.payload.rituals as TemporalRitual[] | undefined) ?? [];
    } catch {
      // A side surface: a failed read must not break the chat.
      rituals.value = [];
    }
  }

  /** Agree on one: something repeatable that both of you accepted (§8). */
  async function addRitual(title: string, scheduleHint = "daily", firstAt?: string) {
    const text = title.trim();
    if (!text) return false;
    ritualError.value = "";
    try {
      await send(
        "temporal.ritual.create",
        { title: text, schedule_hint: scheduleHint, ...(firstAt ? { first_at: firstAt } : {}) },
        ["temporal.state"],
      );
      await refreshRituals();
      return true;
    } catch (cause) {
      ritualError.value = describeTechnicalFailure("这个仪式没能定下来", cause);
      return false;
    }
  }

  /** Say it happened. */
  async function confirmRitual(ritualId: string) {
    return _ritualCall("temporal.ritual.confirm", { ritual_id: ritualId }, "这一次没能记下来");
  }

  /** Skip this one -- skipping is not failing (§8). */
  async function skipRitual(ritualId: string) {
    return _ritualCall("temporal.ritual.skip", { ritual_id: ritualId }, "这一次没能跳过");
  }

  /** Set it down for now (§8: a ritual must be pausable). */
  async function pauseRitual(ritualId: string) {
    return _ritualCall("temporal.ritual.pause", { ritual_id: ritualId }, "这个仪式没能暂停");
  }

  /** Pick it up again. */
  async function resumeRitual(ritualId: string) {
    return _ritualCall("temporal.ritual.resume", { ritual_id: ritualId }, "这个仪式没能继续");
  }

  /** Change it (temporal-rituals §8: a ritual must be modifiable). */
  async function updateRitual(
    ritualId: string,
    changes: { title?: string; scheduleHint?: string; nextAt?: string },
  ) {
    const payload: Record<string, unknown> = { ritual_id: ritualId };
    if (changes.title !== undefined) payload.title = changes.title;
    if (changes.scheduleHint !== undefined) payload.schedule_hint = changes.scheduleHint;
    if (changes.nextAt !== undefined) payload.next_at = changes.nextAt;
    return _ritualCall("temporal.ritual.update", payload, "这个仪式没能改");
  }

  async function _ritualCall(type: string, payload: Record<string, unknown>, problem: string) {
    ritualError.value = "";
    try {
      await send(type, payload, ["temporal.state"]);
      await refreshRituals();
      return true;
    } catch (cause) {
      ritualError.value = describeTechnicalFailure(problem, cause);
      return false;
    }
  }

  async function refreshInnerThoughts() {
    try {
      const reply = await send("inner.list", {}, ["inner.state"]);
      innerThoughts.value = (reply.payload.thoughts as InnerThought[] | undefined) ?? [];
      sharedThoughts.value = (reply.payload.shared as InnerThought[] | undefined) ?? [];
      if (typeof reply.payload.enabled === "boolean") innerSpaceEnabled.value = reply.payload.enabled;
      innerError.value = "";
    } catch (cause) {
      innerError.value = String(cause);
    }
  }

  /// 对象仓里的一段字节（asset.get）。历史里的一条语音/图片只有引用，
  /// 没有这个读口就永远打不开。返回 base64 与 mime，由调用方决定怎么用。
  async function readAsset(objectKey: string): Promise<{ data: string; mediaType: string }> {
    const reply = await send("asset.get", { object_key: objectKey }, ["asset.state"]);
    const data = String(reply.payload.data_base64 ?? "");
    if (!data) {
      // Core 在取不到时回 error envelope（asset_error / not_found），走到
      // 这里的空 data 是载荷形状异常——fail-fast 让气泡显示失败提示，
      // 不许渲染成静默的坏图或静音。
      throw new Error("这份内容已经取不回来了");
    }
    return {
      data,
      // Core 恒定回传 media_type（未记录时回落 octet-stream）；缺字段时的
      // 兜底用中性值，猜成 audio/wav 会把图片标成音频。
      mediaType: String(reply.payload.media_type ?? "application/octet-stream"),
    };
  }

  // Her diary (audit G-09). Core owns the once-a-day rule; the shell mirrors
  // what it answers. Two reads because "today" and "before" are two questions:
  // today's page may not exist while older pages do, and an empty day is
  // honest, not a loading state.
  const diaryEntries = ref<DiaryEntry[]>([]);
  const diaryToday = ref<DiaryEntry | null>(null);
  const diaryError = ref("");

  async function refreshDiary() {
    try {
      const [todayReply, recentReply] = await Promise.all([
        request("diary.today", {}),
        request("diary.recent", { limit: SHELL_LIMITS.diary }),
      ]);
      if (todayReply) {
        diaryToday.value = (todayReply.payload.entry as DiaryEntry | null | undefined) ?? null;
      }
      if (recentReply) {
        diaryEntries.value = (recentReply.payload.entries as DiaryEntry[] | undefined) ?? [];
      }
      diaryError.value = "";
    } catch (cause) {
      diaryError.value = String(cause);
    }
  }

  /** Read it to me. Core records the decision AND posts her line into this
   * conversation, so the gesture has a consequence where she actually talks. */
  async function shareThought(thoughtId: string) {
    try {
      await send(
        "inner.share",
        { thought_id: thoughtId, conversation_id: conversationId.value ?? "" },
        ["inner.state"],
      );
      await refreshInnerThoughts();
    } catch (cause) {
      innerError.value = String(cause);
    }
  }

  /** Keep her private thoughts, or stop keeping them.

   * Closing it is the person's choice (inner-life §11): she stops keeping new
   * things and nothing uses what she already kept. It does NOT erase what she
   * kept -- looking at her private self is not the right to rewrite it.
   */
  /** Forget one thing of hers (inner-life §10: the delete entrance).

   * Only the private half can be deleted -- what she already said stays said
   * (that is what 收回 is for). */
  async function forgetThought(thoughtId: string) {
    try {
      await send("inner.forget", { thought_id: thoughtId }, ["inner.state"]);
      await refreshInnerThoughts();
    } catch (cause) {
      innerError.value = String(cause);
    }
  }

  async function setInnerSpace(enabled: boolean) {
    try {
      await send("inner.space.set", { enabled }, ["inner.state"]);
      await refreshInnerThoughts();
    } catch (cause) {
      innerError.value = String(cause);
    }
  }

  /** Take it back: a later hide re-seals it (share -> hide -> regret). */
  async function hideThought(thoughtId: string) {
    try {
      await send("inner.hide", { thought_id: thoughtId }, ["inner.state"]);
      await refreshInnerThoughts();
    } catch (cause) {
      innerError.value = String(cause);
    }
  }

  // B5: proactive candidates, one state shared by the initiatives panel and
  // the float bubble. The gate verdict is Core-owned (initiative.arbitrate);
  // this surface only mirrors it — acceptance/rejection stays a Core decision.
  const initiativeCandidates = ref<InitiativeCandidate[]>([]);
  // The proposals the user already answered. A decided proposal used to vanish
  // from the surface: the decision was recorded in the store, but the panel showed
  // nothing afterwards, so the person who answered it had no trace -- the same
  // defect class as a goal that disappears when it is finished.
  const initiativeDecided = ref<InitiativeCandidate[]>([]);
  // Why she stayed quiet today (P-244): a pure projection Core computes from
  // the same row that counts what she said.
  const initiativeSilence = ref<InitiativeSilence | null>(null);
  // 开口模式与「本会说什么」：模式归 Core（app_meta 持久化），壳只读写。
  const initiativeMode = ref<string>("speak");
  const initiativeWould = ref<InitiativeWould[]>([]);
  const initiativeVerdicts = ref<Record<string, InitiativeVerdict>>({});
  // 两把小锁替代一把大锁：模式切换（mode.set + 重读）与候选采纳
// （shareThought + decide + 重读）是两条互不冲突的写路径——共用一把锁
// 会让用户在切模式时点「采纳」被静默忽略（反之亦然）。refreshInitiatives
// 由两条路径各自 await，靠一个只增的 token 让最新那次读取写回：并发重读
// 不会互相覆盖，较早发出、携带旧口径的回包也不会盖住新模式。
const modeBusy = ref(false);
const decideBusy = ref(false);
const initiativeBusy = computed(() => modeBusy.value || decideBusy.value);
  const initiativeError = ref("");

  // §A3 life snapshot pump: Core pushes the life-state cluster when it
  // CHANGES (phase flip, stage move, interests digest); a stable state emits
  // nothing, so null here means "not seen yet" and the card falls back to
  // its own pull. The shell stays a dumb renderer of Core's one fact.
  const lifeSnapshot = ref<{
    life?: {
      phase: string;
      summary: string;
      override: string | null;
      workday: { start: string; end: string };
      interests: { id: string; label: string; kind: string; strength: number }[];
      // The questions she is still holding, read back from the lines SHE wrote
      // in her own reading notes (P-50/P-51).
      questions?: {
        project_id: string;
        project_title: string;
        question: string;
      }[];
      // What she has not finished (P-56): her own half-written drafts. The
      // card reads the PULLED copy; the type says what Core sends either way.
      impulses?: { thought_id: string; content: string; readable: boolean }[];
    };
    stage?: string | null;
    // Needs ride the same pump. `significant_lines` are HER sentences about her
    // own state (Core's curated vocabulary); the bands behind them stay in
    // Core -- a person's state is not a score, so the surface shows the line.
    needs?: {
      needs?: { need_id: string; label: string; level_band: string; direction: string }[];
      significant_lines?: string[];
    } | null;
  } | null>(null);

  const allowedInitiatives = computed(() =>
    initiativeCandidates.value.filter((c) => initiativeVerdicts.value[c.candidate_id]?.allowed),
  );

  async function arbitrateInitiatives(list: InitiativeCandidate[]) {
    const next = { ...initiativeVerdicts.value };
    for (const candidate of list) {
      try {
        const reply = await send(
          "initiative.arbitrate",
          { candidate_id: candidate.candidate_id },
          ["initiative.state"],
        );
        next[candidate.candidate_id] = {
          allowed: Boolean(reply.payload.allowed),
          reason: String(reply.payload.reason ?? "state"),
        };
      } catch {
        next[candidate.candidate_id] = { allowed: false, reason: "state" };
      }
    }
    initiativeVerdicts.value = next;
  }

  // 与 refreshGoals 同一条纪律：只让最新一次读取写回。切换开口模式会连发两次
  // 读（命令回包与广播），较早那次携带的是切换前的口径，先发后到就会把界面
  // 高亮改回旧模式，而 Core 里存的已经是新模式。
  let initiativesRefreshToken = 0;

  async function refreshInitiatives() {
    if (!authed.value) return;
    const token = ++initiativesRefreshToken;
    initiativeError.value = "";
    try {
      const reply = await send("initiative.list", {}, ["initiative.state"]);
      if (token !== initiativesRefreshToken) return;
      initiativeCandidates.value =
        (reply.payload.candidates as InitiativeCandidate[] | undefined) ?? [];
      initiativeDecided.value =
        (reply.payload.decided as InitiativeCandidate[] | undefined) ?? [];
      initiativeSilence.value =
        (reply.payload.silence as InitiativeSilence | undefined) ?? null;
      initiativeMode.value = (reply.payload.mode as string | undefined) ?? "speak";
      initiativeWould.value = (reply.payload.would as InitiativeWould[] | undefined) ?? [];
      await arbitrateInitiatives(initiativeCandidates.value);
    } catch (cause) {
      // The decision surface says its failures out loud: a stale list is not
      // an honest answer when the user is about to accept or dismiss.
      if (token === initiativesRefreshToken) initiativeError.value = String(cause);
    }
  }

  async function setInitiativeMode(mode: string) {
    // 重入门：请求飞行期间连点会让多次 mode.set 并发写 app_meta，后发
    // 先落库时界面高亮会与持久化值相反。只拦模式切换自身，不拦采纳。
    if (modeBusy.value) return;
    modeBusy.value = true;
    try {
      const reply = await send("initiative.mode.set", { mode }, ["initiative.state"]);
      initiativeMode.value = (reply.payload.mode as string | undefined) ?? mode;
      initiativeWould.value =
        (reply.payload.would as InitiativeWould[] | undefined) ?? initiativeWould.value;
      initiativeError.value = "";
      // 模式变了，沉默原因/候选由 Core 按新模式重算：不重读就会停留在
      // 旧模式的话（例如仍写着「只记录，没有开口」）。
      await refreshInitiatives();
    } catch (cause) {
      initiativeError.value = String(cause);
    } finally {
      modeBusy.value = false;
    }
  }

  async function decideInitiative(candidateId: string, accept: boolean) {
    // 采纳重入门：同一条候选的连点会让 decide 并发写；只拦采纳自身。
    if (decideBusy.value) return;
    decideBusy.value = true;
    initiativeError.value = "";
    try {
      // She proposed to tell you something: accepting it IS what lets the line
      // leave her private space. So the share comes FIRST -- the line goes out
      // through the gate and she says it in the conversation -- and the decision
      // then closes the proposal. A refusal shares nothing.
      if (accept) {
        const candidate = initiativeCandidates.value.find((c) => c.candidate_id === candidateId);
        const thoughtId = (candidate?.payload as { thought_id?: string } | undefined)?.thought_id;
        if (thoughtId) await shareThought(thoughtId);
      }
      await send("initiative.decide", { candidate_id: candidateId, accept }, ["initiative.state"]);
      const next = { ...initiativeVerdicts.value };
      delete next[candidateId];
      initiativeVerdicts.value = next;
      // Re-read instead of removing the row locally: the decided list comes from
      // Core (it is the record), and a locally-removed row would leave the panel
      // with no trace of the decision at all.
      await refreshInitiatives();
    } catch (cause) {
      initiativeError.value = String(cause);
      // The decide failed in Core: re-read so the panel never shows a state
      // the store disagrees with.
      void refreshInitiatives();
    } finally {
      decideBusy.value = false;
    }
  }

  // ---- Goals (11.5) -------------------------------------------------------
  // Two lists, because the store keeps them apart: a proposal is a CANDIDATE
  // (she suggested it, nobody agreed yet) and an active goal is a decision the
  // user already took. Merging them into one list would be exactly the
  // "everything is one to-do list" the goal design refuses.
  // A slow earlier read must not overwrite a newer one. Measured 2026-07-20:
  // accepting a proposal fires TWO refreshes (the command reply and the broadcast),
  // and the slower one -- which had read the PRE-accept state -- resolved last, so
  // the accepted goal was missing from the list the user was looking at. Last
  // writer wins by COMPLETION order was the bug; the fix is to apply only the
  // newest read.
  let goalsRefreshToken = 0;

  async function refreshGoals() {
    if (!authed.value) return;
    const token = ++goalsRefreshToken;
    try {
      // Four lists, because the store's vocabulary has four relevant states:
      // candidate (her proposal, nobody agreed yet), accepted (agreed, not started),
      // active (in progress) and paused (put aside). The first three are ONE list
      // for the user: a goal the user just accepted is already "ours" even before
      // it is advanced, and listing only 'active' made an accepted goal vanish from
      // the screen at the exact moment the user said yes. Paused is read too --
      // otherwise putting a goal aside would make it disappear, which reads as
      // "lost" rather than "later".
      const owner =
        goalOwnerFilter.value === "all" ? {} : { owner: goalOwnerFilter.value };
      // P-178: SEVEN reads, not six. advance_goal writes its terminal status as
      // "done" (Core keeps that word for older clients), while this list asked for
      // "completed" — so a goal whose last step finished vanished from the card
      // instead of moving to 「最近做完」. Both words are read and merged.
      const [active, accepted, paused, candidates, completed, done, abandoned] =
        await Promise.all([
        send("goal.list", { ...owner, status: "active" }, ["goal.state"]),
        send("goal.list", { ...owner, status: "accepted" }, ["goal.state"]),
        send("goal.list", { ...owner, status: "paused" }, ["goal.state"]),
        send("goal.list", { ...owner, status: "candidate" }, ["goal.state"]),
        send("goal.list", { ...owner, status: "completed" }, ["goal.state"]),
        send("goal.list", { ...owner, status: "done" }, ["goal.state"]),
        send("goal.list", { ...owner, status: "abandoned" }, ["goal.state"]),
      ]);
      if (token !== goalsRefreshToken) return;
      goals.value = [
        ...((active.payload.goals as GoalRow[] | undefined) ?? []),
        ...((accepted.payload.goals as GoalRow[] | undefined) ?? []),
        ...((paused.payload.goals as GoalRow[] | undefined) ?? []),
      ];
      goalProposals.value = (candidates.payload.goals as GoalRow[] | undefined) ?? [];
      goalsCompleted.value = [
        ...((completed.payload.goals as GoalRow[] | undefined) ?? []),
        ...((done.payload.goals as GoalRow[] | undefined) ?? []),
      ];
      goalsAbandoned.value = (abandoned.payload.goals as GoalRow[] | undefined) ?? [];
    } catch (cause) {
      // A stale list is not an honest answer while the user is about to accept
      // something, so the failure says so instead of silently showing old rows.
      if (token !== goalsRefreshToken) return;
      goalError.value = String(cause);
    }
  }

  // Switching the owner segment re-reads the lists for that owner only.
  async function refreshHerFocus() {
    if (!authed.value) return;
    try {
      const [goalReply, projectReply, lifeReply] = await Promise.all([
        send("goal.list", { owner: "companion", status: "active" }, ["goal.state"]),
        send("project.list", { owner: "companion" }, ["project.state"]),
        // Read FRESH: the life snapshot is pushed every 90s, so it is stale
        // right after she writes something down.
        send("life.status", {}, ["life.state"]),
      ]);
      herQuestions.value = (
        (lifeReply.payload.life as { questions?: typeof herQuestions.value } | undefined)
          ?.questions ?? []
      );
      herImpulses.value = (
        (lifeReply.payload.life as { impulses?: typeof herImpulses.value } | undefined)
          ?.impulses ?? []
      );
      herGoals.value = (goalReply.payload.goals as GoalRow[] | undefined) ?? [];
      herNextSteps.value = (
        (projectReply.payload.projects as
          | { project_id: string; title: string; next_step?: unknown }[]
          | undefined) ?? []
      )
        .map((project) => {
          const step = project.next_step;
          const text =
            typeof step === "string" ? step : ((step as { text?: string } | undefined)?.text ?? "");
          return {
            project_id: String(project.project_id ?? ""),
            title: String(project.title ?? ""),
            text: String(text ?? ""),
            // Who the step is waiting on (Core's own fact: §10 「需要用户选择时
            // 进入 waiting，不替用户决定」). Without it the glance card shows a
            // step that is actually blocked on the person, as if it were moving.
            waiting_on: String((project as { waiting_on?: string | null }).waiting_on ?? ""),
          };
        })
        .filter((item) => item.text !== "");
    } catch {
      // A half-read glance card is worse than an empty one: both lists stay
      // cleared and the next refresh is the recovery path.
      herGoals.value = [];
      herNextSteps.value = [];
    }
  }

  async function setGoalOwnerFilter(owner: "all" | "user" | "companion" | "shared") {
    goalOwnerFilter.value = owner;
    await refreshGoals();
  }

  // ---- 约定 (11.5) ---------------------------------------------------------
  async function refreshAgreements() {
    if (!authed.value) return;
    try {
      const reply = await send("agreement.list", {}, ["agreement.state"]);
      agreements.value = (reply.payload.agreements as Agreement[] | undefined) ?? [];
    } catch (cause) {
      agreementError.value = String(cause);
    }
  }

  async function addAgreement(text: string) {
    const body = text.trim();
    if (!body) return;
    agreementBusy.value = true;
    agreementError.value = "";
    try {
      await send(
        "agreement.add",
        { text: body, source: "user", actor: "user" },
        ["agreement.state"],
      );
      await refreshAgreements();
    } catch (cause) {
      agreementError.value = String(cause);
    } finally {
      agreementBusy.value = false;
    }
  }

  // There is no "remove": the store's vocabulary is supersede (a new text
  // replaces the old one), so the surface offers exactly that and nothing more.
  async function supersedeAgreement(agreementId: string, text: string) {
    const body = text.trim();
    if (!body) return;
    agreementBusy.value = true;
    agreementError.value = "";
    try {
      await send(
        "agreement.supersede",
        { agreement_id: agreementId, text: body, actor: "user" },
        ["agreement.state"],
      );
      await refreshAgreements();
    } catch (cause) {
      agreementError.value = String(cause);
    } finally {
      agreementBusy.value = false;
    }
  }

  async function acceptGoal(goalId: string) {
    goalBusy.value = true;
    goalError.value = "";
    try {
      await send("goal.accept", { goal_id: goalId }, ["goal.state"]);
      // Re-read rather than patching locally: the store may refuse for a reason
      // of its own (a criterion nobody can check), and the shell must not show a
      // state Core disagrees with.
      await refreshGoals();
    } catch (cause) {
      goalError.value = String(cause);
      await refreshGoals();
    } finally {
      goalBusy.value = false;
    }
  }

  // A goal the USER states. Core's goal.create is the fast path: straight to
  // "active", and it asks for no success criterion -- that requirement belongs to
  // the candidate edge, which is where HER proposals live (propose_goal refuses a
  // criterion-free candidate, and §4 wants one). The owner is "user" because
  // §3 keeps the three vocabularies apart on purpose.
  async function createGoal(title: string, kind: string) {
    goalBusy.value = true;
    goalError.value = "";
    try {
      await send(
        "goal.create",
        { title: title.trim(), kind, owner: "user" },
        ["goal.state"],
      );
      await refreshGoals();
    } catch (cause) {
      goalError.value = String(cause);
    } finally {
      goalBusy.value = false;
    }
  }

  // Finishing or putting aside a goal. Core's own rule is that a goal may not be
  // "pretended complete" for the sake of the narrative -- but the USER saying
  // "this one is done" is a fact the store cannot check and only they can. The
  // reason is only required for failed/abandoned (set_goal_status), so these two
  // need none.
  async function setGoalState(
    goalId: string,
    status: "completed" | "paused" | "abandoned",
    reason?: string,
  ) {
    goalBusy.value = true;
    goalError.value = "";
    try {
      await send(
        "goal.status",
        // A reason is only required for failed/abandoned (set_goal_status), so
        // the first two need none; sending it anyway would be noise.
        reason ? { goal_id: goalId, status, reason } : { goal_id: goalId, status },
        ["goal.state"],
      );
      await refreshGoals();
    } catch (cause) {
      goalError.value = String(cause);
      await refreshGoals();
    } finally {
      goalBusy.value = false;
    }
  }

  const completeGoal = (goalId: string) => setGoalState(goalId, "completed");
  const pauseGoal = (goalId: string) => setGoalState(goalId, "paused");
  /** Give up on a goal. Core refuses without a reason (§4: a failure and an
   *  abandonment both carry one), so the reason is part of the action. */
  const abandonGoal = (goalId: string, reason: string) =>
    setGoalState(goalId, "abandoned", reason);

  async function explainGoal(goalId?: string) {
    goalBusy.value = true;
    goalError.value = "";
    try {
      const reply = await send("goal.explain", goalId ? { goal_id: goalId } : {}, ["goal.explain"]);
      goalExplanation.value = (reply.payload.explanation as GoalExplanation | undefined) ?? null;
      goalExplained.value = true;
    } catch (cause) {
      goalError.value = String(cause);
    } finally {
      goalBusy.value = false;
    }
  }

  async function refreshRecentSteps() {
    try {
      const reply = await send("project.step.list", { latest: 8 }, ["project.step.list"]);
      recentSteps.value = ((reply.payload.steps as StepEvent[]) ?? []).slice(0, RECENT_STEPS_MAX);
    } catch { /* display-only; the projects view remains the full record */ }
  }

  function reconcileSteps(ack: { boot_id?: string; event_seq?: number }) {
    const boot = String(ack.boot_id ?? "");
    const seq = Number(ack.event_seq ?? 0);
    const sameBoot = boot !== "" && boot === lastBootId;
    const missed = sameBoot && seq > lastSeq;
    lastBootId = boot;
    lastSeq = Math.max(lastSeq, seq);
    // A different boot means the counter restarted: everything not re-queried
    // is unanswerable, so the display refresh is unconditional. A gap on the
    // same boot means specific broadcasts were missed — healed the same way,
    // by re-reading rows instead of replaying a log we do not keep.
    if (!sameBoot || missed || lastSeq === 0) {
      void refreshRecentSteps();
      void refreshReflectionCandidates();
      void refreshInitiatives();
      void refreshAgreements();
      // The memes the person established (shared-culture §2): Core keeps them,
      // and nothing else would tell the shell they exist.
      void refreshCultureMemes();
    }
  }
  const authed = computed(() => wsState.value === "authed");
  const needsWizard = computed(() => onboarding.value && onboarding.value.state !== "completed");
  const connectionLabel = computed(() => authed.value ? "已连接" : wsState.value === "connecting" ? "连接中" : "未连接");
  // Voice: speak assistant replies once they finish streaming, only when Core
  // reports TTS actually configured. The toggle is presentation-side only.
  const voiceMuted = ref(localStorage.getItem("sora.voice.muted") === "1");
  const ttsState = computed(() => health.value?.providers.tts ?? "");
  const voiceReady = computed(() => ttsState.value === "configured");
  // 免按键要的是转写档位，与朗读档位是两件事：只配了 TTS 的机器能听她说，
  // 但听不见你说话。
  const asrReady = computed(() => (health.value?.providers.asr ?? "") === "configured");
  function setVoiceMuted(muted: boolean) {
    voiceMuted.value = muted;
    localStorage.setItem("sora.voice.muted", muted ? "1" : "0");
    if (muted) stopSpeaking();
  }
  const spoken = new Set<string>();
  // Barge-in token: bumped whenever a new queue starts or playback stops;
  // a stale queue checks it between segments and yields (11.7).
  let queueToken: object = {};
  // The run whose last spoken bubble is still queued: bubbles of the same
  // turn append instead of clearing (a turn may arrive as several messages).
  let lastSpokenRunId: string | null = null;
  // Core-driven streaming speech (R1): frames arrive per sentence, in order, and
  // all belong to one run. A new run supersedes whatever is left of the old queue.
  let audioRunId: string | null = null;
  function markHistorySpoken() {
    // 只标已完成的那几条：把还在 streaming 的回复也标上，等于替另一扇窗决定
    // 「这条已经读过了」——交接发生时它还没有文本，完成后两个实例都不会再读。
    for (const m of messages.value) {
      if (m.role === "assistant" && m.status === "complete") spoken.add(m.id);
    }
  }
  // 11.6: vault lifecycle. Status comes from Core; locking is a Core decision
  // (lock screen/sleep also lock it from the Rust side), never a local flag.
  // `db_encrypted` reports whether the DATABASE FILE is actually encrypted --
  // null when Core could not tell. The vault can be unlocked over a plaintext
  // database (the engine opens before the vault exists), so this has to travel
  // with the status or the UI can only show a reassuring half-truth.
  const vault = ref<VaultSnapshot | null>(null);
  // W1: the one condition the unlock screen may use. Derived from Core's report, never
  // from an error code -- measured 2026-10-19 (U1), the sealed window used to reach the
  // user as "该能力当前不可用（技术原因：conversation not initialized）", i.e. a locked
  // vault presented as a broken app.
  const startupBlocked = computed(() => vault.value?.startup_blocked === true);
  const startupBlockReason = computed(() => vault.value?.startup_block_reason ?? null);
  // W1/W2: entering the sealed window clears whatever app-level error was already set and
  // keeps it clear (see noteError below). Without this clear, a request that failed BEFORE
  // vault.status reported the block stays in `error` and re-appears as the stale red
  // banner the moment the unlock screen goes away -- exactly the defect W2 measured
  // (banner_after_unlock was the same sentence, banner_after_chat was "").
  watch(startupBlocked, (blocked) => { if (blocked) error.value = ""; });

  // W1/W2: the sealed window's `unavailable` answers are a WAIT, not a failure. Putting one
  // in `error` is what rendered the whole window as an application-level red banner, and
  // the banner then outlived the unlock because only the next SUCCESSFUL command cleared it.
  // The unlock screen says where the app is; this surface stays quiet.
  function noteError(cause: unknown) {
    if (startupBlocked.value) return;
    error.value = String(cause);
  }
  async function refreshVault() {
    try {
      const reply = await send("vault.status", {}, ["vault.state"]);
      vault.value = reply.payload as unknown as NonNullable<typeof vault.value>;
    } catch { /* status is best-effort; the connection banner shows failures */ }
  }
  async function lockVault() {
    try { await send("vault.lock", { reason: "manual" }, ["vault.state"]); } catch (e) { error.value = String(e); }
    await refreshVault();
  }
  async function unlockVault(password: string) {
    const reply = await send("vault.unlock", { password }, ["vault.state"]);
    // W2 (measured 2026-10-19, U1): the success path must clear the app-level error HERE.
    // The banner used to survive the unlock and only disappear on the next successful
    // command, so the one moment the user had just fixed the problem looked unchanged.
    error.value = "";
    // Core reports the window as over in the unlock reply itself (continuity.py clears
    // ctx.startup_blocked before building it), so the screen lifts without waiting for a
    // second round trip -- but the reply is a snapshot taken INSIDE that command, so the
    // fresh read still follows and is what the panel renders.
    vault.value = reply.payload as unknown as VaultSnapshot;
    await refreshVault();
  }
  // The watcher below only ever acts on an assistant message that has just become
  // complete and has not been spoken yet. The old key rebuilt an id:role:status
  // string for the WHOLE list on every streaming delta (every token); this key
  // names exactly the thing the watcher reacts to.
  const nextSpeakableId = computed(() => messages.value.find(
    (m) => m.role === "assistant" && m.status === "complete" && !spoken.has(m.id),
  )?.id ?? "");
  watch(
    () =>
      // 所有权在键里：isVoiceOwner 读的是 useBodySurface 的 active ref，
      // 放进 watch 源里 Vue 会把它一并追踪。否则两个窗口都隐藏时完成的
      // 一条消息，两边的所有权门都直接 return，之后用户再打开任一窗口，
      // 其余依赖都没变、这条消息永远不会被朗读（静默漏读）。
      `${ttsState.value}|${voiceMuted.value}|${nextSpeakableId.value}|${
        isVoiceOwner() ? "owner" : "guest"
      }`,
    (key, previousKey) => {
      // 语音所有权：主窗与浮窗各有一个 useCompanion 实例，两者都会收到同一条
      // 完成广播；两个实例同时朗读会让同一句话被合成并播放两次。所有权跟随
      // 原生 body primary：当前可见的那个窗口朗读，两个窗口都隐藏时没有声音。
      // 手动语音输入由用户自己发起，不受此门。
      //
      // 所有权交接（guest → owner）：两个实例的 spoken 互不共享，另一扇窗
      // 可能已经朗读过当前待读的那条——先把手头历史标成已读，避免切换
      // 窗口时同一句话被重新合成播放。代价是两窗都隐藏时完成的消息不再
      // 被补读，与「都隐藏时没有声音」是同一口径。
      const becameOwner =
        key.endsWith("|owner") && !(previousKey ?? "").endsWith("|owner");
      if (becameOwner) markHistorySpoken();
      if (!isVoiceOwner()) return;
      if (!voiceReady.value || voiceMuted.value || !authed.value) return;
      const done = messages.value.find(
        (m) => m.role === "assistant" && m.status === "complete" && !spoken.has(m.id),
      );
      if (!done) return;
      spoken.add(done.id);
      const text = done.content.trim();
      // Error placeholders from the model adapter read like speech but are not her.
      if (!text || text.startsWith("（模型网关错误") || text.startsWith("（无法连接模型网关")) return;
      // Human pacing: one turn may ship several bubbles. Bubbles of the SAME
      // run queue in order -- her voice keeps going -- while any other run
      // supersedes the leftover queue (barge-in).
      const append = done.run_id != null && done.run_id === lastSpokenRunId;
      lastSpokenRunId = done.run_id ?? null;
      if (!append) queueToken = {}; // a new queue supersedes any leftover one
      void speakUtteranceQueue(text, done.id, append);
    },
  );
  let socket: WebSocket | null = null;
  let timer: number | undefined;
  let presenceTimer: number | undefined;
  let disposed = false;
  let refreshing = false;
  let endpoint = "";

  const send: SendFn = (type, payload = {}, expect) => new Promise((resolve, reject) => {
    const connection = socket;
    if (!connection || connection.readyState !== WebSocket.OPEN || !authed.value) {
      reject(new Error("早空暂时没有连接")); return;
    }
    const id = crypto.randomUUID();
    const cleanup = () => {
      clearTimeout(timeout); connection.removeEventListener("message", onMessage);
      connection.removeEventListener("close", onClose);
    };
    const onClose = () => { cleanup(); reject(new Error("连接已断开")); };
    const timeout = window.setTimeout(() => { cleanup(); reject(new Error("请求超时")); }, 30000);
    const onMessage = (event: MessageEvent) => {
      let reply: Reply;
      try { reply = JSON.parse(event.data); } catch { return; }
      if (reply.reply_to !== id) return;
      cleanup();
      if (reply.type === "error") {
        // The code picks a Chinese sentence and the diagnosis rides along as labelled
        // detail. Measured 2026-10-18: 167 of Core's 203 error messages are English-only,
        // and panels render the caught error, so passing `payload.message` straight
        // through showed a Chinese user "goals not initialized" as the whole message.
        reject(new Error(describeCoreError(reply.payload.code, reply.payload.message)));
      }
      else if (expect && !expect.includes(reply.type)) reject(new Error("应答类型不匹配"));
      else resolve(reply);
    };
    connection.addEventListener("message", onMessage);
    connection.addEventListener("close", onClose);
    try { connection.send(JSON.stringify({ v: 1, revision: 0, id, type, payload })); }
    // A rejection reason must be an Error: `String(e)` at the call site reads
    // `.message` and would otherwise render "[object Object]" for a thrown
    // object. The socket's own failure text is the sentence to keep.
    catch (e) { cleanup(); reject(e instanceof Error ? e : new Error(String(e))); }
  });

  async function request(type: string, payload: Record<string, unknown> = {}) {
    try { return await send(type, payload); }
    catch (e) { noteError(e); return null; }
  }

  // A run is "active" only while one of its messages is still streaming. The
  // protocol's success path ends with conversation.delta(done=true) followed by
  // conversation.message and never emits a terminal conversation.run_state -
  // that event is cancel/error only (see docs/compose/spec/m5-soak-runner.md).
  // Clearing activeRunId only on run_state therefore left the composer stuck on
  // "停止回应" after the first reply: exactly one message could be sent per page
  // load, and the send button never came back. Derive it from message status.
  function syncActiveRun() {
    // This runs on EVERY streaming delta. The old form allocated a copy of the
    // whole array and reversed it before scanning; walking backwards in place
    // finds the streaming message in a couple of steps and allocates nothing.
    const list = messages.value;
    activeRunId.value = null;
    for (let i = list.length - 1; i >= 0; i--) {
      const message = list[i];
      if (message.status === "streaming") { activeRunId.value = message.run_id ?? null; return; }
    }
  }

  // Per-token lookups (conversation.delta / conversation.message) used a forward
  // scan of the whole history; the message being streamed is at or within a step
  // of the tail, so scanning backwards is one or two steps instead of n. Ids are
  // unique -- conversation.ack refuses to push a duplicate -- so first-match and
  // last-match cannot differ.
  function messageById(id: string) {
    const list = messages.value;
    for (let i = list.length - 1; i >= 0; i--) if (list[i].id === id) return list[i];
    return undefined;
  }

  function apply(reply: Reply) {
    const p = reply.payload;
    // seq is a property of the *event*, not of who received it (R7): track the
    // max seen so a reconnect can tell "you missed broadcasts" from "all quiet".
    // Command replies never advance the counter, so they carry no seq to learn.
    if (typeof reply.seq === "number" && reply.seq > lastSeq) lastSeq = reply.seq;
    if (reply.type === "onboarding.state") onboarding.value = p as unknown as Onboarding;
    else if (reply.type === "presentation.state") presentation.value = p as unknown as PresentationState;
    else if (reply.type === "emotion.state") {
      const weather = (p as { weather?: { band: string; label: string } | null }).weather;
      moodWeather.value = weather ?? null;
    }
    else if (reply.type === "core.snapshot_state" || reply.type === "conversation.history_state") {
      // A reloaded history carries the failed turn's reason (Core joins the run's
      // error into the message), so the sentence survives a restart. Without it a
      // failed turn showed a bare「未完成」after a reload, right after explaining
      // itself in the session.
      // P-193: a paging read (看更早的) prepends to what the panel already holds. The
      // flag is Core's: a plain history read carries no `before`, so it still replaces.
      const older = p.before === true;
      const incoming = ((p.messages as ChatMessage[]) || []).map((m) => {
        const created = (m as unknown as { created_at?: string }).created_at;
        const stamped = created ? { ...m, at: created } : m;
        if (stamped.role !== "assistant" || stamped.status !== "error") return stamped;
        const reason = (stamped as unknown as { error?: string }).error;
        return reason ? { ...stamped, errorText: describeRunError(reason) } : stamped;
      });
      messages.value = older ? [...incoming, ...messages.value] : incoming;
      // Whether there is more, from what Core actually returned: a full page means the
      // cursor may still have rows behind it.
      historyExhausted.value = !older && incoming.length < HISTORY_PAGE;
      if (older) historyExhausted.value = incoming.length < HISTORY_PAGE;
      conversationId.value = (p.conversation_id as string) || null;
      // Replayed history was never "just said" in this session: never read it aloud.
      markHistorySpoken();
      syncActiveRun();
      if (p.presentation) presentation.value = p.presentation as PresentationState;
      // P-171: the facts about the person, straight from Core's user-model view.
      // P-172: keep what Core sent (it is already bounded at 200); the panel
      // decides how many to show and says when it is showing a slice.
      userFacts.value = (p.user_facts as UserFact[] | null) ?? [];
    } else if (reply.type.startsWith("conversation.")) {
      const cid = p.conversation_id as string | undefined;
      if (cid && conversationId.value && cid !== conversationId.value) return;
      if (!conversationId.value && cid) conversationId.value = cid;
      if (reply.type === "conversation.ack") {
        // The run id must live on the message too: syncActiveRun() reads it from
        // there, so a message pushed without it would hide the stop button as soon
        // as the first delta arrived, making a running reply impossible to cancel.
        const runId = (p.run_id as string) || undefined;
        const id = p.assistant_message_id as string;
        // P-312: NO browser-clock stamp here. This used to be
        //   at: new Date().toISOString()
        // and it made the time on a bubble CHANGE across a page reload: measured
        // 2026-10-28, a message that arrived at 08:51:59 showed "08:51" from this
        // clock, while Core's own created_at for the same row said 08:52 -- so the
        // reloaded history printed "08:52". The e2e assertion caught the truth
        // ("the time on a message must not change when the page reloads") and was
        // repeatedly re-run as a flake instead of being read.
        //
        // Leaving `at` undefined is the honest state: the bubble simply has no
        // time until Core says one. `timeLabel("")` is "" and the template already
        // guards on it, so nothing renders in that window -- which is right,
        // because at that instant we genuinely do not know when the row was made.
        if (id && !messages.value.some((m) => m.id === id))
          messages.value.push({
            id,
            role: "assistant",
            content: "",
            status: "streaming",
            run_id: runId,
          });
        // A deferred (parked) ack carries no run_id: it must not blank the stop
        // button of a turn that parking deliberately leaves running.
        if (runId) activeRunId.value = runId;
      } else if (reply.type === "conversation.delta") {
        // First byte (or the terminal done): the pause is over, stop explaining it.
        typingLine.value = null;
        // She is answering the parked message now: the "wait" line has done its
        // job and must not survive next to the answer.
        awayLine.value = null;
        const id = p.message_id as string;
        let message = messageById(id);
        // Same rule as the ack path above (P-312): no browser-clock stamp. A delta
        // that arrives before the terminal one must not invent a time either.
        if (!message) {
          message = {
            id,
            role: "assistant",
            content: "",
            status: "streaming",
            run_id: (p.run_id as string) || undefined,
          };
          messages.value.push(message);
        }
        // H3: the rendered face is defended independently of Core — a fence-
        // shaped marker in a delta never accumulates into visible content.
        message.content += stripInjectedFences((p.text as string) || "");
        // The terminal delta carries no text but does carry done=true: it is the
        // success-path end of the run, so the message stops streaming here.
        if (p.done) {
          message.status = "complete";
          // Core already owns this turn's voice (speech: "core"): the frames come
          // through voice.audio, so the chained watcher must not synthesize the
          // same sentence a second time. The flag rides the terminal delta because
          // a bubble can complete BEFORE its audio finishes synthesizing.
          if (p.speech === "core") spoken.add(message.id);
          // Core's own stamp for this message (P-57). Without it the bubble
          // kept the moment the event ARRIVED, while the reloaded history
          // showed the row's created_at -- so the time on a message changed
          // when the page was reloaded. One fact, one source.
          const stamped = p.created_at as string | undefined;
          if (stamped) message.at = stamped;
          // Omni turn (stage 1): speech already exists — play it directly and
          // mark the message spoken so the chained-TTS watcher never fires
          // (voice-architecture §2.2: one speech authority per turn).
          // conversation.delta 是广播给每个已认证窗口的：这里必须同过所有权
          // 门，否则自动朗读被门住了、omni 终帧却仍然两窗齐播。
          const audio = p.audio_base64 as string | undefined;
          if (typeof audio === "string" && audio) {
            spoken.add(message.id);
            // The bytes are already a complete WAV file (the request asked for
            // wav) — play them as-is, no second container header.
            if (isVoiceOwner()) {
              void playEncodedAudio(audio, "audio/wav").catch(() => { /* audio is best-effort */ });
            }
          }
        }
        syncActiveRun();
      } else if (reply.type === "conversation.typing") {
        // She explains a slow pause in her own words (audit G-02). A status line,
        // not a message: it must not join the history and must vanish the moment
        // the reply starts arriving.
        const runId = (p.run_id as string) || null;
        const text = payloadText(p.text) || null;
        const awayReason = p.reason === "busy" || p.reason === "resting";
        if (awayReason) {
          // Parked, not running: the person's message is waiting and the line
          // says so. This outlives the send (no run exists to own it) and is
          // cleared by the next reply. "resting" is the off-hours hold (P-144):
          // she is not around, and the text Core sends is the app's sentence
          // about when she is back -- not her pretending to be busy.
          awayLine.value = text;
        } else if (!runId || !activeRunId.value || runId === activeRunId.value) {
          // The line is her own sentence. A non-string payload value is not one,
          // and String() would render it as "[object Object]" -- so it reads as
          // "no line" instead of showing that to the user.
          typingLine.value = text;
        }
      } else if (reply.type === "conversation.message") {
        const message = messageById(p.id as string);
        const incoming = p.content == null ? undefined : stripInjectedFences(payloadText(p.content));
        // ``deferred`` rows are waiting, not an event: the shell renders a
        // parked user message exactly like a sent one.
        const stamped = (p as unknown as { created_at?: string }).created_at;
        // The assistant bubble announces its run before any of that run's audio is
        // synthesized; recording it here is what lets voice.audio reject frames
        // from an older, already-superseded turn.
        if (p.role === "assistant" && p.status === "streaming" && typeof p.run_id === "string") {
          audioRunId = p.run_id;
        }
        if (message) {
          Object.assign(message, { content: incoming ?? message.content, status: p.status ?? message.status });
          // Core's stamp wins over the arrival time (P-57): the same source the
          // reloaded history uses.
          if (stamped) message.at = stamped;
        } else if (incoming != null) messages.value.push({ ...(p as unknown as ChatMessage), content: incoming, at: stamped ?? new Date().toISOString() });
        else messages.value.push({ ...(p as unknown as ChatMessage), at: stamped ?? new Date().toISOString() });
        syncActiveRun();
        // P-33: she may have just said something she is holding back. Re-read
        // her private space in the same breath, so the card is there when she
        // has said it -- and the read is Core's answer, not a guess.
        if (p.status === "complete" || message?.status === "complete") {
          // Same rule as the terminal delta above: a bubble Core will speak
          // through voice.audio is marked here, so the watcher never re-synthesizes it.
          if (p.speech === "core") {
            const spokenId = (p.id as string) || message?.id;
            if (spokenId) spoken.add(spokenId);
          }
          void refreshInnerThoughts();
        }
      } else if (reply.type === "conversation.run_state") {
        typingLine.value = null;
        awayLine.value = null;
        const state = String(p.status);
        if (["complete", "cancelled", "error"].includes(state)) {
          // Terminal events must change the message, not just activeRunId:
          // syncActiveRun() derives the latter from streaming messages. Older
          // timeout/error events omit message_id, so reconcile by run_id too.
          // Never let a delayed terminal for another run stop the current one.
          const runId = typeof p.run_id === "string" ? p.run_id : undefined;
          const reason = typeof p.error === "string" ? p.error : "";
          let matched = false;
          for (const message of messages.value) {
            if (message.role !== "assistant" || message.status !== "streaming") continue;
            if (message.id === p.message_id || (runId && message.run_id === runId)) {
              message.status = state;
              // The row's own stamp, so a failed turn reads the same live and
              // after a reload (P-57).
              const stamped = p.created_at as string | undefined;
              if (stamped) message.at = stamped;
              matched = true;
              // Measured 2026-10-19 on the packaged build: a provider timeout leaves
              // the assistant row EMPTY with status error, and rendering only the
              // status word made the failure indistinguishable from being ignored.
              // The reason is the shell's sentence, keyed by Core's identifier.
              if (state === "error") message.errorText = describeRunError(reason);
            }
          }
          // An error terminal that matched no bubble (older events omit message_id
          // AND the ack may have been dropped) must still not be silent.
          if (state === "error" && !matched && !startupBlocked.value) {
            error.value = describeRunError(reason);
          }
          syncActiveRun();
        }
      }
    } else if (reply.type === "diary.state" && !reply.reply_to) {
      // Core wrote today's page (the heartbeat's diary writer broadcast it):
      // re-read both halves from the authoritative commands rather than
      // trusting the event body, so the card shows what Core actually holds.
      void refreshDiary();
    } else if (reply.type === "agreement.state" && !reply.reply_to) {
      // Someone else added or replaced an agreement: re-read the list.
      void refreshAgreements();
    } else if (reply.type === "goal.state" && !reply.reply_to) {
      // Core pushes the goal it just changed. ONLY the broadcast counts: the
      // reply to our own goal.list carries the same event type, and reacting to
      // it would make every list read trigger another one (measured: a request
      // storm that never settled). Re-read the lists instead of patching them
      // locally: a locally-patched list would claim a state Core does not hold.
      if (p.goal || p.goals) void refreshGoals();
    } else if (reply.type === "goal.explain" && !reply.reply_to) {
      goalExplanation.value = (p.explanation as GoalExplanation | undefined) ?? null;
    } else if (reply.type === "tool.approval_required") {
      const id = p.operation_id as string;
      if (id && !pendingApprovals.value.some((item) => item.operation_id === id)) {
        pendingApprovals.value.push({ operation_id: id, name: String(p.name), args: p.args as Record<string, unknown>,
          expires_in_s: typeof p.expires_in_s === "number" ? p.expires_in_s : null, received_at: Date.now() });
      }
    } else if (reply.type === "tool.result") {
      pendingApprovals.value = pendingApprovals.value.filter((item) => item.operation_id !== p.operation_id);
      lastToolResult.value = p;
    } else if (reply.type === "shell.open_url") lastOpenUrl.value = (p.url as string) || null;
    else if (reply.type === "model.profiles_state") profiles.value = (p.profiles as Array<Record<string, unknown>>) || [];
    else if (reply.type === "project.step.state") {
      // Terminal step broadcast (heartbeat or another window's manual step).
      // Merging the live event and the query answer is safe: same shape, and
      // absorbStep dedupes by step id.
      absorbStep((p.step as StepEvent) ?? null);
    } else if (reply.type === "initiative.surface") {
      // Heartbeat push (B5): a candidate exists that nobody has seen yet.
      // Arbitrate only the newcomers — re-judging the ones already on screen
      // would read their cooldown back as "held". This type is never a
      // command reply, so no reply_to check is needed.
      const incoming = (p.candidates as InitiativeCandidate[] | undefined) ?? [];
      const fresh = incoming.filter((c) => !initiativeVerdicts.value[c.candidate_id]);
      if (fresh.length) {
        initiativeCandidates.value = [...fresh, ...initiativeCandidates.value].slice(0, INITIATIVE_CANDIDATES_MAX);
        void arbitrateInitiatives(fresh);
      }
    } else if ((reply.type === "culture.state" || reply.type === "culture.updated") && !reply.reply_to) {
      // A meme was declared or taken back -- in another window, or by a turn
      // of Core's own. ONLY the broadcast counts: the reply to our own
      // culture.meme.list carries the same type, and reacting to it would
      // make every list read trigger another one (the goal.state branch
      // above already carries that guard, for the same reason).
      void refreshCultureMemes();
    } else if (reply.type === "temporal.state" && !reply.reply_to) {
      // A landmark was recorded (here or in another window), or a ritual
      // moved. Re-read both from Core -- the cards must not keep showing
      // a stale one. ONLY the broadcast counts: our own list reply carries
      // the same type, and reacting to it would make every read trigger
      // another one (the goal.state branch above says why).
      void refreshLandmarks();
      void refreshRituals();
    } else if (reply.type === "inner.state" && !reply.reply_to) {
      // Another window changed her private space (she let something out, or
      // took it back). Re-read it -- the card must not keep showing a state
      // that is no longer true. The payload carries the two LISTS, never the
      // text of a thought: the text only leaves through the gate. ONLY the
      // broadcast counts (same reason as the goal.state branch above).
      void refreshInnerThoughts();
    } else if (reply.type === "voice.audio") {
      // Core streamed one sentence of her reply (R1). Frames are ordered by Core's
      // serial synthesizer, so appending is enough -- the player keeps its own
      // generation token, and a barge-in drops the whole queue.
      if (!isVoiceOwner() || voiceMuted.value) return;
      const audio = typeof p.audio_base64 === "string" ? p.audio_base64 : "";
      if (!audio) return;
      const runId = typeof p.run_id === "string" ? p.run_id : "";
      const messageId = typeof p.message_id === "string" ? p.message_id : "";
      // A superseded turn's leftover frames must not open the queue again: once a
      // newer run has announced itself, only its frames are accepted.
      if (audioRunId && runId && runId !== audioRunId) return;
      if (messageId) spoken.add(messageId);
      if (runId !== audioRunId) {
        audioRunId = runId;
        queueToken = {};
        lastSpokenRunId = runId || null;
        clearUtterances();
      }
      const rate = typeof p.sample_rate === "number" ? p.sample_rate : 24000;
      void appendUtterance(audio, rate);
    } else if (reply.type === "voice.state" && !reply.reply_to && (p as Record<string, unknown>).omni) {
      // Realtime session events: audio frames, transcripts, VAD, usage, errors.
      // Every one of them is a broadcast; the handler decides what to do with it.
      for (const handler of omniHandlers) handler(p as Record<string, unknown>);
    } else if (reply.type === "emotion.updated" && !reply.reply_to) {
      // P-317: her mood moved, so her face should follow it. Core owns the
      // mapping (`presentation_from_mood`) and answers it from
      // `presentation.get`; this only asks again. Measured 2026-10-28: nothing
      // in production ever asked -- the face stayed "neutral" for the life of
      // the app while the mood changed every turn.
      //
      // A request, not a local guess: the shell must never derive emotion
      // itself (memory/emotion/relationship belong to Core). Asking also keeps
      // "the person pinned an emotion" the one rule, on the side that owns it.
      void request("presentation.get");
      void request("emotion.get");
    } else if (reply.type === "life.snapshot_changed") {
      // §A3: pushed only on change; never a command reply.
      lifeSnapshot.value = p as typeof lifeSnapshot.value;
    } else if (reply.type === "error" && !reply.reply_to) {
      // An unsolicited error lands in the app-level banner, which is the most visible
      // surface in the shell -- so it goes through the same code -> Chinese mapping
      // rather than showing Core's English diagnosis on its own.
      //
      // W1/W2: except in the sealed window. There, a broadcast `unavailable` is Core
      // saying "not assembled yet, waiting for the unlock" -- the unlock screen carries
      // that message, and a second red banner would contradict it.
      if (!startupBlocked.value) error.value = describeCoreError(p.code, p.message);
    }
  }

  async function refresh() {
    if (!isTauri() || disposed || refreshing) return;
    refreshing = true;
    try {
      status.value = await invoke<CoreStatus>("core_status");
      if (disposed) return;
      const ready = status.value.ready;
      if (status.value.phase !== "ready" || !ready) return;
      const address = `ws://${ready.host}:${ready.port}/ws`;
      if (endpoint !== address) { socket?.close(); socket = null; endpoint = address; }
      if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)) return;
      const connection = new WebSocket(address);
      socket = connection;
      wsState.value = "connecting";
      connection.onopen = () => connection.send(JSON.stringify({ v: 1, revision: 0, type: "auth", payload: { token: ready.token } }));
      connection.onmessage = (event) => {
        if (socket !== connection || disposed) return;
        try {
          const reply = JSON.parse(event.data) as Reply;
          if (reply.type === "hello.ack") {
            wsState.value = "authed"; error.value = ""; pendingApprovals.value = [];
            void request("onboarding.status");
            // The memes live in Core's store; the first read happens here, so
            // the card is not empty until something else happens.
            void refreshCultureMemes();
            // The same for the moments we went through together: they are
            // already in Core's store, so read them once the link is up.
            void refreshLandmarks();
            void refreshRituals();
            void request("presentation.get");
            void request("emotion.get");
            void request("core.snapshot", conversationId.value ? { conversation_id: conversationId.value } : {});
            void refreshVault();
            void refreshGoals();
            void refreshHerFocus();
            // Her private space, read once per connection: a thought she let
            // out in an earlier session is still hers to be told.
            void refreshInnerThoughts();
            // Her diary: one page per day, written by the heartbeat. Read it
            // once per connection; the event keeps it current afterwards.
            void refreshDiary();
            // The ack carries boot_id + event_seq (R7): the reconnect contract's
            // detection half. The query half is refreshRecentSteps.
            reconcileSteps(reply.payload as { boot_id?: string; event_seq?: number });
            void invoke<Health>("core_health").then((value) => { health.value = value; }).catch(() => {});
          } else apply(reply);
        } catch { error.value = "无法读取早空的回应"; }
      };
      connection.onerror = () => { if (socket === connection) wsState.value = "error"; };
      connection.onclose = () => {
        if (socket !== connection) return;
        socket = null; wsState.value = "idle"; activeRunId.value = null;
      };
    } catch (e) { error.value = describeTechnicalFailure("读取 Core 状态失败", e); }
    finally { refreshing = false; }
  }

  async function sendChat(text: string) {
    if (!text.trim() || !authed.value || sending.value) return false;
    sending.value = true; error.value = "";
    stopSpeaking(); // a new turn means she stops talking over you
    try {
      await send("conversation.send", { conversation_id: conversationId.value, text: text.trim() });
      return true;
    } catch (e) { error.value = String(e); return false; }
    finally { sending.value = false; }
  }
  const cancel = () => {
    // Barge-in (11.7): stopping a run also stops her voice immediately —
    // both the playing segment and everything still queued.
    stopSpeaking();
    return activeRunId.value ? request("conversation.cancel", { run_id: activeRunId.value }) : Promise.resolve(null);
  };
  const history = () => request("core.snapshot", conversationId.value ? { conversation_id: conversationId.value } : {});

  // --- 11.7: chained voice — push-to-talk and the utterance queue ---

  const recording = ref(false);
  const transcribing = ref(false);
  let mediaStream: MediaStream | null = null;
  let mediaRecorder: MediaRecorder | null = null;
  let recordedChunks: BlobPart[] = [];
  let recordedMime = "audio/webm";
  // 免按键模式下麦克风是长开的：录音器借用那一条流，收尾时不能把它关掉。
  let mediaStreamOwned = true;

  async function startTalk(providedStream?: MediaStream): Promise<boolean> {
    if (recording.value || transcribing.value || !authed.value) return false;
    try {
      mediaStream = providedStream ?? await navigator.mediaDevices.getUserMedia({ audio: true });
      mediaStreamOwned = providedStream === undefined;
      recordedChunks = [];
      mediaRecorder = new MediaRecorder(mediaStream);
      mediaRecorder.ondataavailable = (event) => {
        if (event.data.size > 0) recordedChunks.push(event.data);
      };
      mediaRecorder.start(200);
      recordedMime = mediaRecorder.mimeType || "audio/webm";
      recording.value = true;
      return true;
    } catch (e) {
      error.value = describeTechnicalFailure("无法开始录音", e);
      mediaStream?.getTracks().forEach((track) => track.stop());
      mediaStream = null;
      return false;
    }
  }

  /** Stop recording, transcribe through Core, and send the same turn. */
  async function stopTalkAndSend(): Promise<boolean> {
    if (!recording.value || !mediaRecorder) return false;
    // Capture the recorder first: the field is cleared below, and the Promise
    // executor runs later -- reading the field again there is what forced the
    // non-null assertions this replaced.
    const recorder = mediaRecorder;
    const clip = await new Promise<Blob>((resolve) => {
      recorder.onstop = () => resolve(new Blob(recordedChunks, { type: recordedMime }));
      recorder.stop();
    });
    // 只关自己打开的那条流：免按键时这条是长开的监听流，关掉它整段免按键就哑了。
    if (mediaStreamOwned) mediaStream?.getTracks().forEach((track) => track.stop());
    mediaStream = null;
    mediaStreamOwned = true;
    mediaRecorder = null;
    recording.value = false;
    if (clip.size === 0) return false;
    transcribing.value = true;
    error.value = "";
    try {
      const audio = new Uint8Array(await clip.arrayBuffer());
      let binary = "";
      for (let i = 0; i < audio.length; i++) binary += String.fromCharCode(audio[i]);
      const reply = await send(
        "voice.transcribe",
        { audio_base64: btoa(binary), mime_type: recordedMime },
        ["voice.state"],
      );
      const payload = reply.payload as Record<string, unknown>;
      if (!payload.ok) {
        error.value = describeTechnicalFailure("语音识别失败", payload.error);
        return false;
      }
      const transcript = payloadText(payload.transcript).trim();
      if (!transcript) return false;
      return await sendChat(transcript);
    } catch (e) {
      error.value = String(e);
      return false;
    } finally {
      transcribing.value = false;
    }
  }

  function cancelTalk(): void {
    if (mediaRecorder && recording.value) {
      try { mediaRecorder.stop(); } catch { /* already stopped */ }
    }
    mediaStream?.getTracks().forEach((track) => track.stop());
    mediaStream = null;
    mediaRecorder = null;
    recording.value = false;
    transcribing.value = false;
  }


  // --- R2b: 免按键（本地断句，自动一轮） ---
  //
  // 麦克风长开，本地把电平判成「一句开始 / 一句结束」，结束就自动停录、转写、
  // 当成一次普通文本回合发出去。录音与转写复用 startTalk/stopTalkAndSend，
  // 所以按键与免按键走的是同一条链路，不会出现只有一条路被修过的情况。
  const handsFree = ref(localStorage.getItem("sora.voice.handsFree") === "1");
  let vadStream: MediaStream | null = null;
  let vadCtx: AudioContext | null = null;
  let vadNode: ScriptProcessorNode | null = null;
  let vadGate: VadGate | null = null;

  function stopHandsFree(flush = false): void {
    const gate = vadGate;
    const stream = vadStream;
    const ctx = vadCtx;
    const node = vadNode;
    vadGate = null;
    vadStream = null;
    vadCtx = null;
    vadNode = null;
    node?.disconnect();
    const teardown = () => {
      stream?.getTracks().forEach((track) => track.stop());
      void ctx?.close().catch(() => {});
    };
    // 用户亲手关掉时，先把还没闭合的那一句交出去再关设备；进程退出或出错
    // 时没有收尾的必要，直接关。
    if (flush && gate?.finish() === "speech_stopped" && recording.value) {
      void stopTalkAndSend().finally(teardown);
      return;
    }
    teardown();
  }

  async function startHandsFree(): Promise<boolean> {
    if (vadCtx) return true;
    if (!authed.value || !asrReady.value) return false;
    try {
      vadStream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      vadCtx = new AudioContext();
      const source = vadCtx.createMediaStreamSource(vadStream);
      vadNode = vadCtx.createScriptProcessor(1024, 1, 1);
      vadGate = new VadGate();
      vadNode.onaudioprocess = (event) => {
        const gate = vadGate;
        const stream = vadStream;
        if (!gate || !stream) return;
        const edge = gate.update(computeRms(event.inputBuffer.getChannelData(0)), isSpeaking());
        if (edge === "speech_started") {
          if (!recording.value && !transcribing.value) void startTalk(stream);
        } else if (edge === "speech_stopped") {
          if (recording.value) void stopTalkAndSend();
        }
      };
      // ScriptProcessor 只有接上 destination 才会跑；静音增益节点让它跑起来又不回声。
      const mute = vadCtx.createGain();
      mute.gain.value = 0;
      source.connect(vadNode);
      vadNode.connect(mute);
      mute.connect(vadCtx.destination);
      return true;
    } catch (e) {
      error.value = describeTechnicalFailure("无法打开麦克风", e);
      stopHandsFree();
      return false;
    }
  }

  async function setHandsFree(on: boolean): Promise<void> {
    if (!on) {
      handsFree.value = false;
      localStorage.setItem("sora.voice.handsFree", "0");
      stopHandsFree(true);
      return;
    }
    // 没配识别就明说，不要把开关留在「开」的假状态上：那会让人以为她在听。
    if (!asrReady.value) {
      handsFree.value = false;
      localStorage.setItem("sora.voice.handsFree", "0");
      error.value = "还没有配置语音识别，免按键用不了。";
      return;
    }
    handsFree.value = true;
    localStorage.setItem("sora.voice.handsFree", "1");
    await startHandsFree();
  }

  /**
   * One utterance queue per assistant message: clear then play in order.
   * Bubbles of the same run pass append=true so the queue keeps going (it is
   * her voice mid-thought, not a new message).
   * Barge-in generation cancel (11.7): playback checks `queueToken` between
   * segments, so stopSpeaking()/a newer queue makes leftover segments stop
   * before they start; the segments themselves are already synthesized
   * (MiMo has no streaming interface), so nothing network-side is aborted —
   * this is the documented boundary, not an omission.
   */
  async function speakUtteranceQueue(
    text: string,
    utteranceId: string,
    append = false,
  ): Promise<void> {
    const myToken = queueToken;
    const startGeneration = getPlaybackGeneration();
    try {
      const reply = await send(
        "voice.speak",
        { text, utterance_id: utteranceId, queue: true },
        ["voice.state"],
      );
      const payload = reply.payload as Record<string, unknown>;
      const segments = (payload.segments as Array<Record<string, unknown>>) ?? [];
      if (!segments.length) return;
      // A newer queue supersedes this one (a fresh turn began mid-synthesis);
      // a stop/mute during synthesis bumps the playback generation, so the
      // late response is dropped here as well (P2, §17.2).
      if (myToken !== queueToken || startGeneration !== getPlaybackGeneration()) return;
      if (!append) clearUtterances();
      // clearUtterances 自身递增 generation；队列从这一刻重新计数。
      const myGeneration = getPlaybackGeneration();
      for (const segment of segments) {
        if (myToken !== queueToken || myGeneration !== getPlaybackGeneration()) return;
        if (typeof segment.audio_base64 !== "string") continue;
        await appendUtterance(
          segment.audio_base64,
          typeof segment.sample_rate === "number" ? segment.sample_rate : 24000,
        );
      }
    } catch { /* voice is best-effort; it must never break the chat flow */ }
  }

  async function restart() {
    socket?.close(); socket = null; wsState.value = "idle";
    try { await invoke("core_restart"); await refresh(); } catch (e) { error.value = describeTechnicalFailure("重启 Core 失败", e); }
  }
  // C4/H5: the skills she has learned, and the two things a person can decide
  // about one. `status` and `can_claim` are Core's two separate gates and the
  // panel must not collapse them: a skill can be enabled and still not
  // claimable, which reads as "她学会了这套做法，但还没证明能做". Core owns both
  // verdicts (capabilities come from the registry, never from this surface);
  // this mirrors them.
  //
  // `confidence === null` means "never measured", which is NOT the same as 0
  // and must not be rendered as a score.
  const skills = ref<SkillCapability[]>([]);
  const skillsError = ref("");

  async function refreshSkills() {
    try {
      const reply = await send("skill.list", {}, ["skill.state"]);
      skills.value = (reply.payload.capabilities as SkillCapability[]) ?? [];
      skillsError.value = "";
    } catch (e) { skillsError.value = String(e); }
  }

  // Core answers every one of these with a fresh `skill.state`, so the list is
  // re-read from Core rather than patched locally -- one fact source, and a
  // no-op (`applied: false`) stays visible instead of looking like success.
  async function setSkillEnabled(skillId: string, enabled: boolean) {
    const reply = await send(
      enabled ? "skill.enable" : "skill.disable",
      { skill_id: skillId },
      ["skill.state"],
    );
    skills.value = (reply.payload.capabilities as SkillCapability[]) ?? [];
    return reply.payload;
  }

  async function deleteSkill(skillId: string) {
    const reply = await send("skill.delete", { skill_id: skillId }, ["skill.state"]);
    skills.value = (reply.payload.capabilities as SkillCapability[]) ?? [];
    return reply.payload;
  }

  // "Why can't she do this?" -- on demand, not on every refresh.
  //
  // Deliberately NOT cached into the skills list: the answer is composed from
  // the ledger at the moment of asking (trials, streaks and status all move),
  // and a stale explanation is exactly the wrong thing to show next to a live
  // verdict. It is keyed by skill id so two open rows don't overwrite each other.
  const skillLimits = ref<Record<string, SkillLimit | undefined>>({});
  const skillLimitError = ref("");

  async function explainSkill(skillId: string) {
    try {
      const reply = await send("skill.explain", { skill_id: skillId }, ["skill.limit"]);
      const limit = reply.payload as unknown as SkillLimit;
      skillLimits.value = { ...skillLimits.value, [skillId]: limit };
      skillLimitError.value = "";
      return limit;
    } catch (e) {
      skillLimitError.value = String(e);
      return null;
    }
  }

  // "What does the record actually show?" -- the numbers behind `skill.explain`.
  //
  // Separate from the explanation on purpose: Core returns prose there and
  // counts here, and the panel shows both rather than parsing a sentence back
  // into numbers. Keyed by skill id like `skillLimits`, and not cached into the
  // list for the same reason -- trials move, and stale counts next to a live
  // verdict are worse than no counts.
  const skillCompetence = ref<Record<string, SkillCompetence | undefined>>({});
  const skillCompetenceError = ref("");

  async function readSkillCompetence(skillId: string) {
    try {
      const reply = await send(
        "skill.competence",
        { skill_id: skillId },
        ["skill.competence.state"],
      );
      const competence = reply.payload as unknown as SkillCompetence;
      skillCompetence.value = { ...skillCompetence.value, [skillId]: competence };
      skillCompetenceError.value = "";
      return competence;
    } catch (e) {
      skillCompetenceError.value = String(e);
      return null;
    }
  }

  // setInterval calls its callback for its return value never; an async function
  // there is a promise nobody can await, and a rejection inside it would be an
  // unhandled rejection instead of the connection banner `refresh` already sets.
  // Screen presence (P-134): report whether THIS window is visible, once a
  // minute and on every visibility change. The observation is the window, not
  // the person -- no keys, no mouse, no screenshots -- and Core keeps only a
  // live stretch, never a record. Fail-soft: a missed heartbeat only means she
  // does not notice how long the screen has been on.
  async function reportPresence() {
    if (!authed.value) return;
    // 叠加层是抓取面，不是人面对的窗口：它不参与屏幕在场测量，否则同一段
    // 时间会被两扇窗各记一次（Core 的 store 只认 main/float，未知名字会被拒）。
    if (surface === "overlay") return;
    try { await request("presence.report", { window: surface, visible: document.visibilityState === "visible" }); }
    catch { /* presence is best-effort; it must never disturb a turn */ }
  }
  function onVisibility() { void reportPresence(); }
  // The first report cannot happen on mount: auth has not completed yet, so
  // `reportPresence` has nothing to send over. Report the moment the socket is
  // authenticated -- otherwise the first heartbeat waits a whole minute, and a
  // window opened for a short look would never register at all (P-137).
  watch(authed, (ok) => { if (ok) void reportPresence(); });
  onMounted(() => {
    void refresh();
    timer = window.setInterval(() => { void refresh(); }, 2500);
    void reportPresence();
    presenceTimer = window.setInterval(() => { void reportPresence(); }, 60_000);
    document.addEventListener("visibilitychange", onVisibility);
  });
  onUnmounted(() => {
    disposed = true;
    stopHandsFree();
    clearInterval(timer);
    clearInterval(presenceTimer);
    document.removeEventListener("visibilitychange", onVisibility);
    socket?.close();
    stopSpeaking();
  });
  return { status, webviewNotice, health, onboarding, presentation, moodWeather, wsState, error, messages, conversationId, activeRunId, typingLine, awayLine,
    sending, pendingApprovals, lastToolResult, lastOpenUrl, profiles, authed, needsWizard, connectionLabel,
    voiceMuted, voiceReady, ttsState, setVoiceMuted,
    vault, refreshVault, lockVault, unlockVault, startupBlocked, startupBlockReason,
    recording, transcribing, startTalk, stopTalkAndSend, cancelTalk, speakUtteranceQueue,
    handsFree, setHandsFree, asrReady,
    recentSteps, refreshRecentSteps,
    reflectionCandidates, refreshReflectionCandidates, promoteReflection, rejectReflection,
    onOmniEvent,
    userFacts, forgetUserFact, refreshUserFacts,
    historyExhausted, loadingOlder, loadOlder, loadAround,
    focusMessageId, jumpToMessage, clearFocusMessage, startNewConversation,
    conversations, conversationsMore, refreshConversations, switchConversation,
    curiosities, curiosityTotal, curiosityError, refreshCuriosities, decideCuriosity,
    curiosityDecided, curiosityDecidedTotal,
  addCuriosity,
    curiositySweepAt, curiositySweepAdded,
    innerThoughts, sharedThoughts, innerError, refreshInnerThoughts, shareThought, hideThought,
    readAsset,
    diaryEntries, diaryToday, diaryError, refreshDiary,
    innerSpaceEnabled, setInnerSpace, forgetThought, cultureMemes, retireMeme, refreshCultureMemes,
    landmarks, landmarkError, refreshLandmarks, addLandmark, removeLandmark,
    rituals, ritualError, refreshRituals, addRitual,
    confirmRitual, skipRitual, pauseRitual, resumeRitual, updateRitual,
    skills, skillsError, refreshSkills, setSkillEnabled, deleteSkill,
    skillLimits, skillLimitError, explainSkill,
    skillCompetence, skillCompetenceError, readSkillCompetence,
    initiativeCandidates, initiativeDecided, initiativeSilence, initiativeVerdicts, initiativeBusy, initiativeError, allowedInitiatives,
    initiativeMode, initiativeWould, setInitiativeMode,
    lifeSnapshot,
    goals, goalProposals, goalsCompleted, goalsAbandoned, goalExplanation, goalExplained, goalBusy, goalError, refreshGoals, acceptGoal, explainGoal,
    abandonGoal, createGoal, completeGoal, pauseGoal, goalOwnerFilter, setGoalOwnerFilter,
    herGoals, herNextSteps, herQuestions, herImpulses, refreshHerFocus,
    agreements, agreementBusy, agreementError, refreshAgreements, addAgreement, supersedeAgreement,
    refreshInitiatives, decideInitiative,
    send, request, sendChat, cancel, history, restart,
    approve: (id: string) => send("tool.approve", { operation_id: id }, ["tool.result"]),
    reject: (id: string) => send("tool.reject", { operation_id: id }, ["tool.result"]) };
}
