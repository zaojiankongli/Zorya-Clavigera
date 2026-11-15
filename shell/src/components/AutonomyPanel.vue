<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { Bot, RefreshCw } from "@lucide/vue";
import type { SendFn } from "./SettingsPanel.vue";
import { errorSentence } from "../lib/userFacingError";

// B4 R12 / D2.4: the shell's view of "may she act on her own". Every value here
// is a Core answer (`autonomy.status` / `autonomy.configure`); the page keeps
// no shadow copy of the switch, because a local flag that outlives its reply
// is exactly the "looks enabled, does nothing" lie the diagnostic face exists
// to prevent. The three authorizations stay distinct on purpose: 同意维护
// (ProjectPanel's consent gate) ≠ 自动推进 (this switch) ≠ 联网预算 (the caps
// below) — turning one on must never quietly turn on the others.
const props = defineProps<{ send: SendFn; authed: boolean }>();

// P-208: 「现在整理一次」. Autonomy is off by default, so a person who wants to know what
// she WOULD do has no way to find out except turning it on and waiting. This runs the
// one producer that needs no model (the curiosity sweep) and says so -- the diary and
// the proactive lines need a model, and pretending otherwise would misdescribe what
// just happened.
const sweepBusy = ref(false);
const sweepNote = ref("");

async function sweepOnce() {
  sweepBusy.value = true;
  sweepNote.value = "";
  try {
    const reply = await props.send("curiosity.sweep", {}, ["curiosity.state"]);
    const added = Number(reply.payload.added ?? 0);
    sweepNote.value =
      added > 0
        ? `这次整理出 ${added} 个想问的问题（在「记忆」里能看到）。`
        : "这次没什么可整理的：没有搁置太久的目标，也没有错过的仪式。";
  } catch (cause) {
    sweepNote.value = errorSentence(cause);
  } finally {
    sweepBusy.value = false;
  }
}

type AutonomyStatus = {
  enabled: boolean;
  policy: {
    allowed_start_hour: number;
    allowed_end_hour: number;
    max_steps_per_tick: number;
    only_companion_projects: boolean;
  };
  available_kinds: string[];
  gates: Array<{ gate: string; passing: boolean | null; unknown?: boolean }>;
  blocked_by: string | null;
  blocked_by_all: string[];
  actionable: string[];
  last_reason: string | null;
  heartbeat_running: boolean | null;
  budget: {
    request_count: number | null;
    input_tokens: number | null;
    output_tokens: number | null;
  } | null;
  // F1 chat guard: the caps actually in force plus what today's chat turns
  // have really spent, straight from the ledger. null means the offline
  // profile — no gateway, so there is no chat budget to describe. Same source
  // as the step budget's today-row (ActivityBudgetStore.snapshot(scope=...)),
  // so the panel never shows two numbers that disagree about one ledger.
  chat_budget: {
    limits: {
      request_count: number | null;
      input_tokens: number | null;
      output_tokens: number | null;
    } | null;
    today: {
      request_count: number;
      input_tokens: number;
      output_tokens: number;
    } | null;
  } | null;
  // G1 画面感知：null 表示这一项没打开（SORA_PERCEPTION 未设），与「打开了但
  // 没有执行器可抓屏」（available 假）是两件事。
  // R5 / G1：桌面动作门的读数与游戏代理的开关，两项都在这里给出口。
  desktop: {
    available: boolean;
    counters: Record<string, number>;
    audit: number;
  } | null;
  game_agent: { game_id: string; available: boolean } | null;
  // R4b 观众池的计数：手上多少条、累计收下多少、各类挡下多少次。
  audience_pool: {
    held: number;
    recent: number;
    senders: number;
    counters: Record<string, number>;
  } | null;
  perception: {
    available: boolean;
    interval_s: number;
    observations: number;
    counters: {
      captures: number;
      described: number;
      duplicates: number;
      failures: number;
    };
    last_error: string | null;
  } | null;
  last_event: {
    event_id: string;
    enabled: boolean;
    allowed_start_hour: number;
    allowed_end_hour: number;
    request_count: number | null;
    input_tokens: number | null;
    output_tokens: number | null;
    created_at: string;
  } | null;
};

const status = ref<AutonomyStatus | null>(null);
const busy = ref(false);
const error = ref("");
// Editable copies: only committed back on 保存, never half-typed.
const hoursStart = ref<number | null>(null);
const hoursEnd = ref<number | null>(null);
const budgetRequests = ref<string>("");
const budgetInput = ref<string>("");
const budgetOutput = ref<string>("");

