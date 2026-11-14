<script setup lang="ts">
import { ref } from "vue";
import { CalendarClock } from "@lucide/vue";
import type { TemporalLandmark } from "../composables/useCompanion";

// 「你们一起经历过的事」：the moments the person recorded as shared history
// (temporal-rituals §7). Core keeps them and she can reach them (P-68).
//
// Unlike the meme card this one is NOT hidden when it is empty: the form is
// how a landmark gets recorded in the first place. A card that only appears
// once there is something in it is a card you can never fill.
const props = defineProps<{
  landmarks: TemporalLandmark[];
  busy?: boolean;
  error?: string;
  add: (label: string) => void | Promise<boolean>;
  remove: (landmarkId: string) => void | Promise<boolean>;
}>();

const draft = ref("");

async function submit() {
  const text = draft.value.trim();
  if (!text) return;
  const ok = await props.add(text);
  // Only clear it when the row really landed -- a failed write must not look
  // like a lost sentence.
  if (ok) draft.value = "";
}

// The day is what makes it a landmark rather than a note (temporal-rituals
// §7). Core stamps it; the card only shows the date part.
function day(iso: string) {
  return (iso || "").slice(0, 10);
}
</script>

<template>
  <section class="landmark-card" data-testid="temporal-landmarks">
    <p class="landmark-title"><CalendarClock :size="14" /> 你们一起经历过的事</p>
    <ul v-if="landmarks.length" class="landmark-list" data-testid="temporal-landmark-list">
      <li
        v-for="item in landmarks"
        :key="item.landmark_id"
        class="landmark-item"
        data-testid="temporal-landmark"
      >
        <span class="landmark-text">{{ item.label }}</span>
        <span class="landmark-day">{{ day(item.occurred_at) }}</span>
        <button
          class="landmark-action"
          type="button"
          data-testid="temporal-landmark-remove"
          :disabled="busy"
          @click="remove(item.landmark_id)"
        >收起来</button>
      </li>
    </ul>
    <p v-else class="landmark-empty">还没记下什么。记一件你们一起经历过的事——她接得到。</p>
    <div class="landmark-form">
      <input
        v-model="draft"
        class="landmark-input"
        type="text"
        data-testid="temporal-landmark-input"
        placeholder="记一件一起经历过的事"
        @keyup.enter="submit"
      />
      <button
        class="landmark-action"
        type="button"
        data-testid="temporal-landmark-add"
        :disabled="busy || !draft.trim()"
        @click="submit"
      >记下</button>
    </div>
    <p v-if="error" class="landmark-error" data-testid="temporal-landmark-error">{{ error }}</p>
  </section>
</template>

<style scoped>
.landmark-card { border: 1px solid var(--line-soft); border-radius: 12px; background: var(--surface-soft); margin-bottom: 12px; padding: 9px 13px; flex: none; box-shadow: var(--shadow-0); }
.landmark-title { display: flex; align-items: center; gap: 6px; margin: 0 0 6px; font-size: 12px; color: var(--muted); }
.landmark-list { margin: 0 0 6px; padding: 0; list-style: none; display: grid; gap: 4px; }
.landmark-item { display: flex; align-items: baseline; gap: 7px; font-size: 12px; line-height: 1.6; }
.landmark-text { min-width: 0; overflow-wrap: anywhere; }
.landmark-day { flex: none; font-size: 10px; color: var(--muted); }
.landmark-empty { margin: 0 0 6px; font-size: 11px; color: var(--muted); }
.landmark-form { display: flex; gap: 6px; }
.landmark-input { flex: 1 1 auto; min-width: 0; font-size: 12px; padding: 3px 8px; border: 1px solid var(--line-soft); border-radius: 8px; background: var(--surface-raised); color: inherit; }
.landmark-action { flex: none; font-size: 11px; padding: 2px 10px; border: 1px solid var(--line-soft); border-radius: 8px; background: var(--surface-raised); color: var(--muted); }
.landmark-action:hover:not(:disabled) { background: var(--accent-soft); border-color: var(--accent-line); color: var(--accent-strong); }
.landmark-action:disabled { opacity: 0.6; cursor: default; }
.landmark-error { margin: 6px 0 0; font-size: 11px; color: var(--danger, #b3261e); }
</style>
