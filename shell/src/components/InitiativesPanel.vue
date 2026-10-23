<script setup lang="ts">
import { onMounted, watch } from "vue";
import { BellRing, Check, RefreshCw, X } from "@lucide/vue";
import { initiativeKindLabel, initiativeReasonText } from "../composables/useCompanion";
import type { InitiativeCandidate, InitiativeVerdict, StepEvent } from "../composables/useCompanion";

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
  busy: boolean;
  panelError: string;
  refresh: () => Promise<void> | void;
  // The panel ignores the verdict; `unknown` alone would swallow the union and
  // erase the "may be async" contract the caller's promise actually carries.
  decide: (candidateId: string, accept: boolean) => unknown;
}>();

const kindLabel = initiativeKindLabel;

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
      <li v-for="candidate in candidates" :key="candidate.candidate_id" class="candidate-row" :data-state="verdicts[candidate.candidate_id]?.allowed ? 'allowed' : 'held'">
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
.candidate-row { display: flex; justify-content: space-between; align-items: center; gap: 14px; border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px; background: #fff; }
.candidate-row[data-state="allowed"] { border-color: #bdd0c2; background: #f4f9f5; }
.candidate-main { min-width: 0; display: grid; gap: 4px; }
.candidate-kind { color: var(--accent); font-size: 10px; text-transform: uppercase; letter-spacing: .08em; }
.candidate-reason { margin: 0; font-size: 13px; line-height: 1.6; overflow-wrap: anywhere; }
.candidate-held { color: var(--muted); font-size: 10px; }
.candidate-actions { display: flex; gap: 7px; flex: none; }
.accept-button { display: inline-flex; align-items: center; gap: 5px; border: 1px solid #a6c3b2; border-radius: 7px; padding: 7px 12px; background: #eaf3ed; color: #38634e; font-size: 12px; }
.initiatives-empty { display: grid; justify-items: center; gap: 8px; padding: 70px 20px; color: var(--muted); text-align: center; border: 1px dashed #cbd8ce; border-radius: 10px; }
.initiatives-empty p { margin: 0; font-size: 12px; }
.error { color: #a2535f; font-size: 12px; }
</style>
