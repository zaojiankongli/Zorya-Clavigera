<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import type { AdminRequest } from "./useAdminSession";
import { errorText, statusEntries, type StatusRow } from "./format";

const props = defineProps<{
  request: AdminRequest;
  authed: boolean;
  summaryId: string;
  title: string;
  commandType: string;
  pendingPanel: string;
}>();

const rows = ref<StatusRow[]>([]);
const loadError = ref<string | null>(null);
const loaded = ref<boolean>(false);
const loading = ref<boolean>(false);

async function load(): Promise<void> {
  if (!props.authed) return;
  loading.value = true;
  loadError.value = null;
  try {
    rows.value = statusEntries(await props.request(props.commandType));
    loaded.value = true;
  } catch (cause) {
    loadError.value = props.commandType + " 读取失败：" + errorText(cause);
  }
  loading.value = false;
}

function onRefresh(): void {
  void load();
}

watch(
  () => props.authed,
  (ready) => {
    if (ready) void load();
  },
);
onMounted(() => {
  if (props.authed) void load();
});
</script>

<template>
  <section class="admin-summary" data-admin-readonly-summary :data-admin-summary-id="summaryId">
    <div class="admin-summary-head">
      <h2>{{ title }}</h2>
      <code>{{ commandType }}</code>
      <button type="button" class="ghost" data-admin-refresh :disabled="!authed || loading" @click="onRefresh">刷新</button>
    </div>
    <p v-if="loadError" class="error" role="alert" :data-admin-summary-error="summaryId">{{ loadError }}</p>
    <template v-else-if="loaded">
      <dl class="admin-summary-rows">
        <div v-for="row in rows" :key="row.key" class="admin-summary-row">
          <dt>{{ row.key }}</dt>
          <dd>{{ row.text }}</dd>
        </div>
      </dl>
      <p v-if="!rows.length" class="muted">应答里没有可展示的字段。</p>
    </template>
    <p v-else class="muted">等待读取 {{ commandType }}。</p>
    <div class="admin-summary-pending" data-admin-summary-pending>
      <span class="muted">{{ pendingPanel }} 需要大量运行时 props，本轮只展示 {{ commandType }} 的只读摘要；完整操作面板留出入口，尚未接入。</span>
      <button type="button" disabled :data-admin-entry="pendingPanel">完整面板待接入</button>
    </div>
  </section>
</template>

<style scoped>
.admin-summary { padding: 18px 20px; border: 1px solid var(--line); border-radius: var(--radius-l); background: var(--surface); box-shadow: var(--shadow-0); }
.admin-summary-head { display: flex; align-items: baseline; gap: 12px; margin-bottom: 12px; }
.admin-summary-head h2 { margin: 0; font-size: var(--text-md); font-weight: 600; }
.admin-summary-head code { font-size: var(--text-xs); color: var(--faint); }
.admin-summary-head button { margin-left: auto; }
.admin-summary-rows { margin: 0 0 12px; display: grid; gap: 6px; }
.admin-summary-row { display: flex; justify-content: space-between; gap: 14px; padding: 6px 0; border-bottom: 1px solid var(--line-soft); font-size: var(--text-sm); }
.admin-summary-row dt { color: var(--muted); overflow-wrap: anywhere; }
.admin-summary-row dd { margin: 0; text-align: right; overflow-wrap: anywhere; }
.admin-summary-pending { display: flex; align-items: center; justify-content: space-between; gap: 14px; flex-wrap: wrap; padding-top: 12px; border-top: 1px dashed var(--line-strong); }
.admin-summary-pending .muted { margin: 0; }
.muted { color: var(--muted); font-size: var(--text-sm); line-height: 1.7; }
.error { color: var(--danger); font-size: var(--text-sm); }
</style>
