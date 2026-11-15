<script setup lang="ts">
import { onMounted, ref } from "vue";
import { AtSign } from "@lucide/vue";
import type { SendFn } from "./SettingsPanel.vue";
import { errorSentence } from "../lib/userFacingError";

// P-119 / audit G-03: the last piece of "the address follows the relationship"
// is the person's own choice. Chat already works (saying 「叫我小策」 writes a
// name fact), but there was no entrance anywhere else -- so "custom name" only
// existed if one particular conversation happened to say it.
//
// This card is an ENTRANCE, not a second source of truth: it writes the same
// name fact through Core, reads it back through the same resolver the prompt
// uses, and says so in the copy -- a later chat correction still wins.
const props = defineProps<{ send: SendFn; authed: boolean }>();

const current = ref<string | null>(null);
const draft = ref("");
const busy = ref(false);
const error = ref("");
const saved = ref("");

async function load() {
  if (!props.authed) return;
  try {
    const reply = await props.send("relationship.call_name.get", {}, ["relationship.call_name"]);
    current.value = (reply.payload.name as string | null) ?? null;
    draft.value = current.value ?? "";
  } catch (cause) {
    error.value = errorSentence(cause);
  }
}

async function save() {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  saved.value = "";
  try {
    const reply = await props.send(
      "relationship.call_name.set",
      { name: draft.value },
      ["relationship.call_name"],
    );
    current.value = (reply.payload.name as string | null) ?? null;
    draft.value = current.value ?? "";
    saved.value = "记住了。";
  } catch (cause) {
    error.value = errorSentence(cause);
  } finally {
    busy.value = false;
  }
}

onMounted(load);
</script>

<template>
  <section v-if="authed" class="address-card" data-testid="address-card">
    <div class="address-head">
      <AtSign :size="14" />
      <span class="address-title">她怎么叫你</span>
      <span v-if="current" class="address-current">{{ current }}</span>
    </div>
    <p class="address-note">
      她平时会用这个名字。不想用了，就在聊天里跟她说一声——那个会覆盖这里。
    </p>
    <form class="address-form" @submit.prevent="save">
      <input
        v-model="draft"
        class="address-input"
        data-testid="address-input"
        maxlength="16"
        placeholder="比如：小策"
        aria-label="她怎么叫你"
      />
      <button
        type="submit"
        class="address-save"
        data-testid="address-save"
        :disabled="busy || !draft.trim()"
      >
        记住
      </button>
    </form>
    <p v-if="error" class="address-error" role="alert">{{ error }}</p>
    <p v-if="saved" class="address-saved" data-testid="address-saved">{{ saved }}</p>
  </section>
</template>

<style scoped>
.address-card { border: 1px solid var(--line-soft); border-radius: 12px; background: var(--surface-raised); padding: 8px 10px; display: grid; gap: 6px; margin-bottom: 12px; box-shadow: var(--shadow-0); }
.address-head { display: flex; align-items: center; gap: 8px; }
.address-title { flex: 1; min-width: 0; font-size: 12px; }
.address-current { font-size: 12px; color: var(--muted); }
.address-note { margin: 0; font-size: 11px; color: var(--muted); line-height: 1.6; }
.address-form { display: flex; gap: 6px; }
.address-input { flex: 1; min-width: 0; font-size: 12px; padding: 4px 8px; border: 1px solid var(--line-soft); border-radius: 8px; background: var(--surface-raised); color: inherit; }
.address-save { font-size: 11px; padding: 3px 10px; border: 1px solid var(--line-soft); border-radius: 8px; background: var(--surface-raised); color: inherit; }
.address-save:hover:not(:disabled) { background: var(--accent-soft); border-color: var(--accent-line); }
.address-save:disabled { opacity: 0.6; cursor: default; }
.address-error { margin: 0; font-size: 11px; color: var(--danger, #a33); }
.address-saved { margin: 0; font-size: 11px; color: var(--muted); }
</style>
