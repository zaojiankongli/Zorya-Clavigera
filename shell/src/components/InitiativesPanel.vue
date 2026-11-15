<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { BellRing, Check, RefreshCw, X } from "@lucide/vue";
import { initiativeKindLabel, initiativeReasonText, initiativeSilenceText } from "../composables/useCompanion";
import type { InitiativeCandidate, InitiativeSilence, InitiativeVerdict, InitiativeWould, StepEvent } from "../composables/useCompanion";

// 11.5/B5: proactive candidates surfaced through the Core gate. This panel used
// to call useCompanion() itself, so one window held two composable instances:
// two WebSockets, two 2.5s core_status polls, two message histories and two
// speak-watches over separate `spoken` sets — the same reply was synthesized
// twice and the second clearUtterances() cut the first playback off. The parent
// now owns the single instance per window and passes its state down as props;
// this file is a pure view over them. Windows still do not share state (the
// float bubble is its own window with its own instance), so accepting a
// candidate is reflected immediately only in the window that clicked it.
// Acceptance/rejection is a Core decision, never local.
const props = defineProps<{
  authed: boolean;
  candidates: InitiativeCandidate[];
  decided: InitiativeCandidate[];
  steps: StepEvent[];
  verdicts: Record<string, InitiativeVerdict>;
  // Why nothing was said today (P-244). Null while the first read is in flight.
  silence: InitiativeSilence | null;
  busy: boolean;
  panelError: string;
  refresh: () => Promise<void> | void;
  // The panel ignores the verdict; `unknown` alone would swallow the union and
  // erase the "may be async" contract the caller's promise actually carries.
  decide: (candidateId: string, accept: boolean) => unknown;
  // 开口模式与「本会说什么」（Super-agent record-only 借题）：模式归 Core。
  mode: string | null;
  // 回包字段带兜底：旧版 Core / fail-soft 分支可能不带 would，
// 模板直接 .length 会把整个面板打白。
would?: InitiativeWould[];
  setMode: (mode: string) => unknown;
}>();

const kindLabel = initiativeKindLabel;

// 开口模式（Super-agent record-only 借题）：模式归 Core，壳只读写。
const modeChoices: { mode: string; label: string }[] = [
  { mode: "speak", label: "正常开口" },
  { mode: "record_only", label: "只记录" },
  { mode: "off", label: "不开口" },
];

// 模式切换的 pending 视觉：请求飞行期间目标 chip 显示保存中状态（deferred
// 清单的浅层 UX 项）。本地 ref 只在面板内使用；busy 来自父级（请求飞行）。
const pendingMode = ref("");
async function saveMode(mode: string) {
  if (pendingMode.value) return;
  pendingMode.value = mode;
  try {
    await props.setMode(mode);
  } finally {
    pendingMode.value = "";
  }
}

function shortTime(at: string): string {
  const when = new Date(at);
  return Number.isNaN(when.getTime())
    ? ""
    : when.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
}

// What happened to the step a proposal was about. The proposal carries the
// project_id / next_step_id it refers to, and the steps Core reports carry the
// phase -- so "已采纳" can be followed by "她已经开始做了" instead of silence.
const PHASE_TEXT: Record<string, string> = {
  queued: "排队中",
  dispatched: "执行中",
  running: "执行中",
  succeeded: "已完成",
  failed: "失败了",
  cancelled: "已取消",
  interrupted: "被打断",
};

function linkedStep(candidate: InitiativeCandidate): StepEvent | undefined {
  const payload = candidate.payload;
  if (!payload) return undefined;
  if (payload.next_step_id) {
    const exact = props.steps.find((step) => step.step_id === payload.next_step_id);
    if (exact) return exact;
  }
  if (payload.project_id) {
    return props.steps.find((step) => step.project_id === payload.project_id);
  }
  return undefined;
}

function followUpText(candidate: InitiativeCandidate): string {
  if (candidate.state !== "accepted") return "先不";
  const step = linkedStep(candidate);
  if (!step) return "已采纳 · 还在等时机";
  const phase = PHASE_TEXT[step.phase] ?? step.phase;
  // The raw reason_code is Core's internal diagnosis ("tool_denied"), and a
  // code in the user's face is the system talking about itself. The phase
  // says what happened; the detail lives in the project view and the log.
  return `已开始做 · ${phase}`;
}

watch(
  () => props.authed,
  (authed) => {
    if (authed) void props.refresh();
  },
);
onMounted(() => {
  if (props.authed) void props.refresh();
});
</script>

