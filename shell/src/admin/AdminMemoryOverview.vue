<script setup lang="ts">
import { computed } from "vue";
import StatusCard from "./StatusCard.vue";
import {
  memoryTypeLabel,
  scopeLabel,
  type MemoryDistribution,
  type MemoryProviderStatus,
  type MemoryScopeCount,
  type MemoryTypeCount,
} from "./memoryData";

// 记忆系统的只读读数：provider、条目与事件、作用域/类型分布、策略快照与不变量。
// provider 卡片读 memory.provider_status；类型分布读 autonomy.status（provider_status
// 只返回作用域分布，这一点在块下面写明）。
const props = defineProps<{
  authed: boolean;
  status: MemoryProviderStatus | null;
  statusLoading: boolean;
  statusError: string;
  distribution: MemoryDistribution | null;
  distributionLoading: boolean;
  distributionError: string;
}>();

const healthState = computed<string>(() => {
  if (props.status === null) return "unknown";
  if (props.status.provider === null) return "absent";
  if (props.status.healthy === null) return "unknown";
  return props.status.healthy ? "healthy" : "unhealthy";
});

const healthText = computed<string>(() => {
  if (props.status === null) return "健康状态未返回";
  // 没有 provider 与「provider 报不健康」是两件事：前者还没有接上，不能读成故障。
  if (props.status.provider === null) return "没有记忆 provider";
  if (props.status.healthy === null) return "健康状态未返回";
  return props.status.healthy ? "健康" : "异常";
});

const policyVersion = computed<string | null>(() => {
  if (props.status === null || props.status.policy === null) return null;
  return props.status.policy.version === "" ? "未标注" : props.status.policy.version;
});

const policyRules = computed(() => props.status?.policy?.rules ?? []);

const scopeCounts = computed<MemoryScopeCount[]>(() => props.status?.byScope ?? []);
const scopeTotal = computed<number>(() =>
  scopeCounts.value.reduce((total, row) => total + row.count, 0),
);

const typeCounts = computed<MemoryTypeCount[]>(() => props.distribution?.byType ?? []);
const typeTotal = computed<number>(() =>
  typeCounts.value.reduce((total, row) => total + row.count, 0),
);

function percentText(count: number, total: number): string {
  if (total <= 0) return "0%";
  return Math.round((count / total) * 100) + "%";
}

// 至少给一条可见的底宽，否则 1 条会被画成 0 宽度，读起来像「没有」。
function barWidth(count: number, total: number): string {
  if (total <= 0) return "0%";
  return Math.max(3, Math.round((count / total) * 100)) + "%";
}
</script>

