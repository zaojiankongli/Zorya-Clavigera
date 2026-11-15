<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { describeTechnicalFailure, errorSentence } from "../lib/userFacingError";

export type SendFn = (
  type: string,
  payload?: Record<string, unknown>,
  expect?: string[],
) => Promise<{ type: string; payload: Record<string, unknown> }>;

export type ToolApprovalItem = {
  operation_id: string;
  name: string;
  args: Record<string, unknown>;
  expires_in_s: number | null;
  received_at: number;
};

const props = defineProps<{
  mode?: "memory" | "settings";
  send: SendFn;
  // P-171: the facts Core holds about the PERSON, and the forget action for them.
  userFacts?: Array<{ id: string; predicate: string; object: string; updated_at: string }>;
  forgetFact?: (assertionId: string) => Promise<void>;
  refreshFacts?: () => Promise<void>;
  // P-194: fetch the lines around a search hit (the chat store owns the read).
  // 第三个参数是命中所在的那段对话：管理端没有「当前对话」，只能由命中自己带着走。
  loadAround?: (
    seq: number,
    size?: number,
    conversationId?: string,
  ) => Promise<{ id: string; role: string; content: string; seq?: number }[]>;
  // P-196: take me to that line in the conversation.
  jumpToMessage?: (seq: number) => void;
  // P-203: 她想知道的事. The person can say "ask it" or "not now"; nobody else writes it.
  curiosities?: {
    id: string;
    text: string;
    source: string;
    created_at: string;
    origin?: string;
    // P-242: why the rule fired, in words -- decided in Core, printed here.
    origin_reason?: string | null;
  }[];
  curiosityTotal?: number;
  // P-207: the last sweep, or null when she has never looked.
  curiositySweepAt?: string | null;
  curiositySweepAdded?: number;
  // P-213: the questions already decided (asked / set aside), newest first.
  curiosityDecided?: { id: string; text: string; status: string; decided_at: string | null }[];
  curiosityDecidedTotal?: number;
  curiosityError?: string;
  refreshCuriosities?: () => Promise<void>;
  decideCuriosity?: (id: string, ask: boolean) => Promise<void>;
  // P-238: hand her a question of your own.
  addCuriosity?: (text: string) => Promise<void>;
  authed: boolean;
  pendingApprovals: ToolApprovalItem[];
  lastToolResult: Record<string, unknown> | null;
  lastOpenUrl: string | null;
  approve: (operationId: string) => Promise<unknown>;
  reject: (operationId: string) => Promise<unknown>;
  // 「最近一次工具结果」与「最近打开的链接」是连接内的观察：只有跑回合的那扇
  // 窗看得到。管理端拿不到就如实不显示；显示「还没有」是一句凭空的读数。
  showToolObservations?: boolean;
}>();

type DiagState = {
  core_version: string;
  db_ok: boolean;
  providers: Record<string, string>;
  model_profile: string | null;
  voice_profile: string;
  sqlite_vec: string | null;
  data_dir: string;
  uptime_ms: number;
  // Screen presence (P-145): null when Core has no store (sealed boot), so the
  // row can say "not measured" instead of "0 minutes".
  presence?: { windows: string[]; continuous_minutes: number } | null;
  // B3: the last few turns as Core's observation bus saw them. Optional because
  // an older Core does not send it, and a missing field must read as "not
  // measured" rather than as "no turns happened".
  turns?: {
    turns: {
      run_id: string;
      at_ms: number;
      outcome: string | null;
      stages: number;
      counters: Record<string, number>;
      // P0-1: sha256 of the stable prefix the turn sent; absent on an older
      // Core. A digest, so the page can compare turns without ever holding
      // the prompt text.
      prefix_digest?: string;
    }[];
    turns_seen: number;
    moments: Record<string, number>;
    window: number;
  } | null;
  // B4: content packs mounted from the packs directory. "0 packs" and
  // "3 packs, 1 refused" are different facts, and only the second explains
  // why a pack someone dropped in did nothing.
  packs?: {
    installed: { id: string; kind: string; name: string }[];
    refused: { directory: string; reasons: { code: string; detail: string }[] }[];
    unusable?: { id: string; reason: string }[];
  } | null;
  // B4 收口：请求的人格与生效的人格。fallback_reason 非空时用户必须能看到
  // 「装了人格但声音没变」的原因，而不是翻代码。
  persona?: { profile_id: string; fallback_reason: string | null } | null;
  // 健康看板（Super-agent 借题）：健康不占空间，只列非健康部件。
  health?: {
    failing: Record<string, { consecutive_failures: number; last_error: string | null }>;
    degraded: Record<string, { consecutive_failures: number; last_error: string | null }>;
    healthy: string[];
  } | null;
};

// The refusal codes are Core's; the phrasing is the page's. Core reports WHY in
// a closed vocabulary, the shell decides how to say it -- chinese copy belongs
// at the edge, not inside the validator.
const PACK_REFUSAL_TEXT: Record<string, string> = {
  resource_digest_mismatch: "文件被改过（哈希不符）",
  resource_missing: "清单里声明的文件不存在",
  resource_size_mismatch: "文件大小与清单不符",
  pack_carries_code: "包里带了可执行文件（内容包只能是数据）",
  id_directory_mismatch: "清单里的 id 与目录名不一致",
  api_version_unsupported: "这个包要求的版本本机读不了",
  kind_unknown: "未知的内容包类型",
  manifest_missing: "缺少 manifest.json",
  manifest_unreadable: "manifest.json 读不出来",
  resource_path_escapes: "清单指向了包外的文件",
  resource_duplicate: "同一文件被声明了两次",
  resource_digest_malformed: "清单里的哈希格式不对",
  resource_bytes_invalid: "清单里的字节数不合法",
  directory_id_invalid: "目录名不是合法的包 id",
  pack_escapes_packs_root: "包指向了 packs 目录之外",
  id_invalid: "清单里的 id 不合法",
  manifest_not_an_object: "manifest.json 不是一个对象",
  resource_not_an_object: "资源条目不是一个对象",
  resource_unreadable: "资源文件读不出来",
  resources_not_a_list: "清单里的 resources 不是数组",
};

// field_{key}_missing / field_{key}_empty / field_{key}_not_strings 是验证器
// 按清单字段名动态生成的码：字段名编码在码里，翻译时要把它带回文案，否则
// 「entry 缺了」和「name 缺了」在页面上是同一句话，用户不知道该改哪里。
const FIELD_REFUSAL_TEXT: Record<string, (key: string) => string> = {
  missing: (key) => `清单缺少必需字段「${key}」`,
  empty: (key) => `清单里的字段「${key}」为空`,
  not_strings: (key) => `清单里的字段「${key}」必须是字符串数组`,
};

const refusalText = (code: string): string => {
  const exact = PACK_REFUSAL_TEXT[code];
  if (exact) return exact;
  const field = /^field_(.+)_(missing|empty|not_strings)$/.exec(code);
  if (field) return FIELD_REFUSAL_TEXT[field[2]]?.(field[1]) ?? code;
  return code;
};

// 健康看板（Super-agent 借题）：只把非健康部件变成文字，健康部件不占空间。
const healthIssues = (health: DiagState["health"]) => {
  if (!health) return [];
  const rows: { part: string; state: string; failures: number; error: string | null }[] = [];
  for (const [part, row] of Object.entries(health.failing ?? {})) {
    rows.push({ part, state: "故障", failures: row.consecutive_failures, error: row.last_error });
  }
  for (const [part, row] of Object.entries(health.degraded ?? {})) {
    rows.push({ part, state: "不稳", failures: row.consecutive_failures, error: row.last_error });
  }
  return rows;
};

const packsLine = (packs: DiagState["packs"]): string => {
  if (packs === null || packs === undefined) return "还没读到";
  // 缺字段按「没有」处理：与本页其它诊断行同一纪律，异常回包不许打白整页。
  const installed = packs.installed ?? [];
  const refused = packs.refused ?? [];
  const unusable = packs.unusable ?? [];
  // 用户放了包但转换失败时不能报「没有内容包」：那不是「没读到」也不是
  // 「读到零」，而是读到了却用不了，下面专门有一行列出原因。
  if (installed.length === 0 && refused.length === 0 && unusable.length === 0) {
    return "没有内容包（把包放进数据目录的 packs/ 下即可）";
  }
  const parts = [`已装入 ${installed.length} 个`];
  if (refused.length) parts.push(`拒收 ${refused.length} 个`);
  if (unusable.length) parts.push(`不可用 ${unusable.length} 个`);
  return parts.join(" · ");
};

