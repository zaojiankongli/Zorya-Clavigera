<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { ChevronDown, ChevronUp, Sparkles } from "@lucide/vue";
import type { StepEvent } from "../composables/useCompanion";
import type { SendFn } from "./SettingsPanel.vue";
import { errorSentence } from "../lib/userFacingError";

// D2.2: one light card for "what has she actually been doing". Not a feed of
// everything Core knows — the projects view keeps the full record; this card
// answers "最近有没有真实进展" in one glance and stays quiet otherwise (§14.5:
// 安静/无新产物 is a normal state, not a loading spinner).
const props = defineProps<{
  send: SendFn;
  authed: boolean;
  steps: StepEvent[];
  // 进展读取失败的说明；空串表示读成功（或还没读过）。
  stepsError?: string;
}>();

type CompanionProject = {
  project_id: string;
  title: string;
  next_step: string | null;
  status: string;
  updated_at: string;
};

const expanded = ref(false);
const companionProject = ref<CompanionProject | null>(null);
// 读失败与「她还没有自己的事」是两件事：把前者说成后者等于替她编一个事实。
const projectError = ref("");

const latestDone = computed(() => props.steps.find((step) => step.phase === "succeeded") ?? null);
const latestAny = computed(() => props.steps[0] ?? null);

// Her day, in her words. The card used to read like a run monitor ("最近一步
// 已完成"), which is how the system talks about itself; the user is asking
// what SHE has been doing, so the sentence names her.
const summary = computed(() => {
  if (latestDone.value) {
    const at = latestDone.value.ended_at?.replace("T", " ").slice(5, 16) ?? "";
    return `她刚做完一件事 · ${at}`;
  }
  if (latestAny.value) return `她手头的事：${stepState(latestAny.value.phase)}`;
  if (props.stepsError) return "她的进展没读出来";
  if (companionProject.value) return "事情定了，她还没动手";
  if (projectError.value) return "她的事没读出来";
  return "她还没开始";
});

const stepState = (phase: string) =>
  ({ succeeded: "已完成", failed: "失败了", cancelled: "已取消", interrupted: "被打断" })[phase] ?? "进行中";

// D2.6's category projection: only a committed contribution may read 已发生 —
// INV-05 puts the artifact in the same transaction as the revision, so a
// succeeded step is exactly that. The next step is 计划; planned is never
// shown as done. 声明/假设 have no row on this card, so no placeholder chip.
const category = (step: StepEvent | null) => (step?.phase === "succeeded" ? "已发生" : null);

async function loadProject() {
  if (!props.authed) return;
  try {
    // The single most recently updated companion project is enough for one
    // line of "what's next"; the projects view holds the whole list.
    const reply = await props.send(
      "project.list",
      { owner: "companion" },
      ["project.state"],
    );
    const rows = (reply.payload.projects as CompanionProject[] | undefined) ?? [];
    companionProject.value = rows[0] ?? null;
    projectError.value = "";
  } catch (cause) { projectError.value = errorSentence(cause); }
}

watch(
  () => props.authed,
  (authed) => {
    if (authed) void loadProject();
  },
);
// The list is capped at 8 entries (useCompanion keeps `[step, ...rest].slice(0, 8)`),
// so once the cap is reached `steps.length` stops changing and this watch never
// fired again: the card kept showing the project's OLD next_step forever. The
// head step's identity is what actually moves when a new step arrives.
watch(
  () => `${props.steps[0]?.step_id ?? ""}:${props.steps[0]?.phase ?? ""}:${props.steps.length}`,
  () => void loadProject(),
);
onMounted(() => void loadProject());
</script>

<template>
  <section class="recent-card" data-testid="recent-card">
    <button
      class="recent-toggle"
      data-testid="recent-summary"
      :data-state="latestDone ? 'done' : 'idle'"
      :aria-expanded="expanded"
      @click="expanded = !expanded"
    >
      <Sparkles :size="14" />
      <span class="recent-summary-text">{{ summary }}</span>
      <span v-if="category(latestDone)" class="recent-cat">{{ category(latestDone) }}</span>
      <span v-if="companionProject" class="recent-project">{{ companionProject.title }}</span>
      <component :is="expanded ? ChevronUp : ChevronDown" :size="14" />
    </button>
    <div v-if="expanded" class="recent-detail">
      <p v-if="projectError" class="muted" role="alert" data-testid="recent-project-error">{{ projectError }}</p>
      <p v-if="stepsError" class="muted" role="alert" data-testid="recent-steps-error">{{ stepsError }}</p>
      <template v-if="latestAny">
        <p>她刚做完的<span v-if="category(latestDone)" class="recent-cat">{{ category(latestDone) }}</span>：{{ stepState(latestAny.phase) }}</p>
        <p v-if="companionProject?.next_step" data-testid="recent-next">她接下来想做<span class="recent-cat">计划</span>：{{ companionProject.next_step }}</p>
        <p v-else-if="companionProject">她还没写下接下来要做什么。</p>
      </template>
      <p v-else class="muted">
        {{ companionProject ? "事情已经定下了，等她或你迈出第一步。" : "等她有了自己的事，实际进展会出现在这里——她没做过的事，她不会说有。" }}
      </p>
    </div>
  </section>
</template>

<style scoped>
.recent-card { border: 1px solid var(--line-soft); border-radius: 12px; background: var(--surface-soft); margin-bottom: 12px; flex: none; overflow: hidden; box-shadow: var(--shadow-0); }
.recent-toggle { width: 100%; display: flex; align-items: center; gap: 8px; padding: 9px 13px; border: 0; border-radius: 0; background: transparent; color: inherit; font-size: 12px; text-align: left; }
.recent-toggle:hover { background: var(--accent-faint); }
.recent-summary-text { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.recent-project { color: var(--muted); font-size: 11px; white-space: nowrap; }
.recent-cat { flex: none; border: 1px solid var(--line-soft); border-radius: 6px; padding: 0 5px; font-size: 10px; color: var(--accent-strong); background: var(--surface-raised); }
.recent-detail { padding: 2px 13px 10px; display: grid; gap: 5px; font-size: 12px; color: var(--muted); }
.recent-detail p { margin: 0; line-height: 1.6; overflow-wrap: anywhere; }
.muted { color: var(--muted); }
</style>
