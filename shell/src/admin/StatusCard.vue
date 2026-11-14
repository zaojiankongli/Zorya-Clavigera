<script setup lang="ts">
import { computed } from "vue";
import { formatScalar, statusEntries } from "./format";

const props = defineProps<{
  label: string;
  statusKey: string;
  value: unknown;
}>();

const missing = computed(() => props.value === null || props.value === undefined);
const rows = computed(() => statusEntries(props.value));
const scalar = computed(() => formatScalar(props.value));
</script>

<template>
  <article class="status-card" data-admin-status-card :data-admin-status="statusKey">
    <h3 class="status-card-label">{{ label }}</h3>
    <p v-if="missing" class="status-card-missing" data-admin-status-missing>未接入</p>
    <dl v-else-if="rows.length" class="status-card-rows">
      <div v-for="row in rows" :key="row.key" class="status-card-row">
        <dt>{{ row.key }}</dt>
        <dd>{{ row.text }}</dd>
      </div>
    </dl>
    <p v-else class="status-card-scalar">{{ scalar }}</p>
  </article>
</template>

<style scoped>
.status-card { padding: 14px 16px; border: 1px solid var(--line); border-radius: var(--radius-m); background: var(--surface); box-shadow: var(--shadow-0); min-width: 0; }
.status-card-label { margin: 0 0 10px; font-size: var(--text-sm); color: var(--accent-strong); font-weight: 600; overflow-wrap: anywhere; }
.status-card-missing { margin: 0; font-size: var(--text-md); color: var(--muted); }
.status-card-scalar { margin: 0; font-size: var(--text-lg); color: var(--ink); overflow-wrap: anywhere; }
.status-card-rows { margin: 0; display: grid; gap: 6px; }
.status-card-row { display: flex; justify-content: space-between; gap: 12px; font-size: var(--text-sm); }
.status-card-row dt { color: var(--muted); overflow-wrap: anywhere; }
.status-card-row dd { margin: 0; color: var(--ink); text-align: right; overflow-wrap: anywhere; }
</style>