// One finished turn as one short line. Deliberately not a table: the window is
// the last few turns, and the question it answers is "did they finish?", not
// "chart them".
// P0-1 runtime evidence: the stable prefix must be byte-identical across turns of
// one conversation, or every provider-cached token is re-billed. CI proves the
// assembly function is pure; this is the LIVE reading. "还没读到" / "只有一回合，
// 无法比较" / "N 个回合，前缀一致" / "前缀变了" are four different facts.
const prefixLine = (turns: NonNullable<DiagState["turns"]>["turns"]): string => {
  const digests = turns
    .map((turn) => turn.prefix_digest)
    .filter((digest): digest is string => Boolean(digest));
  if (digests.length === 0) return "这些回合没有记录前缀";
  const unique = new Set(digests);
  if (unique.size > 1) {
    // 只陈述观测到的事实：这个窗口是跨会话的环形缓冲，前缀不同也可能只是
    // 两条不同会话的回合，归因（称呼修正等）属于猜测。
    return `窗口内有 ${unique.size} 种前缀——其中至少一次前缀变化，缓存需重建`;
  }
  if (digests.length === 1) return "只有 1 个回合记录了前缀，还不能比较";
  return `最近 ${digests.length} 个回合前缀一致（sha256 相同）`;
};
const turnLine = (turn: NonNullable<DiagState["turns"]>["turns"][number]): string => {
  const outcome = turn.outcome ?? "unknown";
  const counters = Object.entries(turn.counters ?? {})
    .filter(([key]) => key !== "stages")
    .map(([key, value]) => `${key}=${value}`)
    .join(" ");
  return `${outcome} · ${turn.stages} 阶段${counters ? " · " + counters : ""}`;
};

// The windows Core is holding a live stretch for, named the way the person sees
// them. A window Core has never heard of is shown verbatim -- the surface does
// not invent a name for it.
// "not measured" and "measured zero" are different facts, and conflating them
// is how a diagnostic page lies. A Core that never sent `turns` says so.
const turnSummaryLine = (turns: DiagState["turns"]): string => {
  if (turns === null || turns === undefined) return "还没读到";
  if (turns.turns_seen === 0) return `窗口内 0 个回合（保留最近 ${turns.window} 个）`;
  const moments = Object.entries(turns.moments ?? {})
    .map(([name, count]) => `${name}=${count}`)
    .join("，");
  return `${turns.turns_seen} 个回合（窗口）${moments ? " · 自启动累计 " + moments : ""}`;
};

const presenceLine = (presence: DiagState["presence"]): string => {
  if (!presence) return "还没读到";
  const windows = presence.windows.length
    ? presence.windows.map((w) => (w === "main" ? "主窗" : w === "float" ? "浮窗" : w)).join("、")
    : "没有窗口在报";
  return `连续可见 ${presence.continuous_minutes} 分钟（${windows}）`;
};

// P-149: her model of the world had no surface at all. `world.interest.list`
// and `world.claim.list` were reachable over IPC and nothing called them, so the
// topics she is curious about and the claims she holds about the world could not
// be read, let alone corrected. This is the memory view because both answer
// "what does she think she knows".
type WorldInterest = { interest_id: string; topic: string; status: string };
type WorldClaim = {
  claim_id: string;
  claim: string;
  source_kind: string;
  confidence: number;
  valid_until: string | null;
};

// Where a claim came from, in words. Core's vocabulary is closed; an unknown
// kind is shown verbatim rather than guessed at.
const SOURCE_LABELS: Record<string, string> = {
  user: "你告诉她的",
  system: "系统给的",
  inferred: "她自己推断的",
};
const sourceLabel = (kind: string) => SOURCE_LABELS[kind] ?? kind;
const claimConfidence = (claim: WorldClaim) => `${Math.round(claim.confidence * 100)}%`;
const claimExpiry = (claim: WorldClaim) =>
  claim.valid_until ? `到 ${claim.valid_until.replace("T", " ").slice(0, 16)} 为止` : "";

// P-153: her identity evolves in versions (11.9: append-only, drift-linked), and
// the shell had no surface for it at all -- identity.history / identity.revert
// were reachable over IPC and called by nobody, so a person could neither see how
// she came to think of herself nor step back to an earlier version.
type IdentityVersionRow = {
  version_id: string;
  stance: string;
  version: number;
  note: string | null;
  created_at: string;
  drift_id: string | null;
  drift_severity: number | null;
};

// 11.9 also exposes a version COMPARISON (token diff + drift linkage). It had no
// surface either. Overlap is deliberately NOT rendered as a percentage: it is a
// similarity of wording, and a number next to her identity is exactly the score
// this project refuses to put on her. The words that appeared/disappeared are
// shown instead -- they are the fact, and a person can judge them.
type IdentityComparison = {
  from_version: number;
  to_version: number;
  added_tokens: string[];
  removed_tokens: string[];
  token_overlap: number;
  drift_recorded: boolean;
  drift_severity: number | null;
};

type CapacityStorage = {
  sqlite_bytes: number;
  wal_bytes: number;
  objects_bytes: number;
  resources_bytes: number;
  cache_bytes: number;
  logs_bytes: number;
  backups_bytes: number;
  staging_bytes: number;
  total_bytes: number;
};

type CapacityGrowth = {
  window_days: number;
  measured_from: string;
  measured_to: string;
  days_measured: number;
  daily_events_low: number;
  daily_events_mid: number;
  daily_events_high: number;
  daily_rows_low: number;
  daily_rows_mid: number;
  daily_rows_high: number;
  daily_rows_mean: number;
  daily_events_mean: number;
  bytes_per_row: number;
  daily_bytes_low: number;
  daily_bytes_mid: number;
  daily_bytes_high: number;
  one_year_bytes_low: number;
  one_year_bytes_high: number;
  five_year_bytes_low: number;
  five_year_bytes_high: number;
  source_rows: number;
  derived_rows: number;
  derived_node_ratio: number;
  derived_ratio_first: number | null;
  derived_ratio_second: number | null;
  derived_ratio_growth: number | null;
  derived_events_first: number;
  derived_events_second: number;
  derived_shape: "flat" | "rising" | "unknown";
  asset_bytes: number;
  audio_bytes: number;
  image_bytes: number;
  saved_audio_minutes: number;
  not_measured: Record<string, string>;
};

type CapacityPreviewRow = {
  policy: string;
  table: string;
  mode: string;
  total_rows: number;
  max_rows: number;
  keep_days: number;
  would_remove: number;
  over_capacity: number;
  aged_out: number;
  cutoff: string | null;
};

type RetentionPolicy = {
  policy: string;
  max_rows: number;
  keep_days: number;
  enabled: boolean;
  mode: string | null;
  total_rows: number;
  would_remove: number;
  over_capacity: number;
  aged_out: number;
};

type CapacityState = {
  storage: CapacityStorage;
  growth: CapacityGrowth;
  retention_preview: CapacityPreviewRow[];
  table_rows: Array<{ table: string; rows: number }>;
  generated_at: string;
};

type BackupItem = {
  backup_id: string;
  created_at: string;
  core_version: string;
  database_hash: string;
  lineage?: Record<string, unknown> | null;
};

type LineageManifest = {
  lineage_id: string;
  instance_id: string;
  device_id: string;
  branch_id: string;
  writer_epoch: number;
  instance_state?: string;
  character_id?: string;
  history?: Array<Record<string, unknown>>;
};

type MemoryHit = {
  id: string;
  subject: string;
  predicate: string;
  object: string;
  display: string;
  confidence: number;
  created_at: string;
};

type MemoryExplanation = {
  sources: Array<{ id: string; content: string; occurred_at: string }>;
  previous_versions: Array<{ id: string; predicate: string; object: string; created_at: string }>;
  epistemic_kind: string;
};

const error = ref<string | null>(null);
const busy = ref(false);

const diag = ref<DiagState | null>(null);

const worldInterests = ref<WorldInterest[]>([]);
const worldClaims = ref<WorldClaim[]>([]);
const worldError = ref("");
const identityHistory = ref<IdentityVersionRow[]>([]);
const identityError = ref("");
const identityNotice = ref("");
const identityLoaded = ref(false);
// Two DIFFERENT states, and conflating them was a real bug (caught by the e2e):
// "this row is asking" must not read as "a revert is in flight", or the confirm
// click would bail out of its own guard before sending anything.
const confirmingVersion = ref<number | null>(null);
const revertingVersion = ref<number | null>(null);

async function loadIdentityHistory() {
  if (!props.authed) return;
  identityError.value = "";
  try {
    const reply = await props.send("identity.history", { limit: identityLimit.value }, ["identity.state"]);
    identityHistory.value = (reply.payload.history as IdentityVersionRow[] | undefined) ?? [];
    // P-218: Core answers from a limit+1 read, so this is a fact rather than "the list
    // looks full".
    identityMore.value = Boolean(reply.payload.more);
    identityLoaded.value = true;
  } catch (cause) {
    identityError.value = errorSentence(cause);
  }
}

