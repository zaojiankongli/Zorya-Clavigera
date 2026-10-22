<script setup lang="ts">
import { computed, ref } from "vue";
import { ChevronDown, ChevronUp, NotebookPen } from "@lucide/vue";
import type { DiaryEntry } from "../composables/useCompanion";

// P-111 / audit G-09: the diary's surface in the main window.
//
// What the card may say is bounded by what Core holds: it renders the entry as
// stored (the prose is hers, the header tags are the readings it was written
// under) and never invents a page. The empty state is a fact, not a spinner:
// 「她还没写过」 means the day had nothing recorded, or she has not written yet.
//
// The card starts folded. A diary is not a news feed; it is there for the
// person who wants to read it.
const props = defineProps<{
  entries: DiaryEntry[];
  today: DiaryEntry | null;
  error?: string;
  refresh: () => Promise<void>;
}>();

const expanded = ref(false);
const busy = ref(false);

const summary = computed(() => {
  if (props.today) return `她今天写了日记（${props.today.day}）`;
  const past = props.entries.length;
  if (past) return `她写过 ${past} 篇日记`;
  return "她的日记";
});

// 「今天」 is already its own block; the list is the days before it.
const earlier = computed(() =>
  props.entries.filter((entry) => entry.day !== props.today?.day),
);

function paragraphs(content: string): string[] {
  return content
    .split(/\n\s*\n/)
    .map((part) => part.trim())
    .filter(Boolean);
}

async function reload() {
  if (busy.value) return;
  busy.value = true;
  try {
    await props.refresh();
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <section class="diary-card" data-testid="diary-card">
    <button
      class="diary-toggle"
      data-testid="diary-summary"
      :aria-expanded="expanded"
      @click="expanded = !expanded; if (expanded) reload()"
    >
      <NotebookPen :size="14" />
      <span class="diary-summary-text">{{ summary }}</span>
      <component :is="expanded ? ChevronUp : ChevronDown" :size="14" />
    </button>

    <div v-if="expanded" class="diary-detail">
      <p v-if="error" class="diary-error" role="alert">{{ error }}</p>

      <article v-if="today" class="diary-entry" data-testid="diary-today">
        <p class="diary-head">
          {{ today.day }} · {{ today.stage }} · {{ today.mood }}
          <span v-if="today.activity && today.activity !== '—'"> · {{ today.activity }}</span>
        </p>
        <p v-for="(para, i) in paragraphs(today.content)" :key="i" class="diary-text">{{ para }}</p>
        <p v-if="today.anchors.length" class="diary-anchors">记着的：{{ today.anchors.join("、") }}</p>
      </article>
      <!-- The empty state says WHY there is no page: an empty day is honestly
           empty (the writer refuses to invent one), so "not written yet" is the
           truthful sentence -- not "loading" and not a made-up entry. -->
      <p v-else-if="!entries.length" class="muted" data-testid="diary-empty">
        她还没写过日记。今天没有值得写下来的事，她就不写。
      </p>

      <section v-if="earlier.length" class="diary-group">
        <p class="diary-group-title">以前写的</p>
        <article
          v-for="item in earlier"
          :key="item.id"
          class="diary-entry past"
          data-testid="diary-entry"
        >
          <p class="diary-head">{{ item.day }} · {{ item.stage }} · {{ item.mood }}</p>
          <p v-for="(para, i) in paragraphs(item.content)" :key="i" class="diary-text">{{ para }}</p>
        </article>
      </section>

      <button class="diary-action" data-testid="diary-refresh" :disabled="busy" @click="reload">
        再看看
      </button>
    </div>
  </section>
</template>

<style scoped>
.diary-card { border: 1px solid var(--line); border-radius: 12px; background: var(--surface, #fff); }
.diary-toggle { display: flex; align-items: center; gap: 8px; width: 100%; padding: 8px 10px; border: 0; background: none; color: inherit; text-align: left; cursor: pointer; }
.diary-summary-text { flex: 1; min-width: 0; font-size: 12px; }
.diary-detail { display: grid; gap: 10px; padding: 0 10px 10px; }
.diary-entry { display: grid; gap: 6px; }
.diary-head { margin: 0; font-size: 11px; color: var(--muted); }
.diary-text { margin: 0; font-size: 12px; line-height: 1.7; overflow-wrap: anywhere; }
.diary-anchors { margin: 0; font-size: 11px; color: var(--muted); }
.diary-group { display: grid; gap: 8px; border-top: 1px dashed var(--line); padding-top: 8px; }
.diary-group-title { margin: 0; font-size: 11px; color: var(--muted); }
.diary-entry.past .diary-text { font-size: 11px; opacity: 0.9; }
.diary-error { margin: 0; font-size: 11px; color: var(--danger, #a33); }
.diary-action { justify-self: start; font-size: 11px; padding: 3px 9px; border: 1px solid var(--line); border-radius: 8px; background: var(--surface, #fff); }
.diary-action:disabled { opacity: 0.6; cursor: default; }
.muted { color: var(--muted); font-size: 12px; margin: 0; }
</style>