<template>
  <section class="memory-overview" data-memory-overview>
    <p v-if="!authed" class="muted" data-memory-waiting>等待 Core 连接建立后再读取。</p>
    <template v-else>
      <p v-if="statusError" class="error" role="alert" data-memory-status-error>{{ statusError }}</p>
      <p v-if="statusLoading && status === null" class="muted" data-memory-status-loading>
        正在读取记忆 provider 状态…
      </p>
      <p
        v-if="!statusLoading && status === null && statusError === ''"
        class="muted"
        data-memory-status-pending
      >尚未读取记忆 provider 状态。</p>

      <template v-if="status !== null">
        <p v-if="statusLoading || statusError !== ''" class="muted memory-stale" data-memory-status-stale>
          以下为上一次成功读取的读数。
        </p>
        <div class="memory-cards">
          <article class="memory-card memory-card-provider" data-memory-provider>
            <h3 class="memory-card-label">记忆 provider</h3>
            <p class="memory-provider-name" data-memory-provider-name>
              {{ status.provider === null ? "未接入" : status.provider }}
            </p>
            <p class="memory-health" :data-memory-health="healthState">
              <span class="status-dot" :class="{ online: status.healthy === true }"></span>
              {{ healthText }}
            </p>
            <code class="memory-card-source">memory.provider_status</code>
          </article>
          <StatusCard label="活动条目" status-key="items" :value="status.items" />
          <StatusCard label="记忆事件" status-key="events" :value="status.events" />
          <StatusCard label="策略版本" status-key="policy_version" :value="policyVersion" />
        </div>

        <section class="memory-block" data-memory-distribution>
          <div class="memory-block-head">
            <h3>分布</h3>
            <code class="memory-block-source">memory.provider_status · autonomy.status</code>
          </div>
          <div class="memory-distribution-grid">
            <div class="memory-distribution" data-memory-scope-distribution>
              <h4>按作用域</h4>
              <ul v-if="scopeCounts.length" class="memory-bars">
                <li v-for="row in scopeCounts" :key="row.scope" class="memory-bar-row" :data-scope="row.scope">
                  <span class="memory-bar-label">{{ scopeLabel(row.scope) }}</span>
                  <span class="memory-bar-track">
                    <span class="memory-bar-fill" :style="{ width: barWidth(row.count, scopeTotal) }"></span>
                  </span>
                  <span class="memory-bar-value" :data-count="row.count">
                    {{ row.count }} 条 · {{ percentText(row.count, scopeTotal) }}
                  </span>
                </li>
              </ul>
              <p v-else-if="status.items === 0" class="muted" data-memory-scope-empty>还没有记忆。</p>
              <p v-else class="muted">Core 没有返回作用域分布。</p>
            </div>

            <div class="memory-distribution" data-memory-type-distribution>
              <h4>按类型</h4>
              <p v-if="distributionError" class="error" data-memory-type-error>{{ distributionError }}</p>
              <p v-else-if="distribution === null" class="muted" data-memory-type-pending>
                {{ distributionLoading ? "正在读取类型分布…" : "尚未读回类型分布。" }}
              </p>
              <ul v-else-if="typeCounts.length" class="memory-bars">
                <li v-for="row in typeCounts" :key="row.type" class="memory-bar-row" :data-type="row.type">
                  <span class="memory-bar-label">{{ memoryTypeLabel(row.type) }}</span>
                  <span class="memory-bar-track">
                    <span class="memory-bar-fill" :style="{ width: barWidth(row.count, typeTotal) }"></span>
                  </span>
                  <span class="memory-bar-value" :data-count="row.count">
                    {{ row.count }} 条 · {{ percentText(row.count, typeTotal) }}
                  </span>
                </li>
              </ul>
              <p v-else-if="distribution.items === 0" class="muted" data-memory-type-empty>还没有记忆。</p>
              <p v-else class="muted">Core 没有返回类型分布。</p>
            </div>
          </div>
          <p class="memory-source-note">
            类型分布、已遗忘与检索痕迹来自 <code>autonomy.status</code>；
            <code>memory.provider_status</code> 只返回作用域分布。
          </p>
          <dl v-if="distribution !== null" class="memory-extra-readings" data-memory-extra-readings>
            <div class="memory-extra-row">
              <dt>已遗忘</dt>
              <dd data-memory-forgotten>{{ distribution.forgotten === null ? "未记录" : distribution.forgotten }}</dd>
            </div>
            <div class="memory-extra-row">
              <dt>检索痕迹</dt>
              <dd data-memory-traces>{{ distribution.traces === null ? "未记录" : distribution.traces }}</dd>
            </div>
          </dl>
        </section>

        <section class="memory-block" data-memory-policy>
          <div class="memory-block-head">
            <h3>策略快照</h3>
            <code class="memory-block-source">memory.provider_status</code>
          </div>
          <p v-if="status.policy === null" class="muted" data-memory-policy-missing>
            当前 provider 没有返回策略快照。
          </p>
          <template v-else>
            <p class="muted">
              版本 <code>{{ policyVersion }}</code>，共 {{ policyRules.length }} 条规则。
            </p>
            <ul v-if="policyRules.length" class="memory-rules">
              <li v-for="rule in policyRules" :key="rule.id" class="memory-rule" :data-memory-rule="rule.id">
                <code class="memory-rule-id">{{ rule.id }}</code>
                <span class="memory-rule-description">{{ rule.description === "" ? "Core 没有给出说明。" : rule.description }}</span>
              </li>
            </ul>
            <p v-else class="muted">策略快照里没有规则。</p>
          </template>
        </section>

        <section class="memory-block" data-memory-invariants>
          <div class="memory-block-head">
            <h3>不变量检查</h3>
            <code class="memory-block-source">memory.provider_status</code>
          </div>
          <p v-if="status.invariants === null" class="muted" data-memory-invariants-missing>
            当前 provider 不返回不变量检查结果。
          </p>
          <p
            v-else-if="status.invariants.length === 0"
            class="muted memory-ok"
            data-memory-invariants-clear
          >没有发现不变量违反。</p>
          <ul v-else class="memory-invariants" data-memory-invariants-list>
            <li v-for="violation in status.invariants" :key="violation">{{ violation }}</li>
          </ul>
        </section>
      </template>
    </template>
  </section>