// Two steps, and the copy says what revert actually does: it appends a new
// version that COPIES the old stance (11.9). Nothing is deleted, so the record
// stays auditable -- saying 回到 without that would imply history was undone.
async function revertIdentity(version: number) {
  if (!props.authed || revertingVersion.value !== null) return;
  confirmingVersion.value = null;
  revertingVersion.value = version;
  identityError.value = "";
  identityNotice.value = "";
  try {
    const reply = await props.send("identity.revert", { target_version: version }, ["identity.state"]);
    const made = (reply.payload as { reverted?: { version?: number } }).reverted?.version;
    identityNotice.value =
      "已按第 " + version + " 版的内容记下了新的一版" +
      (typeof made === "number" ? "（第 " + made + " 版）" : "") +
      "。旧的版本都还在。";
    await loadIdentityHistory();
  } catch (cause) {
    identityError.value = errorSentence(cause);
  } finally {
    revertingVersion.value = null;
  }
}

// The read is bounded (limit 20). A full window means "there may be older
// versions you are not seeing" -- saying it is the difference between a bounded
// list and a lie of omission.
const IDENTITY_WINDOW = 20;
// P-158: a full window used to be a dead end ("更早的版本没有列出来"). The read
// takes a limit, so the honest ability is "ask for more" -- one wider window, not
// pagination: a person reads their own history once, not page by page.
const IDENTITY_WINDOW_WIDE = 100;
const identityShowOlder = ref(false);
const identityLimit = computed(() => (identityShowOlder.value ? IDENTITY_WINDOW_WIDE : IDENTITY_WINDOW));
// P-171: "她记得的关于你" -- reading and correcting the user model. Deleting is
// two-step for the same reason everywhere else in this panel: it removes something
// she believed, and one stray click should not do that.
const factToForget = ref("");
// P-172: the same discipline as P-157/P-158 elsewhere in this shell -- a list that
// stops without saying so reads as the whole list. Core sends up to 200 facts and a
// settings page cannot show 200 rows, so show a page and SAY how many are left.
const FACT_PAGE = 3;
// P-174: re-enabled. P-172/P-173 believed this refresh broke the memory journey and
// kept it off; the real culprit was the JOURNEY counting a row label across the whole
// panel (it counted the facts section's copy of the same sentence, which is exactly
// what this section is for). With that count scoped to .memory-list the refresh is
// green -- measured, not assumed.
watch(
  () => props.mode,
  (mode) => {
    if (mode !== "settings") void props.refreshFacts?.();
    // P-203: questions are read when the panel opens, like the facts above.
    if (mode !== "settings") void props.refreshCuriosities?.();
  },
  { immediate: true },
);

// P-192: 「找一句以前说过的话」. The read is Core's (bounded LIKE over messages with the
// escape character handled there); the panel only presents the hits, and an empty
// answer is a sentence rather than a spinner.
const searchQuery = ref("");
const searchHits = ref<
  { id: string; role: string; snippet: string; created_at: string; seq?: number }[]
>([]);
const searchAsked = ref(false);
const searchBusy = ref(false);
const searchError = ref("");

async function runSearch() {
  const query = searchQuery.value.trim();
  searchError.value = "";
  if (!query) {
    searchError.value = "先写点要找回的话。";
    return;
  }
  searchBusy.value = true;
  try {
    const reply = await props.send("conversation.search", { query }, ["conversation.search_state"]);
    searchHits.value =
      (reply.payload.hits as
        | { id: string; role: string; snippet: string; created_at: string; seq?: number }[]
        | undefined) ?? [];
    searchAsked.value = true;
  } catch (cause) {
    searchError.value = errorSentence(cause);
  } finally {
    searchBusy.value = false;
  }
}

const hitWhen = (iso: string) => (iso || "").replace("T", " ").slice(5, 16);

// P-194: 「看上下文」-- the lines around a hit, fetched on demand. The window ENDS at the
// hit (Core's cursor is exclusive, so +1 includes it); the hit row is marked so the
// person can see which line they searched for.
const contextFor = ref<string>("");
const contextLines = ref<{ id: string; role: string; content: string; seq?: number }[]>([]);
const contextBusy = ref(false);
const contextError = ref("");

async function showContext(hit: { id: string; seq?: number; conversation_id?: string }) {
  contextFor.value = hit.id;
  contextError.value = "";
  contextLines.value = [];
  if (!props.loadAround) {
    contextError.value = "这个界面拿不到上下文。";
    return;
  }
  contextBusy.value = true;
  try {
    contextLines.value = (await props.loadAround(
      hit.seq ?? 0,
      undefined,
      hit.conversation_id,
    )) as { id: string; role: string; content: string; seq?: number }[];
  } catch (cause) {
    contextError.value = errorSentence(cause);
  } finally {
    contextBusy.value = false;
  }
}

const showAllFacts = ref(false);
const factsShown = computed(() =>
  showAllFacts.value ? (props.userFacts ?? []) : (props.userFacts ?? []).slice(0, FACT_PAGE),
);
const factsRemaining = computed(() =>
  Math.max(0, (props.userFacts?.length ?? 0) - FACT_PAGE),
);

// P-171: reuse memoryLabel rather than keeping a second predicate map here --
// tests/test_predicate_labels.py reads "const labels:" in this very component and
// went red the moment a partial map appeared (the scanner picked the new one up).
function factLabel(fact: { predicate: string; object: string }) {
  return memoryLabel(fact);
}

async function confirmForgetFact(factId: string) {
  if (factToForget.value !== factId) {
    factToForget.value = factId;
    return;
  }
  factToForget.value = "";
  await props.forgetFact?.(factId);
}

const identityMore = ref(false);

const identityCurrent = computed(() => identityHistory.value[0]?.version ?? 0);
const comparison = ref<IdentityComparison | null>(null);
const comparingVersion = ref<number | null>(null);

async function compareIdentity(version: number) {
  if (!props.authed || comparingVersion.value !== null) return;
  const current = identityCurrent.value;
  if (!current || current === version) return;
  comparingVersion.value = version;
  identityError.value = "";
  comparison.value = null;
  try {
    const reply = await props.send(
      "identity.compare",
      { from_version: version, to_version: current },
      ["identity.state"],
    );
    comparison.value = (reply.payload.comparison as IdentityComparison | undefined) ?? null;
  } catch (cause) {
    identityError.value = errorSentence(cause);
  } finally {
    comparingVersion.value = null;
  }
}

const tokenList = (tokens: string[]) =>
  tokens.length ? tokens.slice(0, 8).join("、") + (tokens.length > 8 ? " 等 " + tokens.length + " 个" : "") : "";


const identityStamp = (row: IdentityVersionRow) => row.created_at.replace("T", " ").slice(0, 16);


const worldLoaded = ref(false);

async function loadWorld() {
  if (!props.authed) return;
  worldError.value = "";
  try {
    const interests = await props.send("world.interest.list", {}, ["world.state"]);
    worldInterests.value = (interests.payload.interests as WorldInterest[] | undefined) ?? [];
    const claims = await props.send("world.claim.list", {}, ["world.state"]);
    worldClaims.value = (claims.payload.claims as WorldClaim[] | undefined) ?? [];
    worldLoaded.value = true;
  } catch (cause) {
    worldError.value = errorSentence(cause);
  }
}

// Loaded when the memory view is first shown, not at startup: these two reads
// are only useful on the page that displays them.
watch(
  () => props.mode,
  (mode) => {
    if (mode !== "memory") return;
    if (!worldLoaded.value && !worldError.value) void loadWorld();
    if (!identityLoaded.value && !identityError.value) void loadIdentityHistory();
  },
);
const capacity = ref<CapacityState | null>(null);
const retention = ref<RetentionPolicy[]>([]);
const backups = ref<BackupItem[]>([]);
const lastVerify = ref<Record<string, unknown> | null>(null);
const restoreConfirm = ref(false);
const restoreResult = ref<Record<string, unknown> | null>(null);
const lastInspect = ref<Record<string, unknown> | null>(null);
const lastInspectFor = ref<string | null>(null);
const lineage = ref<LineageManifest | null>(null);
const lineageDigest = ref<string | null>(null);
const forkReason = ref("");
const forkResult = ref<string | null>(null);
const migrationNote = ref("");
const migrationResult = ref<{
  package_dir: string;
  handoff_token: string;
} | null>(null);
const migrationCopied = ref(false);
const curiosityDraft = ref("");

async function submitCuriosity() {
  const text = curiosityDraft.value.trim();
  if (!text) return;
  await props.addCuriosity?.(text);
  // Clear only after the queue took it: a failed add must not eat the words.
  curiosityDraft.value = "";
}

const memoryQuery = ref("");
const memoryHits = ref<MemoryHit[]>([]);
// P-217: Core answers from a limit+1 read, so "there were more" is a fact. A capped search
// that says nothing is the one form of truncation a person hits without any warning.
const memoryMore = ref(false);
const memoryNotice = ref<string | null>(null);
const memoryDetails = ref<Record<string, MemoryExplanation | null>>({});
const forgetTarget = ref<string | null>(null);
const toolError = ref<string | null>(null);

const canOperate = computed(() => props.authed && !busy.value);

async function run(fn: () => Promise<void>) {
  busy.value = true;
  error.value = null;
  try {
    await fn();
  } catch (e) {
    error.value = errorSentence(e);
  } finally {
    busy.value = false;
  }
}

