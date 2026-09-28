<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { BellRing, Check, RefreshCw, X } from "@lucide/vue";
import type { SendFn } from "./SettingsPanel.vue";

// 11.5: proactive candidates surfaced through the Core gate. The page keeps
// only a view model; acceptance/rejection is a Core decision, never local.
const props = defineProps<{ send: SendFn; authed: boolean }>();

type Candidate = {
  candidate_id: string;
  kind: string;
  reason: string;
  state: string;
  expires_at: string;
};

type GateVerdict = { allowed: boolean; reason: string };

const candidates = ref<Candidate[]>([]);
const verdicts = ref<Record<string, GateVerdict>>({});
const busy = ref(false);
const error = ref("");

const kindLabel = (kind: string) =>
  ({
    ask: "想问你",
    act: "想推进",
    wait: "在等待",
    silence: "安静陪伴",
    care: "关心提醒",
    follow_up: "跟进项目",
    project_follow_up: "跟进项目",
  })[kind] ?? kind;

async function refresh() {
  if (!props.authed || busy.value) return;
  busy.value = true;
  error.value = "";
  try {
    const reply = await props.send("initiative.list", {}, ["initiative.state"]);
    candidates.value =
      (reply.payload.candidates as Candidate[] | undefined) ?? [];
    await arbitrateAll();
  } catch (cause) {
    error.value = String(cause);
  } finally {
    busy.value = false;
  }
}

// The gate decides whether each candidate may surface now; the verdict is
// Core-owned (cooldown/quiet hours/budget), so the page only displays it.
async function arbitrateAll() {
  const next: Record<string, GateVerdict> = {};
  for (const candidate of candidates.value) {
    try {
      const reply = await props.send(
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
  verdicts.value = next;
}

async function decide(candidateId: string, accept: boolean) {
  busy.value = true;
  error.value = "";
  try {
    await props.send(
      "initiative.decide",
      { candidate_id: candidateId, accept },
      ["initiative.state"],
    );
    await refreshListOnly();
  } catch (cause) {
    error.value = String(cause);
  } finally {
    busy.value = false;
  }
}

async function refreshListOnly() {
  const reply = await props.send("initiative.list", {}, ["initiative.state"]);
  candidates.value =
    (reply.payload.candidates as Candidate[] | undefined) ?? [];
  await arbitrateAll();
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
  <section class="initiatives-panel" data-testid="initiatives-panel">
    <header class="initiatives-header">
      <div>
        <span class="eyebrow">INITIATIVES</span>
        <h1>早空的主动提议</h1>
        <p>提议由 Core 的闸门决定何时出现：安静时段、冷却和每日预算都在 Core 判断，不由页面决定。</p>
      </div>
      <button class="icon-button ghost" title="刷新提议" aria-label="刷新提议" :disabled="!authed || busy" @click="refresh">
        <RefreshCw :size="17" />
      </button>
    </header>

    <p v-if="error" class="error" role="alert">{{ error }}</p>

    <div v-if="!candidates.length" class="initiatives-empty" data-testid="initiatives-empty">
      <BellRing :size="28" />
      <p>现在没有待处理的主动提议。早空想开口时会经过闸门，不会打扰你。</p>
    </div>

    <ul v-else class="candidate-list" data-testid="initiative-candidates">
      <li v-for="candidate in candidates" :key="candidate.candidate_id" class="candidate-row" :data-state="verdicts[candidate.candidate_id]?.allowed ? 'allowed' : 'held'">
        <div class="candidate-main">
          <span class="candidate-kind">{{ kindLabel(candidate.kind) }}</span>
          <p class="candidate-reason">{{ candidate.reason }}</p>
          <span v-if="verdicts[candidate.candidate_id] && !verdicts[candidate.candidate_id].allowed" class="candidate-held">
            暂不出现（{{ verdicts[candidate.candidate_id].reason }}）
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