const gateLabel = (gate: string) =>
  ({
    disabled: "总开关已关",
    outside_allowed_hours: "不在允许时段",
    vault_sealed: "保险库已锁定",
    busy: "正在和你说话",
    pending_tools: "有等待批准的工具",
    consent_required: "未同意维护项目",
    no_work_pending: "没有待推进的事",
    no_executor: "没有可用的执行器",
  })[gate] ?? gate;

// 池子的挡下项只在非零时才写出来：一串「刷屏 0、噪声 0」读起来像噪声本身。
function poolDrops(counters: Record<string, number>): string {
  const parts: string[] = [];
  const labels: Array<[string, string]> = [
    ["duplicate", "重复"],
    ["sender_flood", "刷屏"],
    ["link", "噪声"],
    ["too_long", "超长"],
    ["unreadable", "读不懂"],
    ["too_short", "过短"],
    ["evicted", "挤出窗口"],
  ];
  for (const [key, label] of labels) {
    const count = Number(counters[key] ?? 0);
    if (count > 0) parts.push(`${label} ${count} 次`);
  }
  return parts.length ? parts.join("、") : "无";
}

const perceptionLabel = (code: string) =>
  ({
    no_desktop_executor: "没有可抓屏的执行器",
    no_image_in_result: "执行器的回包里没有图像",
    image_not_base64: "抓到的图像无法解码",
    executor_timeout: "等执行器超时",
    executor_disconnected: "执行器断开了",
    unavailable: "执行器还没接上",
    channel_busy: "通道上同时在等的请求太多",
  })[code] ?? (code.startsWith("vision:") ? `描述画面失败（${code.slice(7)}）` : `未知原因（${code}）`);

const reasonLabel = (reason: string | null) => {
  if (!reason) return "—";
  if (reason === "executed") return "刚刚推进了一步";
  if (reason === "no_candidate") return "队列为空";
  return gateLabel(reason);
};

function fillEditors(row: AutonomyStatus) {
  hoursStart.value = row.policy.allowed_start_hour;
  hoursEnd.value = row.policy.allowed_end_hour;
  budgetRequests.value = row.budget?.request_count?.toString() ?? "";
  budgetInput.value = row.budget?.input_tokens?.toString() ?? "";
  budgetOutput.value = row.budget?.output_tokens?.toString() ?? "";
}

async function refresh() {
  if (!props.authed || busy.value) return;
  busy.value = true;
  error.value = "";
  try {
    const reply = await props.send("autonomy.status", {}, ["autonomy.state"]);
    status.value = reply.payload as unknown as AutonomyStatus;
    fillEditors(status.value);
  } catch (cause) {
    error.value = errorSentence(cause);
  } finally {
    busy.value = false;
  }
}

async function configure(payload: Record<string, unknown>) {
  busy.value = true;
  error.value = "";
  try {
    // The reply IS the next status (same builder in Core), so one round trip
    // both applies the change and re-renders the truth.
    const reply = await props.send("autonomy.configure", payload, ["autonomy.state"]);
    status.value = reply.payload as unknown as AutonomyStatus;
    fillEditors(status.value);
  } catch (cause) {
    error.value = errorSentence(cause);
    // A refused configure must not leave the editors claiming the change took.
    if (status.value) fillEditors(status.value);
  } finally {
    busy.value = false;
  }
}

const toggle = () => status.value && void configure({ enabled: !status.value.enabled });

// Chat-guard helpers. The Core payload distinguishes "no caps in force"
// (offline profile: chat_budget === null) from "caps exist but nothing spent
// yet" (today === null) — the shell must not flatten the two into one blank.
const chatLimit = (field: "request_count" | "input_tokens" | "output_tokens"): number | null =>
  status.value?.chat_budget?.limits?.[field] ?? null;

// "剩余/今日仍可发" is NOT computed: a limit of null (unset dimension) means
// uncapped, and turning that into Infinity and rendering it as a number
// would invent a value Core never sent.
function chatDaily(): { state: string } | null {
  const budget = status.value?.chat_budget;
  if (!budget || !budget.today || !budget.limits) return null;
  const spent = budget.today.request_count;
  const cap = budget.limits.request_count;
  if (cap === null) return null;
  if (cap === 0) return { state: "已关闭：今天不再发起聊天请求" };
  if (spent >= cap) return { state: "今日聊天预算已用尽" };
  return { state: `今日还可发起约 ${cap - spent} 轮` };
}

const chatDailyText = computed(() => chatDaily()?.state ?? "");

function saveHours() {
  if (hoursStart.value == null || hoursEnd.value == null) return;
  void configure({ enabled: status.value?.enabled ?? false, allowed_start_hour: hoursStart.value, allowed_end_hour: hoursEnd.value });
}