const loadDiag = () =>
  run(async () => {
    const msg = await props.send("diag.get", {}, ["diag.state"]);
    diag.value = msg.payload as unknown as DiagState;
  });

const loadCapacity = () =>
  run(async () => {
    const msg = await props.send("capacity.get", {}, ["capacity.state"]);
    capacity.value = msg.payload as unknown as CapacityState;
  });

const loadRetention = () =>
  run(async () => {
    const msg = await props.send("retention.get", {}, ["retention.state"]);
    retention.value = (msg.payload.policies as RetentionPolicy[] | undefined) ?? [];
  });

// Change one policy. The row it writes is the row the retention run reads,
// so the next run honours it (retention §10).
async function setRetention(policy: string, keepDays: number) {
  const msg = await props.send(
    "retention.set",
    { policy, keep_days: keepDays },
    ["retention.state"],
  );
  retention.value = (msg.payload.policies as RetentionPolicy[] | undefined) ?? [];
}

// The windows the spec names (retention §10), plus "no age rule".
function keepDayOptions(current: number): number[] {
  const base = [30, 90, 365, 0];
  return base.includes(current) ? base : [...base, current].sort((a, b) => a - b);
}

function keepDayLabel(days: number): string {
  if (days === 0) return "只按上限清";
  return `${days} 天`;
}

