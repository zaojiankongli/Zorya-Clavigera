<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { CalendarClock, Heart } from "@lucide/vue";
import type { SendFn } from "./SettingsPanel.vue";

// companion-life-slice §1/§2: one quiet card for HER side of the
// relationship -- what her day looks like (phase from her own workday /
// override) and what stage we are (朋友/挚友/..., named, never a score).
// Display-only: the override editor stays out until the interaction design
// settles; today the card answers "她现在在干嘛、我们是什么关系".
const props = defineProps<{ send: SendFn; authed: boolean; snapshot?: { life?: LifeStatus; stage?: string | null; needs?: NeedsView | null } | null }>();

type LifeStatus = {
  phase: string;
  summary: string;
  override: string | null;
  workday: { start: string; end: string };
  interests: { id: string; label: string; kind: string; strength: number }[];
};
type Relationship = { stage?: string };
type NeedsView = {
  needs?: { need_id: string; label: string; level_band: string; direction: string }[];
  significant_lines?: string[];
};

const life = ref<LifeStatus | null>(null);
const stage = ref<string | null>(null);
const significantNeeds = ref<{ need_id: string; label: string; level_band: string }[]>([]);

// §A3: the pushed snapshot wins when present (Core's change-detected fact);
// the pull stays as bootstrap and as the fallback when no heartbeat runs.
watch(
  () => props.snapshot,
  (snap) => {
    if (!snap) return;
    if (snap.life) life.value = snap.life;
    if (snap.stage !== undefined) stage.value = snap.stage ?? null;
    if (snap.needs) significantNeeds.value = (snap.needs.needs ?? []).filter((n) => n.level_band !== "neutral");
  },
  { deep: true },
);

const phaseLabel = (phase: string) =>
  ({
    working: "工作时段",
    overtime: "还在收尾",
    resting: "休息中",
    off_duty: "周末",
    vacation: "休假",
    sick_leave: "病假",
    personal_leave: "事假",
    busy: "在忙",
  })[phase] ?? phase;

const stageLine = (s: string | null) =>
  s === "默契" ? "我们已经很有默契" : s ? `我们是${s}` : "";

async function load() {
  if (!props.authed) return;
  try {
    const reply = await props.send("life.status", {}, ["life.state"]);
    life.value = (reply.payload.life as LifeStatus | undefined) ?? null;
  } catch { /* quiet card; absent data is not an error the user needs */ }
  try {
    const rel = await props.send("relationship.get", {}, ["relationship.state"]);
    stage.value = (rel.payload.relationship as Relationship | undefined)?.stage ?? null;
  } catch { stage.value = null; }
}

watch(() => props.authed, (authed) => { if (authed) void load(); });
onMounted(() => void load());
</script>

<template>
  <section v-if="life" class="life-card" data-testid="life-card">
    <div class="life-row" data-testid="life-phase">
      <CalendarClock :size="14" />
      <span class="life-phase">{{ life.override ?? phaseLabel(life.phase) }}</span>
      <span class="life-summary">{{ life.summary }}</span>
    </div>
    <div v-if="stage" class="life-row" data-testid="life-stage">
      <Heart :size="14" />
      <span>{{ stageLine(stage) }}</span>
    </div>
    <div v-if="life.interests.length" class="life-row interests" data-testid="life-interests">
      <span class="muted">她的兴趣：</span>
      <span
        v-for="interest in life.interests.slice(0, 4)"
        :key="interest.id"
        class="life-chip"
      >{{ interest.label }}</span>
    </div>
    <div v-if="significantNeeds.length" class="life-row interests" data-testid="life-needs">
      <span class="muted">她近期在意：</span>
      <span
        v-for="need in significantNeeds.slice(0, 3)"
        :key="need.need_id"
        class="life-chip need"
      >{{ need.label }}{{ need.level_band === "high" ? "偏高" : "偏低" }}</span>
    </div>
  </section>
</template>

<style scoped>
.life-card { border: 1px solid var(--line); border-radius: 10px; background: var(--surface-soft, #f7faf7); margin-bottom: 12px; padding: 9px 13px; display: grid; gap: 6px; font-size: 12px; flex: none; }
.life-row { display: flex; align-items: center; gap: 8px; min-width: 0; }
.life-phase { flex: none; border: 1px solid var(--line); border-radius: 6px; padding: 0 5px; font-size: 10px; color: var(--accent, #38634e); background: var(--surface, #fff); }
.life-summary { color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.interests { flex-wrap: wrap; row-gap: 4px; }
.life-chip { border: 1px solid var(--line); border-radius: 6px; padding: 0 6px; font-size: 10px; color: var(--muted); background: var(--surface, #fff); }
.life-chip.need { color: var(--accent, #38634e); }
.muted { color: var(--muted); }
</style>