function saveBudget() {
  if (!status.value) return;
  const payload: Record<string, unknown> = { enabled: status.value.enabled };
  for (const [field, raw] of [
    ["request_count", budgetRequests.value],
    ["input_tokens", budgetInput.value],
    ["output_tokens", budgetOutput.value],
  ] as const) {
    const trimmed = raw.trim();
    if (trimmed === "") continue; // empty = this decision says nothing about it
    const value = Number(trimmed);
    if (!Number.isInteger(value) || value < 0) {
      error.value = "预算必须是不少于 0 的整数（留空表示不改动）";
      return;
    }
    payload[field] = value;
  }
  void configure(payload);
}

watch(
  () => props.authed,
  (authed) => {
    if (authed) void refresh();
  },
);
onMounted(() => void refresh());
</script>

<template>
  <section class="autonomy-panel" data-testid="autonomy-panel">
    <!-- P-208: 一次手动的「整理」：不需要模型，也不会把自主性打开。 -->
    <div class="autonomy-once" data-testid="autonomy-once">
      <button
        type="button"
        data-testid="autonomy-once-run"
        :disabled="sweepBusy || !authed"
        @click="sweepOnce"
      >现在整理一次</button>
      <p class="autonomy-switch-sub">
        只整理她攒着想问的事（不需要模型）。日记与主动开口需要模型，这里不会跑。
      </p>
      <p v-if="sweepNote" class="autonomy-switch-sub" data-testid="autonomy-once-note">
        {{ sweepNote }}
      </p>
    </div>
    <div class="section-heading">
      <h2><Bot :size="16" />她的自主推进</h2>
      <button class="icon-button ghost" title="刷新自主状态" aria-label="刷新自主状态" :disabled="!authed || busy" @click="refresh">
        <RefreshCw :size="15" />
      </button>
    </div>
    <p class="autonomy-intro">
      三件事相互独立：<strong>同意维护项目</strong>（项目页里逐项授权）让她可以有作品；
      <strong>自动推进</strong>（这里的开关）决定她能否不打扰你时自己向前走一步；
      <strong>预算</strong>限制她每天最多花多少。关掉推进不会收回已有作品，也不会停止提醒。
      下面「今日聊天」是另一条账：这一项只在配了模型网关时才存在。
    </p>

    <p v-if="error" class="autonomy-error" role="alert">{{ error }}</p>

    <template v-if="status">
      <div class="autonomy-switch-row">
        <div class="autonomy-switch-text">
          <span class="autonomy-switch-title">允许她在允许时段内自主推进一步</span>
          <span class="autonomy-switch-sub" data-testid="autonomy-heartbeat">
            心跳{{ status.heartbeat_running === null ? "状态未知" : status.heartbeat_running ? "运行中" : "未运行" }}
            <template v-if="!status.heartbeat_running && status.enabled">（开了开关但心跳未运行，她不会动）</template>
          </span>
        </div>
        <button
          class="autonomy-toggle"
          data-testid="autonomy-toggle"
          :data-state="status.enabled ? 'on' : 'off'"
          :disabled="busy"
          @click="toggle"
        >{{ status.enabled ? "已开启 · 点击关闭" : "已关闭 · 点击开启" }}</button>
      </div>

      <div class="autonomy-blocked" data-testid="autonomy-blocked">
        <span>当前状态</span>
        <span :data-state="status.enabled ? 'on' : 'off'">
          {{ status.enabled ? `她在允许时段会推进；最近一次心跳：${reasonLabel(status.last_reason)}` : "已关闭：她不会自己花预算或动你的项目" }}
        </span>
      </div>
      <p v-if="status.blocked_by" class="autonomy-hint">
        首要待解：{{ gateLabel(status.blocked_by) }}<template v-if="status.blocked_by_all.length > 1">（共 {{ status.blocked_by_all.length }} 项待解）</template>
      </p>
      <p v-if="status.desktop" class="autonomy-hint" data-testid="autonomy-desktop">
        桌面动作：{{ status.desktop.available ? "执行器已连接" : "没有执行器" }}；累计执行 {{ status.desktop.counters.applied ?? 0 }} 次，待批准 {{ status.desktop.counters.needs_approval ?? 0 }} 次，失败 {{ status.desktop.counters.failed ?? 0 }} 次
      </p>
      <p v-if="status.audience_pool" class="autonomy-hint" data-testid="autonomy-audience-pool">
        观众池：手上 {{ status.audience_pool.held }} 条（最近窗口 {{ status.audience_pool.recent }} 条，{{ status.audience_pool.senders }} 位发送者）；累计收下 {{ status.audience_pool.counters.accepted ?? 0 }} 条，挡下：{{ poolDrops(status.audience_pool.counters) }}
      </p>
      <p v-if="status.game_agent" class="autonomy-hint" data-testid="autonomy-game-agent">
        <template v-if="status.game_agent.available">游戏代理：这一局在跑（{{ status.game_agent.game_id }}）</template>
        <template v-else>游戏代理：当前没有在跑的一局</template>
      </p>
      <p v-if="status.perception" class="autonomy-hint" data-testid="autonomy-perception">
        <template v-if="!status.perception.available">画面感知：打开了，但没有可抓屏的执行器</template>
        <template v-else>
          画面感知：已抓 {{ status.perception.counters.captures }} 帧，手上有 {{ status.perception.observations }} 条观察
          <template v-if="status.perception.last_error">；最近一次问题：{{ perceptionLabel(status.perception.last_error) }}</template>
        </template>
      </p>

      <div class="autonomy-form">
        <label class="autonomy-field">
          允许时段
          <span class="autonomy-field-inputs">
            <input v-model.number="hoursStart" type="number" min="0" max="23" aria-label="允许开始小时" @keyup.enter="saveHours" />
            <span>至</span>
            <input v-model.number="hoursEnd" type="number" min="0" max="23" aria-label="允许结束小时" @keyup.enter="saveHours" />
            <span>点（本机时间，不含结束点）</span>
          </span>
        </label>
        <button type="button" data-testid="autonomy-save-hours" :disabled="busy" @click="saveHours">保存时段</button>
      </div>

      <div class="autonomy-form">
        <div class="autonomy-field">
          <span>每日预算</span>
          <span class="autonomy-budget-grid">
            <label>调用次数<input v-model="budgetRequests" inputmode="numeric" aria-label="每日调用上限" /></label>
            <label>输入 token<input v-model="budgetInput" inputmode="numeric" aria-label="每日输入上限" /></label>
            <label>输出 token<input v-model="budgetOutput" inputmode="numeric" aria-label="每日输出上限" /></label>
          </span>
          <span class="autonomy-hint">留空表示不改这项；改成 0 = 今天不再新增调用。已发生的消耗不会被退还。</span>
        </div>
        <button type="button" data-testid="autonomy-save-budget" :disabled="busy" @click="saveBudget">保存预算</button>
      </div>

      <div v-if="status.chat_budget" class="autonomy-chat-budget" data-testid="chat-budget">
        <span>今日聊天</span>
        <span v-if="status.chat_budget.today" class="autonomy-chat-budget-today">
          调用 {{ status.chat_budget.today.request_count }}<template v-if="chatLimit('request_count') !== null"> / {{ chatLimit('request_count') }}</template>
          · 输入 {{ status.chat_budget.today.input_tokens }}<template v-if="chatLimit('input_tokens') !== null"> / {{ chatLimit('input_tokens') }}</template>
          · 输出 {{ status.chat_budget.today.output_tokens }}<template v-if="chatLimit('output_tokens') !== null"> / {{ chatLimit('output_tokens') }}</template>
          <template v-if="chatDailyText">（{{ chatDailyText }}）</template>
        </span>
        <span v-else class="muted">还没有记录</span>
      </div>
      <p v-else class="autonomy-hint" data-testid="chat-budget-inert">
        离线档位：不联网、不耗预算。上面的预算只约束她自己的推进。
      </p>

      <p v-if="status.last_event" class="muted" data-testid="autonomy-last-event">
        最近一次决定：{{ status.last_event.enabled ? "开启" : "关闭" }} · {{ status.last_event.allowed_start_hour }}–{{ status.last_event.allowed_end_hour }} 点
      </p>
    </template>
    <p v-else class="muted">正在读取自主状态…</p>
  </section>