<template>
  <section class="initiatives-panel" data-testid="initiatives-panel">
    <header class="initiatives-header">
      <div>
        <span class="eyebrow">INITIATIVES</span>
        <h1>她想说的话</h1>
        <p>她想开口时会先挑时机：该安静的时候、你刚说过话、或者今天说得已经够多，她就先不说。</p>
      </div>
      <button class="icon-button ghost" title="刷新提议" aria-label="刷新提议" :disabled="!authed || busy" @click="refresh">
        <RefreshCw :size="17" />
      </button>
    </header>

    <p v-if="panelError" class="error" role="alert">{{ panelError }}</p>

    <!-- 开口模式（Super-agent record-only 借题）：正常开口 / 只记录 / 不开口。
         只记录模式评估并记下「本会说什么」，不发送、不占额度。 -->
    <div class="initiatives-mode" data-testid="initiative-mode">
      <span class="muted">开口模式：</span>
      <button
        v-for="choice in modeChoices"
        :key="choice.mode"
        type="button"
        class="mode-chip"
        :class="{ active: mode === choice.mode, saving: pendingMode === choice.mode }"
        :data-testid="'initiative-mode-' + choice.mode"
        :aria-pressed="mode === choice.mode"
        :disabled="!authed || busy"
        @click="saveMode(choice.mode)"
      >{{ choice.label }}</button>
    </div>
    <ul v-if="(would ?? []).length" class="initiatives-would" data-testid="initiative-would">
      <li v-for="row in would" :key="row.at + row.initiative_id">
        <span class="muted">{{ shortTime(row.at) }}</span> 本会说：{{ row.line }}
      </li>
    </ul>

    <!-- Why she stayed quiet (P-244). It sits ABOVE the empty state on purpose:
         when the list is empty this block is the entire answer, and an empty
         state that only says "nothing" was the defect -- "she had nothing to
         say", "you have not spoken yet" and "the app was never open" all looked
         identical. -->
    <div v-if="silence" class="initiatives-silence" data-testid="initiative-silence">
      <!-- Plain v-if chain, not nested template blocks: several gates read this
           file by slicing to the first closing tag, and an inner one truncates
           everything they inspect -- the raw-code gate then failed against a
           panel whose later half it could not see. -->

      <!-- Core 派生的两行带 data-source="core"：e2e 断言结构信号，
           与用户文案解耦（e2e 选择器纪律）。兜底行没有这个属性。 -->
      <p
        v-if="silence.last"
        class="silence-line"
        data-testid="initiative-silence-last"
        data-source="core"
      >最近一次没开口：{{ initiativeSilenceText(silence.last.reason) }}</p>
      <p
        v-else-if="silence.spoken_today"
        class="silence-line"
        data-testid="initiative-silence-last"
        data-source="core"
      >今天她主动开过 {{ silence.spoken_today }} 次口。</p>
      <p v-else class="silence-line" data-testid="initiative-silence-last">今天还没到开口的时候。</p>
      <!-- 跨日时 Core 把 reasons/last/spoken_today 全部清空，上面那行是通用
           兜底句，与旧日期无关；这里只说今天的记录还没开始。 -->
      <p v-if="silence.recorded_day && silence.recorded_day !== silence.day" class="silence-note">
        今天的记录还没开始。
      </p>
      <ul v-if="silence.reasons?.length" class="silence-reasons">
        <li v-for="row in silence.reasons ?? []" :key="row.reason">
          <span>{{ initiativeSilenceText(row.reason) }}</span>
          <span class="silence-count">{{ row.count }} 次</span>
        </li>
      </ul>
    </div>

    <div v-if="!candidates.length && !decided.length" class="initiatives-empty" data-testid="initiatives-empty">
      <BellRing :size="28" />
      <p>现在没有她想说的话。她想开口时会先挑时机，不会一直打扰你。</p>
    </div>

    <!-- The proposals already answered. They used to vanish the moment you
         decided, so the panel showed nothing afterwards and the decision left no
         trace -- the same defect class as a goal that disappears when it is done. -->
    <ul v-if="decided.length" class="candidate-list decided" data-testid="initiative-decided">
      <li v-for="item in decided" :key="item.candidate_id" class="candidate-row" :data-state="item.state">
        <div class="candidate-main">
          <span class="candidate-kind">{{ kindLabel(item.kind) }}</span>
          <p class="candidate-reason">{{ item.reason }}</p>
          <span class="candidate-held" data-testid="initiative-follow-up">{{ followUpText(item) }}</span>
        </div>
      </li>
    </ul>

    <ul v-if="candidates.length" class="candidate-list" data-testid="initiative-candidates">
      <li v-for="candidate in candidates" :key="candidate.candidate_id" class="candidate-row" :data-state="verdicts[candidate.candidate_id] ? (verdicts[candidate.candidate_id].allowed ? 'allowed' : 'held') : 'unknown'">
        <div class="candidate-main">
          <span class="candidate-kind">{{ kindLabel(candidate.kind) }}</span>
          <p class="candidate-reason">{{ candidate.reason }}</p>
          <span v-if="verdicts[candidate.candidate_id] && !verdicts[candidate.candidate_id].allowed" class="candidate-held">
            暂不出现（{{ initiativeReasonText(verdicts[candidate.candidate_id].reason) }}）
          </span>
        </div>
        <div class="candidate-actions">
          <button class="accept-button" title="接受提议" aria-label="接受提议" :disabled="busy" @click="decide(candidate.candidate_id, true)">
            <Check :size="15" />接受
          </button>
          <button class="icon-button ghost" title="拒绝提议" aria-label="拒绝提议" :disabled="busy" @click="decide(candidate.candidate_id, false)">
            <X :size="15" />
          </button>
        </div>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.initiatives-panel { display: grid; gap: 20px; }
