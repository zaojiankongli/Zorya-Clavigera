<script setup lang="ts">
import { computed, ref } from "vue";
import { ChevronDown, ChevronUp, LockOpen } from "@lucide/vue";
import type { InnerThought } from "../composables/useCompanion";

// P-33: the first surface for what she holds back.
//
// Two rules shape it. First, the private space is HERS: the lines are her own
// words, captured from her replies, and the card never invents a thought. The
// user may look (inner-life §4 allows asking to see her private self), but the
// card opens EMPTY by default -- her private space is not dumped on the page.
//
// Second, the card is quiet when there is nothing: no thoughts, no card. The
// app's discipline is that a normal state needs no spinner and no panel.
const props = defineProps<{
  thoughts: InnerThought[];
  shared: InnerThought[];
  busy?: boolean;
  error?: string;
  share: (thoughtId: string) => Promise<void>;
  hide: (thoughtId: string) => Promise<void>;
  // Forget one of hers (inner-life §10: the delete entrance). Only the
  // private half can go: what she already said stays said.
  forget: (thoughtId: string) => Promise<void>;
  // Whether she keeps her private thoughts at all (inner-life §11). The person
  // can close her private space; then she stops keeping new things and
  // nothing uses what she already kept. It does not erase what she kept.
  enabled: boolean;
  setEnabled: (enabled: boolean) => Promise<void>;
}>();

const expanded = ref(false);

// Deleting is not a one-click gesture: the first click asks, the second one
// does it. A private space the person cannot empty is a drawer they have to
// live with.
const confirmForgetId = ref<string | null>(null);
function askForget(thoughtId: string) {
  confirmForgetId.value = thoughtId;
}
async function doForget(thoughtId: string) {
  confirmForgetId.value = null;
  await props.forget(thoughtId);
}

// The times are stored in UTC; the card shows the local clock so 「今天」
// means the same here as in the chat.
const clockOf = (at: string) => {
  const when = new Date(at);
  return Number.isNaN(when.getTime())
    ? ""
    : when.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
};

// What the card says must be TRUE of what it holds. These lines are ones SHE
// said and marked as her own note ("我先记一下…"), so calling them "还没说的"
// would claim more than we know. "她自己记下的" says exactly what it is.
const summary = computed(() => {
  if (!props.enabled) return "她不再记新的了";
  const held = props.thoughts.length;
  const told = props.shared.length;
  if (held && told) return `她记着 ${held} 句，已经说过 ${told} 句`;
  if (held) return `她记着 ${held} 句`;
  if (told) return `她已经说过 ${told} 句`;
  return "她心里的话";
});

// The card stays reachable even when she keeps nothing: the switch is the way
// back, and a switch you cannot find is not a switch. (The rule itself lives in
// the template, so the gate that reads the template can pin it.)

async function act(thoughtId: string, action: (id: string) => Promise<void>) {
  if (props.busy) return;
  try {
    await action(thoughtId);
  } catch {
    /* the card says it in place; Core keeps the truth either way */
  }
}
</script>

