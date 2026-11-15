<script setup lang="ts">
import { computed, ref } from "vue";
import { ChevronDown, ChevronUp, NotebookPen } from "@lucide/vue";
import { DIARY_KIND_RECORD, type DiaryEntry } from "../composables/useCompanion";
import type { SendFn } from "./SettingsPanel.vue";
import { errorSentence } from "../lib/userFacingError";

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
  // P-191: the card could only show 今天 plus the recent list; asking for one particular
  // day needs a read of that day, so the card gets the sender.
  send: SendFn;
  entries: DiaryEntry[];
  today: DiaryEntry | null;
  error?: string;
  refresh: () => Promise<void>;
}>();

const expanded = ref(false);

// P-244: write today's page on request. Offline this is the RECORD page (P-209),
// which says so itself -- asking for a page must not pretend she found the words.
// P-254: what Core answered, readable from the DOM. A button that does nothing must be
// distinguishable from one whose answer was "nothing to write".
const lastWrite = ref<string | null>(null);

// P-344: and readable by the PERSON, not only by the DOM. Measured 2026-10-29: with
// nothing recorded today, pressing the button leaves the card exactly as it was --
// Core answers `written: false`, the data attribute records it, and the person is left
// looking at a button that appears to do nothing. The card already had the honest
// sentence for it (the empty state below); this makes the answer use the same words
// instead of silently keeping them to itself.
const writeNote = ref<string | null>(null);

async function writeNow() {
  // P-256: a marker set BEFORE any await: if this never appears, the handler
  // did not run at all -- which is a different bug from a request that failed.
  lastWrite.value = JSON.stringify({ started: true });
  writeNote.value = null;
  busy.value = true;
  try {
    const reply = await props.send("diary.write", {}, ["diary.state"]);
    // Keep it small and factual: whether a page was written, and what kind it was.
    const written = (reply.payload as { written?: boolean }).written ?? null;
    lastWrite.value = JSON.stringify({
      type: reply.type,
      written,
      kind: (reply.payload as { kind?: string | null }).kind ?? null,
    });
    await props.refresh();
    if (written === false) {
      // Not an error and not a page: the day had nothing she would write about.
      writeNote.value = "今天没有值得写下来的事，她没有写。";
    }
  } catch (cause) {
    // P-255: a rejected request must be readable too. Without this the
    // promise rejected into nothing and the card looked simply inert.
    lastWrite.value = JSON.stringify({ error: errorSentence(cause) });
  } finally {
    busy.value = false;
  }
}
const busy = ref(false);

// P-191: reading one particular day. The answer is Core's, never a local guess: an
// unknown day answers entry: null, which is the honest "she did not write it".
const dayQuery = ref("");
const dayEntry = ref<DiaryEntry | null>(null);
const dayAsked = ref(false);
const dayError = ref("");

async function loadDay() {
  const day = dayQuery.value.trim();
  dayError.value = "";
  if (!day) {
    dayError.value = "先选一个日期。";
    return;
  }
  busy.value = true;
  try {
    const reply = await props.send("diary.get", { day }, ["diary.state"]);
    dayEntry.value = (reply.payload.entry as DiaryEntry | null) ?? null;
    dayAsked.value = true;
  } catch (cause) {
    dayError.value = errorSentence(cause);
  } finally {
    busy.value = false;
  }
}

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
  <section class="diary-card" data-testid="diary-card" :data-diary-last-write="lastWrite">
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

    <div v-if="expanded" class="diary-detail" data-testid="diary-detail">
      <p v-if="error" class="diary-error" role="alert">{{ error }}</p>

      <!-- P-209: a page written without a model is a RECORD, and says so. Letting it pass
           as her prose would be the one thing the diary must never do. -->
      <p v-if="today && today.source_kind === DIARY_KIND_RECORD" class="diary-record-note" data-testid="diary-record-note">
        这一页只是记录：今天没有可用的模型，她没有写，是她今天做过的事。
      </p>
      <article v-if="today" class="diary-entry" data-testid="diary-today" :data-source-kind="today.source_kind">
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
      <p v-if="!today" class="diary-write" :data-diary-busy="busy ? 'true' : 'false'">
        <button type="button" class="small" :disabled="busy"
          data-testid="diary-write-now" @click="writeNow">写今天这一页</button>
        <span class="muted small">离线时这一页只是记录，不是她写的。</span>
      </p>
      <!-- P-344: the answer to the button, in words. Without this an answer of
           "nothing to write today" changed nothing on the card, so the person had no
           way to tell a working button from a broken one. -->
      <p v-if="!today && writeNote" class="muted small" data-testid="diary-write-answer">
        {{ writeNote }}
      </p>
      <p v-if="!today && !entries.length" class="muted" data-testid="diary-empty">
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

      <div class="diary-day" data-testid="diary-get">
        <input
          v-model="dayQuery"
          type="date"
          class="diary-day-input"
          aria-label="看哪一天"
          data-testid="diary-get-day"
        />
        <button class="diary-action" data-testid="diary-get-submit" :disabled="busy" @click="loadDay">看那天</button>
      </div>
      <p v-if="dayError" class="diary-error" role="alert" data-testid="diary-get-error">{{ dayError }}</p>
      <article v-if="dayAsked && dayEntry" class="diary-entry past" data-testid="diary-get-entry">
        <p class="diary-head">{{ dayEntry.day }} · {{ dayEntry.stage }} · {{ dayEntry.mood }}</p>
        <p v-for="(para, i) in paragraphs(dayEntry.content)" :key="i" class="diary-text">{{ para }}</p>
      </article>
      <p v-else-if="dayAsked" class="muted" data-testid="diary-get-empty">那天她没写。</p>

      <button class="diary-action" data-testid="diary-refresh" :disabled="busy" @click="reload">
        再看看
      </button>
    </div>
  </section>
</template>

<style scoped>
.diary-record-note { margin: 6px 0 2px; font-size: 11px; color: var(--muted); }
.diary-day { display: flex; gap: 6px; align-items: center; margin: 6px 0; }
.diary-day-input { font: inherit; font-size: 12px; padding: 2px 6px; border: 1px solid var(--line-soft); border-radius: 8px; background: var(--surface-raised); color: inherit; }
.diary-card { border: 1px solid var(--line-soft); border-radius: 12px; background: var(--surface-raised); overflow: hidden; box-shadow: var(--shadow-0); }
.diary-toggle { display: flex; align-items: center; gap: 8px; width: 100%; padding: 8px 10px; border: 0; border-radius: 0; background: none; color: inherit; text-align: left; cursor: pointer; }
.diary-toggle:hover { background: var(--accent-faint); }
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
.diary-action { justify-self: start; font-size: 11px; padding: 3px 9px; border: 1px solid var(--line-soft); border-radius: 8px; background: var(--surface-raised); }
.diary-action:hover:not(:disabled) { background: var(--accent-soft); border-color: var(--accent-line); }
.diary-action:disabled { opacity: 0.6; cursor: default; }
.muted { color: var(--muted); font-size: 12px; margin: 0; }
</style>