.initiatives-header { display: flex; justify-content: space-between; gap: 20px; align-items: flex-start; }
.initiatives-header h1 { font-size: 25px; font-weight: 500; margin: 9px 0 7px; }
.initiatives-header p { color: var(--muted); font-size: 12px; margin: 0; line-height: 1.7; }
.candidate-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 9px; }
.candidate-row { display: flex; justify-content: space-between; align-items: center; gap: 14px; border: 1px solid var(--line-soft); border-radius: 12px; padding: 14px 16px; background: var(--surface-raised); box-shadow: var(--shadow-0); }
.candidate-row[data-state="allowed"] { border-color: var(--accent-line); background: var(--accent-faint); }
.candidate-main { min-width: 0; display: grid; gap: 4px; }
.candidate-kind { color: var(--accent); font-size: 10px; text-transform: uppercase; letter-spacing: .08em; }
.candidate-reason { margin: 0; font-size: 13px; line-height: 1.6; overflow-wrap: anywhere; }
.candidate-held { color: var(--muted); font-size: 10px; }
.candidate-actions { display: flex; gap: 7px; flex: none; }
.accept-button { display: inline-flex; align-items: center; gap: 5px; border: 1px solid var(--accent-line); border-radius: 8px; padding: 7px 12px; background: var(--accent-soft); color: var(--accent-strong); font-size: 12px; }
.initiatives-silence { display: grid; gap: 8px; border: 1px solid var(--line-soft); border-radius: 12px; padding: 13px 16px; background: var(--surface-soft); }
/* 开口模式三档与「本会说什么」列表：选中态跟随 GoalCard 的 goal-segment。 */
.initiatives-mode { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.mode-chip { font-size: 11px; padding: 2px 10px; border-radius: 999px; border: 1px solid var(--line); background: transparent; color: var(--muted); cursor: pointer; }
.mode-chip.active { border-color: var(--accent); color: var(--accent-strong); background: var(--accent-soft); }
.mode-chip:disabled { opacity: .55; cursor: default; }
/* 保存中的目标 chip：呼吸边框表达「请求飞行中」，与 disabled 的整体变灰区分。 */
.mode-chip.saving { animation: mode-saving 1s ease-in-out infinite; }
@keyframes mode-saving { 50% { border-color: var(--accent); } }
.initiatives-would { list-style: none; margin: 10px 0 0; padding: 10px 12px; display: grid; gap: 6px; border: 1px dashed var(--line); border-radius: 10px; }
.initiatives-would li { font-size: 12px; line-height: 1.6; }
.silence-line { margin: 0; font-size: 12px; color: var(--muted); }
.silence-note { margin: 0; font-size: 11px; color: var(--muted); }
.silence-reasons { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: 6px 14px; }
.silence-reasons li { display: inline-flex; gap: 6px; align-items: baseline; font-size: 11px; color: var(--muted); }
.silence-count { color: var(--accent); font-size: 10px; }
.initiatives-empty { display: grid; justify-items: center; gap: 8px; padding: 70px 20px; color: var(--muted); text-align: center; border: 1px dashed var(--line-strong); border-radius: 12px; }
.initiatives-empty p { margin: 0; font-size: 12px; }
.error { color: var(--danger); font-size: 12px; }
</style>
