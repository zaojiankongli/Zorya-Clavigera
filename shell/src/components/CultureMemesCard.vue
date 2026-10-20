<script setup lang="ts">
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
  retire: (itemId: string) => void;
}>();
</script>

<template>
  <section v-if="memes.length" class="meme-card" data-testid="culture-memes">
    <p class="meme-title"><Laugh :size="14" /> 你记下的梗</p>
    <ul class="meme-list">
      <li v-for="meme in memes" :key="meme.item_id" class="meme-item" data-testid="culture-meme">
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
.meme-card { border: 1px solid var(--line); border-radius: 10px; background: var(--surface-soft, #f7faf7); margin-bottom: 12px; padding: 9px 13px; flex: none; }
.meme-title { display: flex; align-items: center; gap: 6px; margin: 0 0 6px; font-size: 12px; color: var(--muted); }
.meme-list { margin: 0; padding: 0; list-style: none; display: grid; gap: 4px; }
.meme-item { display: flex; align-items: baseline; gap: 7px; font-size: 12px; line-height: 1.6; }
.meme-text { min-width: 0; overflow-wrap: anywhere; }
.meme-count { flex: none; font-size: 10px; color: var(--muted); }
.meme-action { flex: none; font-size: 11px; padding: 2px 8px; border: 1px solid var(--line); border-radius: 8px; background: var(--surface, #fff); color: var(--muted); }
.meme-action:disabled { opacity: 0.6; cursor: default; }
</style>