<template>
  <section
    v-if="thoughts.length || shared.length || !enabled"
    class="inner-card"
    data-testid="inner-card"
  >
    <button
      class="inner-toggle"
      data-testid="inner-summary"
      :aria-expanded="expanded"
      @click="expanded = !expanded"
    >
      <LockOpen :size="14" />
      <span class="inner-summary-text">{{ summary }}</span>
      <component :is="expanded ? ChevronUp : ChevronDown" :size="14" />
    </button>

    <div v-if="expanded" class="inner-detail">
      <p v-if="error" class="inner-error" role="alert">{{ error }}</p>

      <!-- The switch: her private space is hers, and closing it is the
           person's choice (inner-life §11). It stops the keeping and the
           using; what she already kept stays here, because looking at her
           private self is not the right to rewrite it (§4). -->
      <div class="inner-switch-row">
        <span class="inner-switch-label">保留她的心里话</span>
        <button
          class="inner-action"
          type="button"
          data-testid="inner-space-toggle"
          :aria-pressed="enabled"
          :disabled="busy"
          @click="setEnabled(!enabled)"
        >{{ enabled ? "不保留" : "重新保留" }}</button>
      </div>
      <p v-if="!enabled" class="inner-note">
        她不再记新的了，也不会拿心里话主动来找你。已经记下的还在这儿。
      </p>

      <section v-if="thoughts.length" class="inner-group">
        <p class="inner-group-title">她自己记下的</p>
        <article
          v-for="item in thoughts"
          :key="item.thought_id"
          class="inner-item"
          data-testid="inner-thought"
        >
          <!-- A redacted thought (its sources are gone) must SAY so: an empty
               line would read as "she has nothing to say" instead of "that one
               can no longer be read". -->
          <p class="inner-text">{{ item.redacted ? "那句已经不能看了" : item.content }}</p>
          <p class="inner-time">{{ clockOf(item.created_at) }}</p>
          <!-- A half-written draft is readable but NOT publishable: the spec
               says a truncated draft must not be fed back as a finished product
               (it would read as her finished utterance). So the button is gone
               for a draft, and the truth is stated instead. -->
          <span v-if="item.kind === 'draft'" class="inner-note">还没写完</span>
          <button
            v-else
            class="inner-action"
            data-testid="inner-share"
            :disabled="busy"
            @click="act(item.thought_id, share)"
          >
            读给我听
          </button>
          <button
            v-if="confirmForgetId !== item.thought_id"
            class="inner-action muted"
            type="button"
            data-testid="inner-forget"
            :disabled="busy"
            @click="askForget(item.thought_id)"
          >删掉</button>
          <template v-else>
            <button
              class="inner-action"
              type="button"
              data-testid="inner-forget-confirm"
              :disabled="busy"
              @click="doForget(item.thought_id)"
            >真的删掉</button>
            <button
              class="inner-action muted"
              type="button"
              data-testid="inner-forget-cancel"
              @click="confirmForgetId = null"
            >先不</button>
          </template>
        </article>
      </section>

      <section v-if="shared.length" class="inner-group">
        <p class="inner-group-title">她已经说过的</p>
        <article
          v-for="item in shared"
          :key="item.thought_id"
          class="inner-item shared"
          data-testid="inner-shared"
        >
          <p class="inner-text">{{ item.redacted ? "那句已经不能看了" : item.content }}</p>
          <p class="inner-time">{{ clockOf(item.created_at) }}</p>
          <button
            class="inner-action muted"
            data-testid="inner-hide"
            :disabled="busy"
            @click="act(item.thought_id, hide)"
          >
            收回
          </button>
        </article>
      </section>

      <p v-if="!thoughts.length && !shared.length && enabled" class="muted">
        她现在没有瞒着你的心事。
      </p>
    </div>
  </section>
</template>

<style scoped>
.inner-card { border: 1px solid var(--line-soft); border-radius: 12px; background: var(--surface-soft); margin-bottom: 12px; flex: none; overflow: hidden; box-shadow: var(--shadow-0); }
.inner-toggle { width: 100%; display: flex; align-items: center; gap: 8px; padding: 9px 13px; border: 0; border-radius: 0; background: transparent; color: inherit; font-size: 12px; text-align: left; }
.inner-toggle:hover { background: var(--accent-faint); }
.inner-summary-text { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.inner-detail { padding: 2px 13px 10px; display: grid; gap: 8px; }
.inner-group { display: grid; gap: 6px; }
.inner-group-title { margin: 0; font-size: 11px; color: var(--muted); }
.inner-item { display: grid; gap: 3px; justify-items: start; }
.inner-text { margin: 0; font-size: 12px; line-height: 1.6; overflow-wrap: anywhere; }
.inner-time { margin: 0; font-size: 11px; color: var(--muted); }
.inner-error { margin: 0; font-size: 11px; color: var(--danger, #a33); }
.inner-switch-row { display: flex; align-items: center; gap: 8px; }
.inner-switch-label { flex: 1; min-width: 0; font-size: 12px; }
.inner-note { font-size: 10px; color: var(--muted); border: 1px dashed var(--line-strong); border-radius: 8px; padding: 2px 7px; }
.inner-action { font-size: 11px; padding: 3px 9px; border: 1px solid var(--line-soft); border-radius: 8px; background: var(--surface-raised); }
.inner-action:hover:not(:disabled) { background: var(--accent-soft); border-color: var(--accent-line); }
.inner-action.muted { color: var(--muted); }
.inner-action:disabled { opacity: 0.6; cursor: default; }
.muted { color: var(--muted); }
</style>
