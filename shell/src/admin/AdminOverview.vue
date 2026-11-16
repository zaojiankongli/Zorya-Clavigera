<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import type { AdminRequest } from "./useAdminSession";
import { errorText, formatScalar, statusEntries } from "./format";
import StatusCard from "./StatusCard.vue";

const props = defineProps<{ request: AdminRequest; authed: boolean }>();

const health = ref<Record<string, unknown> | null>(null);
const autonomy = ref<Record<string, unknown> | null>(null);
const healthError = ref<string | null>(null);
const autonomyError = ref<string | null>(null);
const loading = ref<boolean>(false);

// 概览要读的七个自主状态字段，顺序固定，便于状态卡片稳定定位。
const AUTONOMY_KEYS = [
  "broadcast",
  "broadcast_sync",
  "broadcast_alerts",
  "live_story",
  "songbook",
  "song_driver",
  "link",
] as const;

const providerRows = computed(() => statusEntries(health.value?.providers));
const modelProfile = computed(() => formatScalar(health.value?.model_profile));
const coreVersion = computed(() => formatScalar(health.value?.core_version));
const dbOk = computed(() => health.value?.db_ok === true);
const autonomyCards = computed(() =>
  AUTONOMY_KEYS.map((key) => ({ key, value: autonomy.value?.[key] ?? null })),
);

async function load(): Promise<void> {
  if (!props.authed) return;
  loading.value = true;
  healthError.value = null;
  autonomyError.value = null;
  try {
    health.value = await props.request("health.get");
  } catch (cause) {
    healthError.value = "health.get 读取失败：" + errorText(cause);
  }
  try {
    autonomy.value = await props.request("autonomy.status");
  } catch (cause) {
    autonomyError.value = "autonomy.status 读取失败：" + errorText(cause);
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
  <div class="admin-overview" data-admin-overview>
    <div class="admin-overview-bar">
      <p class="muted">两块读数都来自 Core 的只读命令，打开概览时拉取一次。</p>
      <button type="button" data-admin-refresh :disabled="!authed || loading" @click="onRefresh">刷新读数</button>
    </div>
    <p v-if="!authed" class="muted" data-admin-overview-waiting>等待 Core 连接建立后再读取。</p>

    <section class="admin-overview-block" data-admin-overview-health>
      <div class="admin-overview-heading"><h2>服务健康</h2><code>health.get</code></div>
      <p v-if="healthError" class="error" role="alert" data-admin-health-error>{{ healthError }}</p>
      <template v-else-if="health">
        <div class="admin-overview-grid">
          <StatusCard label="数据库" status-key="db_ok" :value="health.db_ok" />
          <StatusCard label="模型档位" status-key="model_profile" :value="health.model_profile" />
          <StatusCard label="Core 版本" status-key="core_version" :value="health.core_version" />
          <StatusCard label="运行状态" status-key="status" :value="health.status" />
        </div>
        <p class="muted" :data-admin-db-ok="dbOk ? 'true' : 'false'">数据库判定：{{ dbOk ? "正常" : "异常" }} · 模型档位 {{ modelProfile }} · Core {{ coreVersion }}</p>
        <div class="admin-provider-grid" data-admin-providers>
          <div v-for="row in providerRows" :key="row.key" class="admin-provider-row" :data-admin-provider="row.key">
            <span class="admin-provider-key">{{ row.key }}</span>
            <span class="muted">{{ row.text }}</span>
          </div>
          <p v-if="!providerRows.length" class="muted">providers 字段没有内容</p>
        </div>
      </template>
      <p v-else class="muted">尚未读到服务健康数据。</p>
    </section>

    <section class="admin-overview-block" data-admin-overview-autonomy>
      <div class="admin-overview-heading"><h2>她的自主状态</h2><code>autonomy.status</code></div>
      <p v-if="autonomyError" class="error" role="alert" data-admin-autonomy-error>{{ autonomyError }}</p>
      <div v-else-if="autonomy" class="admin-overview-grid">
        <StatusCard
          v-for="card in autonomyCards"
          :key="card.key"
          :label="card.key"
          :status-key="card.key"
          :value="card.value"
        />
      </div>
      <p v-else class="muted">尚未读到自主状态数据。</p>
    </section>
  </div>
</template>

<style scoped>
.admin-overview { display: grid; gap: 22px; }
.admin-overview-bar { display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap; }
.admin-overview-bar p { margin: 0; }
.admin-overview-block { padding: 20px 22px; border: 1px solid var(--line); border-radius: var(--radius-l); background: var(--surface); box-shadow: var(--shadow-1); }
.admin-overview-heading { display: flex; align-items: baseline; gap: 12px; margin-bottom: 16px; }
.admin-overview-heading h2 { margin: 0; font-size: var(--text-lg); font-weight: 600; }
.admin-overview-heading code { font-size: var(--text-xs); color: var(--faint); }
.admin-overview-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 12px; }
.admin-provider-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); gap: 8px; margin-top: 16px; }
.admin-provider-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 8px 12px; border: 1px solid var(--line-soft); border-radius: var(--radius-s); background: var(--surface-soft); font-size: var(--text-sm); }
.admin-provider-key { font-weight: 600; color: var(--accent-strong); }
.muted { margin: 0; }
</style>