</template>

<style scoped>
/* P-289: this grid had no minimum on its own tracks, so it sized to its widest
   child instead of the column it sits in. Measured at 390px: panel right edge 370,
   children painted out to 413, document scrollWidth 413 — 43px of prose outside the
   card, sliced mid-character in the screenshot. A grid item's default min-width is
   auto, which means "as wide as my content wants"; the panel needs the opposite. */
.autonomy-panel { border: 1px solid var(--line-soft); border-radius: 12px; padding: 15px 18px; background: var(--surface-raised); box-shadow: var(--shadow-0); display: grid; grid-template-columns: minmax(0, 1fr); gap: 6px; margin-top: 18px; min-width: 0; }
.autonomy-panel > * { min-width: 0; }
.section-heading { display: flex; justify-content: space-between; align-items: center; }
.section-heading h2 { display: inline-flex; align-items: center; gap: 6px; margin: 0; font-size: 13px; font-weight: 550; }
.autonomy-intro { margin: 4px 0 8px; color: var(--muted); font-size: 12px; line-height: 1.8; }
.autonomy-intro strong { color: inherit; }
.autonomy-switch-row { display: flex; justify-content: space-between; align-items: center; gap: 14px; padding: 11px 0; border-top: 1px solid var(--line-soft); flex-wrap: wrap; }
/* Measured at 390px: the row is 312px wide, the toggle wants 119px plus a 14px gap,
   and the title needs ~234px on one line — 179px is not enough, so 「允许她在允许时段内
   自主推进一步」 broke in half and read like two sentences. The title is a sentence and
   the toggle is a state label: give each its own line at this width. */
