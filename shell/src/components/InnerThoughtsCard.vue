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
}>();

const expanded = ref(false);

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
  const held = props.thoughts.length;
  const told = props.shared.length;
  if (held && told) return `她记着 ${held} 句，已经说过 ${told} 句`;
  if (held) return `她记着 ${held} 句`;
  if (told) return `她已经说过 ${told} 句`;
  return "她心里的话";
});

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
    v-if="thoughts.length || shared.length"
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

      <p v-if="!thoughts.length && !shared.length" class="muted">
        她现在没有瞒着你的心事。
      </p>
    </div>
  </section>
</template>

<style scoped>
.inner-card { border: 1px solid var(--line); border-radius: 10px; background: var(--surface-soft, #f7faf7); margin-bottom: 12px; flex: none; }
.inner-toggle { width: 100%; display: flex; align-items: center; gap: 8px; padding: 9px 13px; background: transparent; color: inherit; font-size: 12px; text-align: left; }
.inner-summary-text { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.inner-detail { padding: 2px 13px 10px; display: grid; gap: 8px; }
.inner-group { display: grid; gap: 6px; }
.inner-group-title { margin: 0; font-size: 11px; color: var(--muted); }
.inner-item { display: grid; gap: 3px; justify-items: start; }
.inner-text { margin: 0; font-size: 12px; line-height: 1.6; overflow-wrap: anywhere; }
.inner-time { margin: 0; font-size: 11px; color: var(--muted); }
.inner-error { margin: 0; font-size: 11px; color: var(--danger, #a33); }
.inner-note { font-size: 10px; color: var(--muted); border: 1px dashed var(--line); border-radius: 8px; padding: 2px 7px; }
.inner-action { font-size: 11px; padding: 3px 9px; border: 1px solid var(--line); border-radius: 8px; background: var(--surface, #fff); }
.inner-action.muted { color: var(--muted); }
.inner-action:disabled { opacity: 0.6; cursor: default; }
.muted { color: var(--muted); }
</style>