// Bytes the way a person reads them: the number is real, the unit is a
// convenience.
function fmtBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(unit === 0 ? 0 : 1)} ${units[unit]}`;
}

// Is the derived-node ratio holding? retention §15 asks whether the
// derived nodes ever grow FASTER than the events (that would be
// exponential). This is measured over the window, not simulated, so the
// numbers behind the verdict are shown with it.
function shapeText(growth: CapacityGrowth): string {
  if (growth.derived_shape === "unknown") {
    return "还看不出来（这段时间的事件太少）";
  }
  const first = (growth.derived_ratio_first ?? 0).toFixed(2);
  const second = (growth.derived_ratio_second ?? 0).toFixed(2);
  if (growth.derived_shape === "rising") {
    return `在涨（${first} → ${second}）：派生节点比事件长得快`;
  }
  return `没变（${first} → ${second}）：派生节点跟着事件一起长，不是指数级`;
}

// The forecast is a band, not a promise (retention §4: 预测不是承诺).
function forecastBand(
  growth: CapacityGrowth,
  key: "one_year" | "five_year",
): string {
  const low = key === "one_year" ? growth.one_year_bytes_low : growth.five_year_bytes_low;
  const high = key === "one_year" ? growth.one_year_bytes_high : growth.five_year_bytes_high;
  if (low === high) return fmtBytes(high);
  return `${fmtBytes(low)} ~ ${fmtBytes(high)}`;
}

const loadBackups = () =>
  run(async () => {
    const msg = await props.send("backup.list", {}, ["backup.state"]);
    backups.value = (msg.payload.backups as BackupItem[]) ?? [];
  });

const createBackup = () =>
  run(async () => {
    await props.send("backup.create", {}, ["backup.state"]);
    await loadBackups();
  });

function verifyBackup(bid: string) {
  return run(async () => {
    const msg = await props.send("backup.verify", { backup_id: bid }, ["backup.state"]);
    lastVerify.value = (msg.payload.verify as Record<string, unknown>) ?? null;
  });
}

// Reading a backup summary means the message payload is only partly known, so these
// narrow it once here instead of casting at every interpolation in the template.
type BackupCounts = { messages: number; events: number; episodes: number; assertions: number };
function backupCounts(row: Record<string, unknown>): BackupCounts {
  const raw = (row.counts ?? {}) as Partial<BackupCounts>;
  return { messages: raw.messages ?? 0, events: raw.events ?? 0, episodes: raw.episodes ?? 0, assertions: raw.assertions ?? 0 };
}
// P-294: backup.inspect also returns the backup's lineage identity, and that is the
// question a person asks before restoring: is this MY branch, or somebody else's /
// an older fork? Core has the rule already (continuity/lineage.py:compare_states);
// this reproduces the same three-way verdict from the two identity records rather
// than re-deriving state digests in the shell.
type BackupRelation = { verdict: string; detail: string; worry: boolean };
function backupRelation(row: Record<string, unknown>): BackupRelation | null {
  const id = row.lineage as Record<string, string> | undefined;
  const live = lineage.value;
  if (!id || !live) return null;
  if (!id.lineage_id || id.lineage_id !== live.lineage_id) {
    return { verdict: "别的实例", detail: "这个备份来自另一条 lineage，恢复等于把别人的历史搬进来", worry: true };
  }
  if (id.branch_id && id.branch_id !== live.branch_id) {
    return { verdict: "另一条分支", detail: "同 lineage、不同分支：恢复会让两条分支的历史混在一起", worry: true };
  }
  const epoch = Number(id.writer_epoch ?? 0);
  if (epoch && epoch !== live.writer_epoch) {
    return { verdict: "同分支、不同 epoch", detail: "同一分支但写入世代不同，恢复前确认它是你要的那份", worry: true };
  }
  return { verdict: "就是这条分支", detail: "lineage 与分支都对得上，epoch 也一致", worry: false };
}

function backupMigrations(row: Record<string, unknown>): number {
  return Array.isArray(row.migrations) ? row.migrations.length : 0;
}

// P-293: backup.inspect has been implemented in Core all along (it opens the backup
// db read-only and reports counts, migrations and lineage identity), but the shell
// never called it -- so a user could create a backup, VERIFY ITS HASH, and still have
// no way to see what was inside it. Verify answers "is it intact"; this answers
// "what would I get back", which is what a person asks before restoring.
function inspectBackup(bid: string) {
  return run(async () => {
    const msg = await props.send("backup.inspect", { backup_id: bid }, ["backup.state"]);
    lastInspect.value = (msg.payload.inspect as Record<string, unknown>) ?? null;
    lastInspectFor.value = bid;
    // The lineage verdict compares the backup against THIS instance, so the live
    // identity has to be in hand. Reading it here instead of telling the user to
    // press 读取身份 first: a summary that silently omits the one line you asked for
    // is the same shape as a check that measures nothing.
    if (!lineage.value) await loadLineage();
  });
}

function restoreBackup(bid: string) {
  return run(async () => {
    const msg = await props.send(
      "backup.restore",
      { backup_id: bid, confirm_overwrite: restoreConfirm.value },
      ["backup.state"],
    );
    restoreResult.value = (msg.payload.restore as Record<string, unknown>) ?? null;
  });
}

const loadLineage = () =>
  run(async () => {
    const msg = await props.send("lineage.get", {}, ["lineage.state"]);
    lineage.value = msg.payload.manifest as unknown as LineageManifest;
    lineageDigest.value = (msg.payload.state_digest as string) ?? null;
  });

const doFork = () =>
  run(async () => {
    const msg = await props.send(
      "lineage.fork",
      { reason: forkReason.value },
      ["lineage.state"],
    );
    lineage.value = msg.payload.manifest as unknown as LineageManifest;
    lineageDigest.value = (msg.payload.state_digest as string) ?? null;
    forkResult.value = `已分叉：新 branch ${lineage.value.branch_id.slice(0, 8)}，epoch ${lineage.value.writer_epoch}`;
    forkReason.value = "";
  });

const prepareMigration = () =>
  run(async () => {
    const msg = await props.send(
      "migration.prepare",
      { note: migrationNote.value },
      ["migration.state"],
    );
    const p = msg.payload as Record<string, unknown>;
    if (p.prepared) {
      migrationResult.value = {
        package_dir: p.package_dir as string,
        handoff_token: p.handoff_token as string,
      };
      migrationCopied.value = false;
      migrationNote.value = "";
      await loadLineage();
    } else {
      error.value = describeTechnicalFailure("迁移包准备失败", p.error);
    }
  });

async function copyToken() {
  if (!migrationResult.value) return;
  try {
    await navigator.clipboard.writeText(migrationResult.value.handoff_token);
    migrationCopied.value = true;
  } catch {
    error.value = "复制失败；请手动选中 token 复制";
  }
}

const searchMemory = () =>
  run(async () => {
    memoryNotice.value = null;
    memoryDetails.value = {};
    forgetTarget.value = null;
    // P-220: no invented page size. Core's default governs the read, and the `more` flag
    // (P-217) is what tells the panel it is showing a slice -- so "12" (which nothing ever
    // justified, and which disagreed with Core's own 8) is gone.
    const msg = await props.send(
      "memory.search",
      { query: memoryQuery.value },
      ["memory.state"],
    );
    memoryHits.value = (msg.payload.hits as MemoryHit[]) ?? [];
    memoryMore.value = Boolean(msg.payload.more);
  });

function forgetMemory(hit: MemoryHit) {
  return run(async () => {
    const msg = await props.send(
      "memory.forget",
      { assertion_id: hit.id },
      ["memory.state"],
    );
    if (msg.payload.forgotten) {
      memoryHits.value = [];
      memoryDetails.value = {};
      forgetTarget.value = null;
      memoryNotice.value = "已忘记，当前回复已停止。以后你可以重新告诉她。";
    } else {
      memoryNotice.value = "遗忘未生效（可能已不存在）。";
    }
  });
}

function explainMemory(hit: MemoryHit) {
  return run(async () => {
    const msg = await props.send("memory.explain", { assertion_id: hit.id }, ["memory.state"]);
    memoryDetails.value[hit.id] = (msg.payload.explanation as MemoryExplanation | null) ?? null;
  });
}

function memoryLabel(hit: { predicate: string; object: string }): string {
  // One entry per predicate the Core declares. tests/test_predicate_labels.py
  // imports the Core's own vocabulary and fails if an entry is missing here, so a
  // new fact type cannot be reachable in storage and invisible (or shown as raw
  // English) in this panel.
  const labels: Record<string, string> = {
    name: "称呼", name_avoid: "避免的称呼", lives_in: "居住地", likes: "喜欢", dislikes: "不喜欢",
    sensitive_to: "敏感", has_pet: "宠物", works_as: "职业", likes_season: "喜欢的季节",
    routine: "作息", origin: "老家", skill: "技能", possession: "所有物", team: "团队",
    relation_person: "家人", pet_name: "宠物名字", upcoming_plan: "近期计划",
    health_state: "身体状态", recent_event: "最近经历", milestone: "人生节点",
  };
  return `${labels[hit.predicate] ?? hit.predicate}：${hit.object}`;
}

async function doApprove(item: ToolApprovalItem): Promise<void> {
  toolError.value = null;
  try {
    await props.approve(item.operation_id);
  } catch (e) {
    toolError.value = errorSentence(e);
  }
}

async function doReject(item: ToolApprovalItem): Promise<void> {
  toolError.value = null;
  try {
    await props.reject(item.operation_id);
  } catch (e) {
    toolError.value = errorSentence(e);
  }
}

function remainingS(item: ToolApprovalItem): string {
  if (item.expires_in_s == null) return "—";
  const left = Math.round(item.expires_in_s - (Date.now() - item.received_at) / 1000);
  return `${Math.max(0, left)}s`;
}

// 状态码翻成人话：超时那种「结果未知」既不是成功也不是失败，说成失败同样是无根据的断言。
const TOOL_STATE_WORDS: Record<string, string> = {
  succeeded: "成功",
  failed: "失败",
  unknown: "结果未知（这次调用可能已经生效）",
  cancelled: "已取消",
};

function toolStateLabel(state: unknown): string {
  const key = typeof state === "string" ? state : "unknown";
  return TOOL_STATE_WORDS[key] ?? key;
}

function toolStateClass(state: unknown): string {
  const key = typeof state === "string" ? state : "unknown";
  // 只有确认失败才用警示色；未知既没做成也没失败，不该染红。
  return key === "failed" || key === "cancelled" ? "error" : "muted";
}

function toolSummary(r: Record<string, unknown>): string {
  const raw = r.error != null ? r.error : r.result;
  if (raw == null) return "—";
  const s = typeof raw === "string" ? raw : JSON.stringify(raw);
  return s.length > 120 ? `${s.slice(0, 120)}…` : s;
}

function short(id: string | undefined): string {
  return (id ?? "").slice(0, 8);
}

function fmtTime(iso: string): string {
  return iso.replace("T", " ").replace(/(\.\d+)?\+00:00$/, " UTC");
}
</script>

<template>
  <section v-show="mode !== 'memory'" class="settings-section">
    <h2>设置 · 诊断</h2>
    <div class="row">
      <button type="button" :disabled="!canOperate" @click="loadDiag">读取诊断</button>
    </div>
    <template v-if="diag">
      <p>
        core {{ diag.core_version }} · db_ok={{ diag.db_ok }} · model {{
          diag.model_profile ?? "—"
        }}
        · voice {{ diag.voice_profile }}
      </p>
      <p class="muted">
        {{ diag.data_dir }} · 运行 {{ Math.round(diag.uptime_ms / 1000) }}s · vec
        {{ diag.sqlite_vec ?? "n/a" }}
      </p>
      <p class="muted" data-testid="diag-presence">
        屏幕在场：{{ presenceLine(diag.presence) }}
      </p>
      <!-- B3: before this the last turns were readable only by reading runs.py,
           and the observation bus had no consumer at all. -->
      <p class="muted" data-testid="diag-turns">
        最近回合：{{ turnSummaryLine(diag.turns) }}
      </p>
      <ul v-if="diag.turns?.turns?.length" class="muted diag-turns" data-testid="diag-turn-list">
        <li v-for="turn in diag.turns?.turns ?? []" :key="turn.run_id">
          {{ (turn.run_id ?? "").slice(0, 8) }} · {{ turnLine(turn) }}
        </li>
      </ul>
      <!-- B4: a refused pack must SAY why. Silently skipping it is how "I put
           the pack there and nothing happened" becomes unexplainable. -->
      <p class="muted" data-testid="diag-packs">
        内容包：{{ packsLine(diag.packs) }}
      </p>
      <p v-if="diag.turns?.turns?.length" class="muted" data-testid="diag-prefix">
        前缀稳定：{{ prefixLine(diag.turns?.turns ?? []) }}
      </p>
      <ul
        v-if="diag.packs?.refused?.length"
        class="muted diag-packs-refused"
        data-testid="diag-packs-refused"
      >
        <li v-for="bad in diag.packs?.refused ?? []" :key="bad.directory">
          {{ bad.directory }}：{{
            bad.reasons
              .map((r) => (r.detail ? `${refusalText(r.code)}（${r.detail}）` : refusalText(r.code)))
              .join("；")
          }}
        </li>
      </ul>
      <!-- 校验通过但转换失败的人格包：装上了却用不了，原因随包走。 -->
      <ul
        v-if="diag.packs?.unusable?.length"
        class="muted diag-packs-refused"
        data-testid="diag-packs-unusable"
      >
        <li v-for="bad in diag.packs?.unusable ?? []" :key="bad.id">
          {{ bad.id }}：{{ bad.reason }}
        </li>
      </ul>
      <!-- 健康看板：只列非健康部件；全部健康时不占空间。
           「还没读到」与「全部健康」是两回事（旧 Core 不发 health 字段），
           与本页对 packs 的「未读到 ≠ 读到零」同一纪律。 -->
      <p v-if="!diag.health" class="muted" data-testid="diag-health">
        健康：还没读到
      </p>
      <p v-else-if="!healthIssues(diag.health).length" class="muted" data-testid="diag-health">
        健康：全部部件正常
      </p>
      <ul
        v-else
        class="muted diag-health"
        data-testid="diag-health"
      >
        <li v-for="row in healthIssues(diag.health)" :key="row.part">
          {{ row.part }}：{{ row.state }}（连续失败 {{ row.failures }} 次）{{ row.error ? " · " + row.error : "" }}
        </li>
      </ul>
      <!-- 请求的人格与生效的人格不一致时，Core 埋了这个事实；这里给出
           用户可见的出口，别让它成为只看代码才能看到的字段。 -->
      <p
        v-if="diag.persona?.fallback_reason"
        class="muted"
        data-testid="diag-persona"
      >
        人格：请求的「{{ diag.persona.profile_id }}」没有生效（{{ diag.persona.fallback_reason }}），已回退到默认人格。
      </p>
    </template>
  </section>

  <section v-show="mode !== 'memory'" class="settings-section">
    <h2>设置 · 容量与增长</h2>
    <div class="row">
      <button type="button" :disabled="!canOperate" @click="loadCapacity">
        读取容量
      </button>
    </div>
    <template v-if="capacity">
      <p>
        共 {{ fmtBytes(capacity.storage.total_bytes) }} · 数据库
        {{ fmtBytes(capacity.storage.sqlite_bytes) }} · 对象
        {{ fmtBytes(capacity.storage.objects_bytes) }} · 缓存
        {{ fmtBytes(capacity.storage.cache_bytes) }} · 日志
        {{ fmtBytes(capacity.storage.logs_bytes) }}
      </p>
      <p class="muted">
        每天 {{ capacity.growth.daily_rows_mean.toFixed(1) }} 行（最近
        {{ capacity.growth.days_measured }} 天的真实行率）· 一年约
        {{ forecastBand(capacity.growth, "one_year") }} · 五年约
        {{ forecastBand(capacity.growth, "five_year") }}
      </p>
      <p class="muted">
        这是按现在的行率外推的预测，不是承诺；用法一变就要重算。
      </p>
      <p class="muted">派生节点的比例：{{ shapeText(capacity.growth) }}</p>
      <p class="muted">
        <template v-for="row in capacity.table_rows" :key="row.table"
          >{{ row.table }} {{ row.rows }} 行 · </template
        >
      </p>
      <p class="muted">
        保存的语音 {{ capacity.growth.saved_audio_minutes.toFixed(1) }} 分钟 ·
        图片 {{ fmtBytes(capacity.growth.image_bytes) }}
      </p>
      <ul>
        <li v-for="row in capacity.retention_preview" :key="row.policy">
          {{ row.policy }}：现有 {{ row.total_rows }} 行 · 保留上限
          {{ row.max_rows }} 行 · 会清掉 {{ row.would_remove }} 行
        </li>
      </ul>
      <p
        v-for="(reason, key) in capacity.growth.not_measured"
        :key="key"
        class="muted"
      >
        {{ key }}：量不到 —— {{ reason }}
      </p>
    </template>
  </section>

  <section v-show="mode !== 'memory'" class="settings-section">
    <h2>设置 · 保留策略</h2>
    <div class="row">
      <button type="button" :disabled="!canOperate" @click="loadRetention">
        读取保留策略
      </button>
    </div>
    <template v-if="retention.length">
      <p v-for="row in retention" :key="row.policy" class="muted">
        {{ row.policy }}：现有 {{ row.total_rows }} 行 · 上限 {{ row.max_rows }} 行
        <template v-if="row.mode === 'observe'">· 只报告，不清</template>
        <template v-else>· 会清掉 {{ row.would_remove }} 行</template>
        <select
          class="retention-window"
          data-testid="retention-policy-window"
          :value="row.keep_days"
          :disabled="!canOperate || row.mode === 'observe'"
          @change="setRetention(row.policy, Number(($event.target as HTMLSelectElement).value))"
        >
          <option v-for="days in keepDayOptions(row.keep_days)" :key="days" :value="days">
            {{ keepDayLabel(days) }}
          </option>
        </select>
      </p>
      <p class="muted">
        改的是保留清理下一次会读的那一行；「会清掉几行」是改之前的预览。
      </p>
    </template>
  </section>

  <section v-show="mode !== 'memory'" class="settings-section">
    <h2>设置 · 备份与恢复</h2>
    <p class="muted">
      备份是 SQLite 一致性快照（含 lineage 身份），保险库文件不进备份包。
      恢复在下一次 Core 启动时执行；若活动数据比备份新，必须显式确认。
    </p>
    <div class="row">
      <button type="button" :disabled="!canOperate" @click="createBackup">创建备份</button>
      <button type="button" class="ghost" :disabled="!canOperate" @click="loadBackups">
        刷新列表
      </button>
    </div>
    <ul class="backup-list">
      <li v-for="b in backups" :key="b.backup_id">
        <div>
          <code>{{ b.backup_id }}</code> · {{ fmtTime(b.created_at) }} ·
          <span class="muted">hash {{ b.database_hash.slice(0, 8) }}</span>
        </div>
        <div class="row">
          <button type="button" class="ghost" :disabled="!canOperate" @click="verifyBackup(b.backup_id)">
            校验
          </button>
          <button type="button" class="ghost" :disabled="!canOperate" data-testid="backup-inspect" @click="inspectBackup(b.backup_id)">
            看看里面有什么
          </button>
          <button type="button" class="danger" :disabled="!canOperate" @click="restoreBackup(b.backup_id)">
            恢复此备份
          </button>
        </div>
      </li>
      <li v-if="!backups.length" class="muted">暂无备份</li>
    </ul>
    <label class="choice">
      <input v-model="restoreConfirm" type="checkbox" />
      <span>
        <strong>我确认可能覆盖较新的数据</strong>
        <small>恢复前会自动归档回滚包；旧数据不会真正丢失。</small>
      </span>
    </label>
    <p v-if="lastVerify" :class="lastVerify.ok ? 'muted' : 'error'">
      校验：ok={{ lastVerify.ok }}
      <span v-if="lastVerify.expected">期望 {{ String(lastVerify.expected).slice(0, 8) }}</span>
    </p>
    <div v-if="lastInspect && lastInspectFor" class="backup-inspect" data-testid="backup-inspect-result">
      <p v-if="!lastInspect.ok" class="error">读不出这个备份：{{ lastInspect.error }}</p>
      <template v-else>
        <p class="muted">
          <code>{{ lastInspectFor }}</code> 里现在有：
          消息 {{ backupCounts(lastInspect).messages }} 条、事件
          {{ backupCounts(lastInspect).events }} 条、片段
          {{ backupCounts(lastInspect).episodes }} 个、记忆
          {{ backupCounts(lastInspect).assertions }} 条；迁移版本
          {{ backupMigrations(lastInspect) }} 步。
        </p>
        <p v-if="lastInspect.hash_ok === false" class="error">
          这个备份的哈希对不上清单——先别恢复，它可能已经损坏。
        </p>
        <p v-else class="muted">哈希与清单一致；读的是只读副本，没有改动任何数据。</p>
        <p v-if="backupRelation(lastInspect)"           :class="backupRelation(lastInspect)?.worry ? 'error' : 'muted'"           data-testid="backup-relation">          血缘：{{ backupRelation(lastInspect)?.verdict }}——{{ backupRelation(lastInspect)?.detail }}        </p>
      </template>
    </div>
    <p v-if="restoreResult" :class="restoreResult.staged ? 'muted' : 'error'">
      恢复请求：
      <template v-if="restoreResult.staged">
        已排队，<strong>重启 Core 后生效</strong>（将自动归档回滚包）
      </template>
      <template v-else-if="restoreResult.requires_confirmation">
        活动数据比备份新（{{ JSON.stringify(restoreResult.newer_content) }}），请勾选确认后重试
      </template>
      <template v-else>{{ restoreResult.error }}</template>
    </p>
  </section>

  <section v-show="mode !== 'memory'" class="settings-section">
    <h2>设置 · 实例身份</h2>
    <div class="row">
      <button type="button" :disabled="!canOperate" @click="loadLineage">读取身份</button>
    </div>
    <template v-if="lineage">
      <p class="muted mono">
        lineage {{ short(lineage.lineage_id) }} · branch {{ short(lineage.branch_id) }} ·
        epoch {{ lineage.writer_epoch }} · 状态 {{ lineage.instance_state ?? "active" }}
      </p>
      <p class="muted mono">state digest {{ short(lineageDigest ?? "") }}</p>
      <label class="fork-row">
        分叉原因
        <input
          v-model="forkReason"
          type="text"
          placeholder="例如：两台电脑各自生活"
          maxlength="120"
        />
      </label>
      <button type="button" class="danger" :disabled="!canOperate || !forkReason.trim()" @click="doFork">
        明确分叉（新 branch）
      </button>
      <p class="muted" v-if="forkResult">{{ forkResult }}</p>
      <p class="muted">
        分叉后两个分支各自生活；再次接触同一备份时会检测到分叉并要求裁决。
      </p>
    </template>
  </section>

  <section v-show="mode !== 'memory'" class="settings-section">
    <h2>设置 · 迁移到新设备</h2>
    <p class="muted">
      生成迁移包（数据库 + 对象仓 + 身份清单）。包不加密，请自行安全传输；
      handoff token 只显示这一次。
    </p>
    <label class="fork-row">
      备注（可选）
      <input v-model="migrationNote" type="text" placeholder="例如：搬到新电脑" maxlength="120" />
    </label>
    <button type="button" :disabled="!canOperate" @click="prepareMigration">
      准备迁移包
    </button>
    <template v-if="migrationResult">
      <p class="mono small">包目录：<code>{{ migrationResult.package_dir }}</code></p>
      <p class="mono small">token：<code>{{ migrationResult.handoff_token }}</code></p>
      <button type="button" class="ghost" @click="copyToken">
        {{ migrationCopied ? "已复制" : "复制 token" }}
      </button>
      <p class="muted">
        在新设备数据目录为空的前提下，用该包目录与 token 执行迁移接收（CLI/下版本设置页）；
        本实例已进入 quiescing，可在确认后退役。
      </p>
    </template>
  </section>

  <section v-show="mode !== 'settings'" class="settings-section">
    <h2>设置 · 记忆查看与遗忘</h2>
    <!-- P-171: what she believes about you, out of the snapshot. The search box below
         only answers questions you already know how to ask; this is the standing list. -->
    <div class="user-facts" data-testid="user-facts">
      <p class="small">她记得的关于你</p>
      <p v-if="userFacts && userFacts.length" class="muted small" data-testid="user-facts-order">
        最近记下的在前。
      </p>
      <ul v-if="factsShown.length">
        <li v-for="fact in factsShown" :key="fact.id" :data-testid="'user-fact-' + fact.id">
          <span>{{ factLabel(fact) }}</span>
          <button
            type="button"
            class="danger"
            :data-testid="'user-fact-forget-' + fact.id"
            @click="confirmForgetFact(fact.id)"
          >{{ factToForget === fact.id ? "确定忘掉？" : "忘掉" }}</button>
        </li>
      </ul>
      <p v-else class="muted small" data-testid="user-facts-empty">她还没记住关于你的事。</p>
      <button
        v-if="factsRemaining && !showAllFacts"
        type="button"
        data-testid="user-facts-more"
        @click="showAllFacts = true"
      >还有 {{ factsRemaining }} 条</button>
      <button
        v-else-if="showAllFacts && (userFacts?.length ?? 0) > FACT_PAGE"
        type="button"
        data-testid="user-facts-less"
        @click="showAllFacts = false"
      >收起</button>
    </div>
    <div v-if="curiosities" class="curiosity" data-testid="curiosity">
      <p class="small">她想知道的事</p>
      <!-- P-238: the queue had no way IN from the person: questions could only
           come from the producer sweep. Handing her one is a sentence, not a
           configuration.
      -->
      <div class="curiosity-add">
        <input
          v-model="curiosityDraft"
          class="small"
          maxlength="200"
          placeholder="有件事你也可以问她…"
          aria-label="你也可以问她的事"
          data-testid="curiosity-draft"
          @keyup.enter="submitCuriosity()"
        />
        <button type="button" class="small" :disabled="!curiosityDraft.trim()"
          data-testid="curiosity-add" @click="submitCuriosity()">记下来</button>
      </div>
      <p v-if="curiosityError" class="muted small" role="alert" data-testid="curiosity-error">
        {{ curiosityError }}
      </p>
      <ul v-if="curiosities.length">
        <li v-for="question in curiosities" :key="question.id" data-testid="curiosity-item">
          <span>{{ question.text }}</span>
          <!-- P-239: whose idea it was. Core decides the origin; the panel only
               renders it. A queue that cannot say this reads like one voice.
          -->
          <span class="muted small" :data-testid="'curiosity-origin-' + question.id">
            {{ question.origin_reason || (question.origin === "person" ? "你提的" : "她想到的") }}
          </span>
          <button
            type="button"
            class="small"
            :data-testid="'curiosity-ask-' + question.id"
            @click="decideCuriosity?.(question.id, true)"
          >问过了</button>
          <button
            type="button"
            class="small"
            :data-testid="'curiosity-drop-' + question.id"
            @click="decideCuriosity?.(question.id, false)"
          >先不问</button>
        </li>
      </ul>
      <p v-else class="muted small" data-testid="curiosity-empty">她眼下没有攒着的问题。</p>
      <ul v-if="curiosityDecided && curiosityDecided.length" class="curiosity-record" data-testid="curiosity-decided">
        <li v-for="row in curiosityDecided" :key="row.id" data-testid="curiosity-decided-item">
          <span class="muted small">{{ row.status === "asked" ? "问过了" : "先不问" }}</span>
          <span>{{ row.text }}</span>
          <span v-if="row.decided_at" class="muted small">
            {{ row.decided_at.replace("T", " ").slice(5, 16) }}
          </span>
        </li>
      </ul>
      <p
        v-if="(curiosityDecidedTotal ?? 0) > (curiosityDecided?.length ?? 0)"
        class="muted small"
        data-testid="curiosity-decided-more"
      >
        还有 {{ (curiosityDecidedTotal ?? 0) - (curiosityDecided?.length ?? 0) }} 条更早的没列出。
      </p>
      <p v-if="curiositySweepAt" class="muted small" data-testid="curiosity-sweep">
        最近一次整理：{{ curiositySweepAt.replace("T", " ").slice(5, 16) }}
        <span v-if="(curiositySweepAdded ?? 0) > 0"> · 新增 {{ curiositySweepAdded }} 条</span>
      </p>
      <p v-else class="muted small" data-testid="curiosity-never">
        她还没自己整理过。自主性关着的时候，她不会主动想这些。
      </p>
      <p v-if="(curiosityTotal ?? 0) > curiosities.length" class="muted small" data-testid="curiosity-more">
        还有 {{ (curiosityTotal ?? 0) - curiosities.length }} 条没显示。
      </p>
    </div>
    <div class="chat-search" data-testid="chat-search">
      <!-- P-194: 看上下文 opens the lines around a hit in place. -->
      <p class="small">找一句以前说过的话</p>
      <label class="fork-row">
        原话
        <input
          v-model="searchQuery"
          type="text"
          placeholder="记得的几个字…"
          data-testid="chat-search-input"
          @keyup.enter="runSearch"
        />
      </label>
      <button
        type="button"
        :disabled="!canOperate || !searchQuery.trim() || searchBusy"
        data-testid="chat-search-submit"
        @click="runSearch"
      >找</button>
      <p v-if="searchError" class="muted small" role="alert" data-testid="chat-search-error">{{ searchError }}</p>
      <ul v-if="searchHits.length">
        <li v-for="hit in searchHits" :key="hit.id" data-testid="chat-search-hit">
          <span class="muted small">{{ hitWhen(hit.created_at) }} · {{ hit.role === "user" ? "你说的" : "她说的" }}</span>
          <span>{{ hit.snippet }}</span>
          <button
            type="button"
            class="small"
            data-testid="chat-search-context"
            :disabled="contextBusy"
            @click="showContext(hit)"
          >看上下文</button>
          <button
            v-if="props.jumpToMessage"
            type="button"
            class="small"
            data-testid="chat-search-jump"
            @click="props.jumpToMessage(hit.seq ?? 0)"
          >跳到对话</button>
          <ol v-if="contextFor === hit.id && contextLines.length" class="chat-context" data-testid="chat-search-context-lines">
            <li
              v-for="line in contextLines"
              :key="line.id"
              :class="{ hit: line.id === hit.id }"
              :data-testid="line.id === hit.id ? 'chat-search-context-hit' : 'chat-search-context-line'"
            >{{ line.role === "user" ? "你" : "她" }}：{{ line.content }}</li>
          </ol>
          <p v-if="contextFor === hit.id && contextError" class="muted small" data-testid="chat-search-context-error">{{ contextError }}</p>
        </li>
      </ul>
      <p v-else-if="searchAsked" class="muted small" data-testid="chat-search-empty">没找到那句话。</p>
    </div>
    <label class="fork-row">
      搜索
      <input
        v-model="memoryQuery"
        type="text"
        placeholder="她记得的关于你的事实…"
        @keyup.enter="searchMemory"
      />
    </label>
    <button type="button" :disabled="!canOperate || !memoryQuery.trim()" @click="searchMemory">
      搜索
    </button>
    <p v-if="memoryHits.length" class="muted small" data-testid="memory-shown">
      显示 {{ memoryHits.length }} 条<span v-if="memoryMore">，还有更多匹配没列出</span>。
    </p>
    <ul class="memory-list">
      <li v-for="h in memoryHits" :key="h.id">
        <span class="memory-text">{{ memoryLabel(h) }}</span>
        <button type="button" :disabled="!canOperate" @click="explainMemory(h)">
          查看依据
        </button>
        <button type="button" class="danger" :disabled="!canOperate" @click="forgetTarget = h.id">
          遗忘
        </button>
        <div v-if="h.id in memoryDetails" class="memory-detail">
          <template v-if="memoryDetails[h.id]">
            <p class="small">记录于 {{ fmtTime(h.created_at) }}</p>
            <blockquote v-for="source in memoryDetails[h.id]!.sources" :key="source.id">
              <p>{{ source.content }}</p>
              <time class="muted small">{{ fmtTime(source.occurred_at) }}</time>
            </blockquote>
            <p v-if="!memoryDetails[h.id]!.sources.length" class="muted">暂无可核对的原话</p>
            <p v-for="previous in memoryDetails[h.id]!.previous_versions" :key="previous.id" class="small">
              先前记录：{{ memoryLabel(previous) }} · {{ fmtTime(previous.created_at) }}
            </p>
          </template>
          <p v-else class="muted">这条记忆已不可用</p>
        </div>
        <div v-if="forgetTarget === h.id" class="memory-detail">
          <p>忘记这条记忆及同一段原话中的关联记忆？当前回复会停止，待批准操作会撤销。早空会从新的对话上下文继续，旧的关怀偏好和相处约定需重新确认。原始聊天记录保留。</p>
          <button type="button" class="danger" :disabled="!canOperate" @click="forgetMemory(h)">确认遗忘</button>
          <button type="button" :disabled="!canOperate" @click="forgetTarget = null">取消</button>
        </div>
      </li>
      <li v-if="memoryQuery && !memoryHits.length" class="muted">没有匹配的记忆</li>
    </ul>
    <p class="muted" v-if="memoryNotice">{{ memoryNotice }}</p>
  </section>

  <section v-show="mode !== 'settings'" class="settings-section" data-testid="world-card">
    <h2>设置 · 她认识的世界</h2>
    <p v-if="worldError" class="muted">{{ worldError }}</p>
    <div data-testid="world-interests">
      <h3>她在关心的事</h3>
      <p v-if="!worldInterests.length" class="muted" data-testid="world-interests-empty">
        她还没记下关心什么。聊到她在意的话题时，她会记下来。
      </p>
      <ul v-else class="memory-list">
        <li v-for="interest in worldInterests" :key="interest.interest_id">{{ interest.topic }}</li>
      </ul>
    </div>
    <div data-testid="world-claims">
      <h3>她以为的世界</h3>
      <p v-if="!worldClaims.length" class="muted" data-testid="world-claims-empty">
        她还没记下关于世界的判断。你告诉她的、她自己推断的，都会带着来源留在这里。
      </p>
      <ul v-else class="memory-list">
        <li v-for="claim in worldClaims" :key="claim.claim_id">
          <span class="memory-text">{{ claim.claim }}</span>
          <span class="muted small">来源：{{ sourceLabel(claim.source_kind) }} · 把握 {{ claimConfidence(claim) }}</span>
          <span v-if="claimExpiry(claim)" class="muted small">{{ claimExpiry(claim) }}</span>
        </li>
      </ul>
    </div>
    <div data-testid="identity-history">
      <h3>她怎么变成现在这样</h3>
      <p class="muted small">
        她对「自己是谁」的看法是一版一版记下来的，只增不删。
        「回到某一版」不会抹掉历史：它会按那一版的内容再记一个新版本。
      </p>
      <p v-if="identityError" class="muted" role="alert" data-testid="identity-error">{{ identityError }}</p>
      <p v-else-if="identityLoaded && !identityHistory.length" class="muted" data-testid="identity-history-empty">
        还没有记下她对自己的看法。
      </p>
      <ul v-else class="memory-list">
        <li
          v-for="row in identityHistory"
          :key="row.version_id"
          :data-version="row.version"
          data-testid="identity-version"
        >
          <span class="memory-text">第 {{ row.version }} 版 · {{ identityStamp(row) }}</span>
          <span class="muted small">{{ row.stance }}</span>
          <span v-if="row.note" class="muted small">{{ row.note }}</span>
          <span v-if="row.drift_id" class="muted small">这一版记过一次变动。</span>
          <span v-if="row.version === identityCurrent" class="muted small">现在就是这一版。</span>
          <template v-else>
            <button
              type="button"
              :disabled="!canOperate || comparingVersion !== null"
              data-testid="identity-compare"
              @click="compareIdentity(row.version)"
            >和现在比</button>
            <button
              v-if="confirmingVersion !== row.version"
              type="button"
              :disabled="!canOperate || revertingVersion !== null"
              data-testid="identity-revert"
              @click="confirmingVersion = row.version"
            >回到这一版</button>
            <button
              v-else
              type="button"
              :disabled="!canOperate || revertingVersion !== null"
              data-testid="identity-revert-confirm"
              @click="revertIdentity(row.version)"
            >确认回到第 {{ row.version }} 版？</button>
          </template>
        </li>
      </ul>
      <p v-if="identityHistory.length" class="muted small" data-testid="identity-shown">
        显示 {{ identityHistory.length }} 版
        <span v-if="identityMore">，还有更早的没列出</span>
        <!-- P-225: the OTHER half. Until now "no button" was the only way to know the
             list was complete -- silence meant both "no more" and "not read yet". -->
        <span v-else data-testid="identity-complete">，已经是最早的一版了</span>。
      </p>
      <!-- P-224: the button appears because Core SAID there is more (the same limit+1
           read that feeds the shown line), not because the list looks full. -->
      <p v-if="identityMore && !identityShowOlder" class="muted">
        <button
          type="button"
          :disabled="!canOperate"
          data-testid="identity-show-older"
          @click="identityShowOlder = true; loadIdentityHistory()"
        >看更早的版本</button>
      </p>
      <!-- P-223: widening used to be one-way -- once a person asked for older versions
           the panel stayed at the wide window forever, with no way back. A control
           that can only ever grow is not a choice. -->
      <p v-if="identityShowOlder" class="muted">
        <button
          type="button"
          :disabled="!canOperate"
          data-testid="identity-show-recent"
          @click="identityShowOlder = false; loadIdentityHistory()"
>只看最近 {{ IDENTITY_WINDOW }} 版</button>
      </p>
      <div v-if="comparison" class="identity-comparison" data-testid="identity-comparison">
        <p class="muted small">
          第 {{ comparison.from_version }} 版 → 第 {{ comparison.to_version }} 版
        </p>
        <p v-if="comparison.added_tokens.length" class="small">
          多了：{{ tokenList(comparison.added_tokens) }}
        </p>
        <p v-if="comparison.removed_tokens.length" class="small">
          少了：{{ tokenList(comparison.removed_tokens) }}
        </p>
        <p v-if="!comparison.added_tokens.length && !comparison.removed_tokens.length" class="small">
          措辞没有增删（也许只改了备注）。
        </p>
        <p v-if="comparison.drift_recorded" class="muted small">这两个版本之间记过一次变动。</p>
      </div>
      <p class="muted">
        <button
          type="button"
          :disabled="!canOperate"
          data-testid="identity-refresh"
          @click="loadIdentityHistory"
        >{{ identityLoaded ? "再看看" : "读取她的身份版本" }}</button>
      </p>
      <p v-if="identityNotice" class="muted" data-testid="identity-notice">{{ identityNotice }}</p>
    </div>

    <p v-if="!worldLoaded && !worldError" class="muted">
      <button type="button" :disabled="!canOperate" @click="loadWorld">读取她认识的世界</button>
    </p>
  </section>

  <section v-show="mode !== 'memory'" class="settings-section">
    <h2>设置 · 工具批准</h2>
    <p class="muted">
      模型请求执行需要批准的工具（如 open_link / save_note）时，先在这里等待你的确认；拒绝后不会执行。
    </p>
    <ul class="tool-list">
      <li v-for="item in pendingApprovals" :key="item.operation_id">
        <div class="tool-info">
          <div>
            <strong>{{ item.name }}</strong>
            <span class="muted mono"> · {{ short(item.operation_id) }}</span>
          </div>
          <div class="mono small">{{ JSON.stringify(item.args) }}</div>
          <div class="muted small">剩余有效期约 {{ remainingS(item) }}</div>
        </div>
        <div class="row">
          <button type="button" :disabled="!authed" @click="doApprove(item)">批准</button>
          <button type="button" class="danger" :disabled="!authed" @click="doReject(item)">
            拒绝
          </button>
        </div>
      </li>
      <li v-if="!pendingApprovals.length" class="muted">当前没有待批准的工具请求</li>
    </ul>
    <p
      v-if="showToolObservations !== false && lastToolResult"
      :class="toolStateClass(lastToolResult.state)"
    >
      最近工具结果：{{ toolStateLabel(lastToolResult.state) }} · {{ toolSummary(lastToolResult) }}
    </p>
    <p v-else-if="showToolObservations !== false" class="muted">还没有工具执行结果</p>
    <p class="muted" v-if="showToolObservations !== false && lastOpenUrl">
      最近请求打开的链接：
      <a :href="lastOpenUrl" target="_blank" rel="noopener noreferrer">{{ lastOpenUrl }}</a>
    </p>
    <p class="error" v-if="toolError">{{ toolError }}</p>
  </section>

  <p class="error" v-if="error">{{ error }}</p>
</template>

<style scoped>
.backup-list,
.memory-list,
.tool-list {
  margin: 8px 0;
  padding-left: 0;
  list-style: none;
  font-size: 13px;
  max-height: 200px;
  overflow: auto;
}
.backup-list li,
.memory-list li,
.tool-list li {
  padding: 6px 0;
  border-bottom: 1px solid var(--line);
  display: flex;
  justify-content: space-between;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.memory-text,
.tool-info {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}
.memory-detail {
  flex-basis: 100%;
  min-width: 0;
  overflow-wrap: anywhere;
}
/* P-288: .user-facts had no rule at all -- the only list in this panel rendered as a
   browser-default <ul> (disc bullets, default padding, default item layout) while the
   list three sections down is styled. Measured in the journey: listStyleType "disc"
   against .memory-list's "none". Same contract as every other row list here: no
   marker, the text takes the room, the button keeps its 44px target beside it, and a
   long fact wraps instead of pushing the button off the row. */
.user-facts > ul {
  margin: 8px 0;
  padding-left: 0;
  list-style: none;
  font-size: 13px;
}
.user-facts > ul > li {
  padding: 6px 0;
  border-bottom: 1px solid var(--line);
  display: flex;
  justify-content: space-between;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.user-facts > ul > li > span {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}
.memory-list {
  max-height: none;
}
.memory-detail blockquote {
  margin: 8px 0;
  padding-left: 12px;
  border-left: 2px solid var(--line-strong);
}
.mono {
  font-family: Consolas, monospace;
  font-size: 12px;
  word-break: break-all;
}
.small {
  font-size: 12px;
}
.fork-row {
  display: block;
  margin: 8px 0;
  font-size: 13px;
}
.fork-row input {
  width: 100%;
  box-sizing: border-box;
  margin-top: 4px;
  padding: 7px 10px;
  border: 1px solid var(--line);
  border-radius: 8px;
  font-size: 13px;
}
button.danger {
  border-color: var(--danger-line);
  background: var(--danger-soft);
  color: var(--danger);
}
</style>