/* Measured at 390px with flex-direction: column: the text block stayed 195px wide in a
   312px row and the title broke into THREE lines. The parent .autonomy-panel is a grid,
   and .autonomy-switch-row is one of its items — a column-direction flex container still
   resolves its cross size from its own content unless it is told to fill. align-self
   does that. */
.autonomy-switch-text { min-width: 0; display: grid; gap: 2px; }
.autonomy-switch-row .autonomy-toggle { flex: 0 0 auto; }
@media (max-width: 700px) {
  .autonomy-switch-row { flex-direction: column; align-items: stretch; gap: 8px; }
  .autonomy-switch-text { align-self: stretch; width: 100%; }
  .autonomy-switch-row .autonomy-toggle { align-self: flex-start; }
}
.autonomy-switch-text { display: grid; gap: 3px; }
.autonomy-switch-title { font-size: 13px; }
.autonomy-switch-sub { color: var(--muted); font-size: 11px; }
.autonomy-toggle { border: 1px solid var(--accent-line); border-radius: 8px; padding: 8px 12px; background: var(--accent-soft); color: var(--accent-strong); font-size: 12px; white-space: nowrap; }
.autonomy-toggle[data-state="on"] { border-color: var(--rose-line); background: var(--rose-soft); color: var(--rose-strong); }
.autonomy-blocked { display: flex; justify-content: space-between; gap: 14px; padding: 9px 0; font-size: 12px; border-top: 1px solid var(--line-soft); }
.autonomy-blocked > :last-child { text-align: right; }
.autonomy-chat-budget { display: flex; justify-content: space-between; gap: 14px; padding: 9px 0; font-size: 12px; border-top: 1px solid var(--line-soft); }
.autonomy-chat-budget > :last-child { text-align: right; }
.autonomy-chat-budget-today { color: var(--muted); }
.autonomy-hint { color: var(--muted); font-size: 11px; margin: 4px 0 0; }
.autonomy-form { display: flex; justify-content: space-between; align-items: flex-start; gap: 14px; padding: 11px 0 4px; border-top: 1px solid var(--line-soft); font-size: 12px; flex-wrap: wrap; }
.autonomy-form > .autonomy-field { flex: 1 1 200px; }
.autonomy-field { display: grid; gap: 5px; min-width: 0; }
/* P-289: 「点（本机时间，不含结束点）」 measured w:47 h:80 — five stacked characters —
   because this was an unbreakable inline-flex row that ran out of width and gave the
   trailing sentence whatever was left. Let it wrap, and let the sentence take a whole
   line of its own instead of a column. */
.autonomy-field-inputs { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; color: var(--muted); }
.autonomy-field-inputs > span:last-child { flex: 1 1 100%; }
.autonomy-field input { width: 76px; border: 1px solid var(--line); border-radius: 7px; padding: 7px 9px; background: white; color: inherit; font: inherit; font-size: 12px; }
/* 三列下限 90px 加上标签文字的宽度会在窄屏（390px 下的内容区约 335px）顶出面板：
   改为按可用宽度自动换列，并允许列被压缩（min-width: 0 才让 1fr 小于内容宽度）。 */
.autonomy-budget-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(90px, 1fr)); gap: 8px; }
.autonomy-budget-grid label { display: grid; gap: 3px; min-width: 0; color: var(--muted); }
.autonomy-budget-grid input { width: 100%; min-width: 0; }
.autonomy-form button { align-self: center; border: 1px solid var(--accent-line); border-radius: 8px; padding: 8px 12px; background: var(--accent-soft); color: var(--accent-strong); font-size: 12px; white-space: nowrap; }
.autonomy-error { color: var(--danger); font-size: 12px; margin: 0; }
.muted { color: var(--muted); font-size: 12px; }
</style>
