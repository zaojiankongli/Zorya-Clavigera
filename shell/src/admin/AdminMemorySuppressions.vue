<script setup lang="ts">
import { ref } from "vue";
import { scopeLabel, type MemorySuppression } from "./memoryData";

// 抑制列表：用户说过「不要再提」的话题。列举来自 memory.suppressions 的 list，
// 解除走同一命令的 clear。解除会让相关话题重新进入检索，所以点一次不够。
const props = defineProps<{
  authed: boolean;
  rows: MemorySuppression[];
  loading: boolean;
  error: string;
  clearingId: string;
  refresh: () => Promise<void> | void;
  clear: (id: string) => Promise<void> | void;
}>();

const confirming = ref<string>("");

function confirmClear(id: string): void {
  confirming.value = "";
  void props.clear(id);
}
</script>

<template>
  <section class="memory-suppressions" data-memory-suppressions>
    <div class="memory-suppressions-head">
      <div>
        <h3>抑制列表</h3>
        <p>她答应过不再提的话题。解除之后，这些内容会重新出现在检索里。</p>
      </div>
      <div class="memory-suppressions-actions">
        <code class="memory-suppressions-source">memory.suppressions</code>
        <button
          type="button"
          class="ghost"
          data-memory-suppressions-refresh
          :disabled="!authed || loading"
          @click="refresh"
        >刷新抑制</button>
      </div>
    </div>

    <p v-if="!authed" class="muted" data-memory-suppressions-waiting>等待 Core 连接建立后再读取。</p>
    <p v-else-if="error" class="error" role="alert" data-memory-suppressions-error>{{ error }}</p>
    <p v-else-if="loading && rows.length === 0" class="muted" data-memory-suppressions-loading>
      正在读取抑制列表…
    </p>
    <template v-else>
      <p v-if="loading" class="muted memory-stale">正在刷新…（以下为上一次成功读取的读数）</p>
      <ul v-if="rows.length" class="memory-suppression-list" data-memory-suppression-list>
        <li v-for="row in rows" :key="row.id" class="memory-suppression-row" :data-memory-suppression="row.id">
          <div class="memory-suppression-main">
            <span class="memory-suppression-topic">{{ row.topic === "" ? "未记话题" : row.topic }}</span>
            <span class="memory-suppression-scope">作用域 {{ scopeLabel(row.scope) }}</span>
          </div>
          <div class="memory-suppression-actions">
            <template v-if="confirming !== row.id">
              <button type="button" class="danger" data-memory-suppression-arm @click="confirming = row.id">
                解除抑制
              </button>
            </template>
            <template v-else>
              <button
                type="button"
                class="danger"
                data-memory-suppression-confirm
                :disabled="clearingId !== ''"
                @click="confirmClear(row.id)"
              >
                {{ clearingId === row.id ? "正在解除…" : "确认解除？" }}
              </button>
              <button type="button" data-memory-suppression-cancel @click="confirming = ''">取消</button>
            </template>
          </div>
          <p v-if="confirming === row.id" class="memory-suppression-warning">
            解除之后她可能会重新提起这个话题。
          </p>
        </li>
      </ul>
      <p v-else class="memory-suppressions-empty" data-memory-suppressions-empty>
        没有被抑制的话题。你对她说「不要再提」之后，相关话题会出现在这里。
      </p>
    </template>
  </section>
</template>

<style scoped>
.memory-suppressions { display: grid; gap: 12px; padding: 18px 20px; border: 1px solid var(--line); border-radius: var(--radius-l); background: var(--surface); box-shadow: var(--shadow-1); }
.memory-suppressions-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; flex-wrap: wrap; }
.memory-suppressions-head h3 { margin: 0 0 4px; font-size: var(--text-lg); font-weight: 600; }
.memory-suppressions-head p { margin: 0; font-size: var(--text-sm); color: var(--muted); line-height: 1.7; }
.memory-suppressions-actions { display: flex; align-items: center; gap: 10px; }
.memory-suppressions-source { font-size: var(--text-xs); color: var(--faint); }
.memory-suppression-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; }
.memory-suppression-row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 14px; padding: 10px 12px; border: 1px solid var(--line-soft); border-radius: var(--radius-s); background: var(--surface-soft); }
.memory-suppression-main { display: grid; gap: 3px; flex: 1 1 240px; min-width: 0; }
.memory-suppression-topic { font-size: var(--text-md); color: var(--ink); overflow-wrap: anywhere; }
.memory-suppression-scope { font-size: var(--text-xs); color: var(--muted); }
.memory-suppression-actions { display: flex; gap: 6px; }
.memory-suppression-actions button.danger { color: var(--danger); border-color: var(--danger-line); background: var(--danger-soft); }
.memory-suppression-warning { flex: 1 1 100%; margin: 0; padding-top: 6px; border-top: 1px dashed var(--danger-line); font-size: var(--text-xs); color: var(--danger); }
.memory-suppressions-empty { margin: 0; padding: 26px 16px; border: 1px dashed var(--line-strong); border-radius: var(--radius-m); text-align: center; font-size: var(--text-md); color: var(--muted); line-height: 1.8; }
.memory-stale { font-size: var(--text-xs); }
.muted { margin: 0; }
</style>
