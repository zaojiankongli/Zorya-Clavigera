<script setup lang="ts">
import { computed } from "vue";
import { Laugh } from "@lucide/vue";
import type { CultureMeme } from "../composables/useCompanion";

// 「你记下的梗」：you declare one with 「记住这个梗：……」 and Core keeps it.
//
// The card says exactly what is true: these are the ones YOU established, and
// the count is how often it has been used since. They are not yet "ours" --
// that needs both sides to use one (shared-culture §4), and until then the
// card must not say otherwise.
const props = defineProps<{
  memes: CultureMeme[];
  busy?: boolean;
  error?: string;
  retire: (itemId: string) => void;
}>();

// A meme is OURS once she has used it too (shared-culture §4: it takes both
// sides). Until then it is the one YOU established -- the card says exactly
// that, and does not put words in her mouth.
const ours = computed(() => props.memes.filter((meme) => meme.status === "shared"));
const yours = computed(() => props.memes.filter((meme) => meme.status !== "shared"));
</script>

<template>
  <section v-if="memes.length || error" class="meme-card" data-testid="culture-memes">
    <p v-if="error" class="meme-error" data-testid="culture-memes-error">{{ error }}</p>
    <p v-if="ours.length" class="meme-title"><Laugh :size="14" /> 我们的梗</p>
    <ul v-if="ours.length" class="meme-list" data-testid="culture-meme-ours">
      <li v-for="meme in ours" :key="meme.item_id" class="meme-item" data-testid="culture-meme">
        <span class="meme-text">{{ meme.text }}</span>
        <span v-if="meme.times_used" class="meme-count">用过 {{ meme.times_used }} 次</span>
        <button
          class="meme-action"
          type="button"
          data-testid="culture-meme-retire"
          :disabled="busy"
          @click="retire(meme.item_id)"
        >收起来</button>
      </li>
    </ul>
    <p v-if="yours.length" class="meme-title meme-title-second">你记下的梗</p>
    <ul v-if="yours.length" class="meme-list" data-testid="culture-meme-yours">
      <li v-for="meme in yours" :key="meme.item_id" class="meme-item" data-testid="culture-meme">
        <span class="meme-text">{{ meme.text }}</span>
        <span v-if="meme.times_used" class="meme-count">用过 {{ meme.times_used }} 次</span>
        <button
          class="meme-action"
          type="button"
          data-testid="culture-meme-retire"
          :disabled="busy"
          @click="retire(meme.item_id)"
        >收起来</button>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.meme-error { margin: 0 0 6px; font-size: 11px; color: var(--danger, #b3261e); }
.meme-card { border: 1px solid var(--line-soft); border-radius: 12px; background: var(--surface-soft); margin-bottom: 12px; padding: 9px 13px; flex: none; box-shadow: var(--shadow-0); }
.meme-title { display: flex; align-items: center; gap: 6px; margin: 0 0 6px; font-size: 12px; color: var(--muted); }
.meme-list { margin: 0; padding: 0; list-style: none; display: grid; gap: 4px; }
.meme-item { display: flex; align-items: baseline; gap: 7px; font-size: 12px; line-height: 1.6; }
.meme-text { min-width: 0; overflow-wrap: anywhere; }
.meme-title-second { margin-top: 6px; }
.meme-count { flex: none; font-size: 10px; color: var(--muted); }
.meme-action { flex: none; font-size: 11px; padding: 2px 8px; border: 1px solid var(--line-soft); border-radius: 8px; background: var(--surface-raised); color: var(--muted); }
.meme-action:hover:not(:disabled) { background: var(--accent-soft); border-color: var(--accent-line); color: var(--accent-strong); }
.meme-action:disabled { opacity: 0.6; cursor: default; }
</style>