</template>

<style scoped>
.memory-overview { display: grid; gap: 18px; }
.memory-cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(180px, 100%), 1fr)); gap: 12px; }
.memory-card { padding: 14px 16px; border: 1px solid var(--line); border-radius: var(--radius-m); background: var(--surface); box-shadow: var(--shadow-0); min-width: 0; }
.memory-card-label { margin: 0 0 10px; font-size: var(--text-sm); color: var(--accent-strong); font-weight: 600; }
.memory-provider-name { margin: 0; font-size: var(--text-md); color: var(--ink); overflow-wrap: anywhere; }
.memory-health { display: flex; align-items: center; gap: 7px; margin: 8px 0 0; font-size: var(--text-sm); color: var(--muted); }
.memory-health[data-memory-health="unhealthy"] { color: var(--danger); }
.memory-health[data-memory-health="healthy"] { color: var(--accent-strong); }
.memory-card-source { display: block; margin-top: 10px; font-size: var(--text-2xs); color: var(--faint); }
.memory-block { display: grid; gap: 12px; padding: 18px 20px; border: 1px solid var(--line); border-radius: var(--radius-l); background: var(--surface); box-shadow: var(--shadow-1); }
.memory-block-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.memory-block-head h3 { margin: 0; font-size: var(--text-lg); font-weight: 600; }
.memory-block-source { font-size: var(--text-xs); color: var(--faint); }
.memory-distribution-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(260px, 100%), 1fr)); gap: 18px; }
.memory-distribution h4 { margin: 0 0 10px; font-size: var(--text-md); font-weight: 600; }
.memory-bars { list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; }
.memory-bar-row { display: grid; grid-template-columns: minmax(72px, 120px) 1fr auto; align-items: center; gap: 10px; font-size: var(--text-sm); }
.memory-bar-label { color: var(--ink); overflow-wrap: anywhere; }
.memory-bar-track { height: 8px; border-radius: 999px; background: var(--surface-soft); border: 1px solid var(--line-soft); overflow: hidden; }
.memory-bar-fill { display: block; height: 100%; background: linear-gradient(90deg, var(--accent-line), var(--accent)); border-radius: 999px; }
.memory-bar-value { color: var(--muted); white-space: nowrap; font-variant-numeric: tabular-nums; }
.memory-source-note { margin: 0; font-size: var(--text-xs); color: var(--faint); line-height: 1.7; }
.memory-extra-readings { display: flex; flex-wrap: wrap; gap: 8px 24px; margin: 0; }
.memory-extra-row { display: flex; align-items: baseline; gap: 8px; font-size: var(--text-sm); }
.memory-extra-row dt { color: var(--muted); }
.memory-extra-row dd { margin: 0; color: var(--ink); font-variant-numeric: tabular-nums; }
.memory-rules { list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; }
.memory-rule { display: grid; grid-template-columns: minmax(120px, 200px) 1fr; gap: 12px; padding: 8px 12px; border: 1px solid var(--line-soft); border-radius: var(--radius-s); background: var(--surface-soft); font-size: var(--text-sm); }
.memory-rule-id { color: var(--accent-strong); overflow-wrap: anywhere; }
.memory-rule-description { color: var(--muted); line-height: 1.7; overflow-wrap: anywhere; }
.memory-invariants { margin: 0; padding-left: 20px; display: grid; gap: 6px; font-size: var(--text-sm); color: var(--danger); overflow-wrap: anywhere; }
.memory-ok { color: var(--accent-strong); }
.memory-stale { font-size: var(--text-xs); }
.muted { margin: 0; }
</style>
