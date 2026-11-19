<script setup lang="ts">
import { computed, ref, watch } from "vue";
import {
  claimText,
  formatConfidence,
  formatMemoryTime,
  formatStrength,
  memoryTypeLabel,
  scopeLabel,
  scopeTagSummary,
  type MemoryHit,
  type MemoryScopeOption,
} from "./memoryData";
import { MEMORY_SEARCH_LIMITS } from "./useAdminMemorySystem";

// 记忆检索与详情。列表的每一条都来自 memory.search 的真实应答；关键词与时间留空
// 表示不加那一条过滤。当前应答不返回的字段（strength、scope tags）在详情里写
// 「未返回」，不补值。
const props = defineProps<{
  authed: boolean;
  scopes: MemoryScopeOption[];
  scope: string;
  query: string;
  since: string;
  until: string;
  limit: number;
  hits: MemoryHit[];
  shown: number | null;
  more: boolean;
  searching: boolean;
  searched: boolean;
  searchError: string;
  selected: MemoryHit | null;
  forgettingId: string;
}>();

const emit = defineEmits<{
  search: [];
  select: [id: string];
  forget: [id: string];
  "update:scope": [value: string];
  "update:query": [value: string];
  "update:since": [value: string];
  "update:until": [value: string];
  "update:limit": [value: number];
}>();

const confirmingForget = ref<string>("");

const hasFilters = computed<boolean>(
  () => props.query.trim() !== "" || props.since !== "" || props.until !== "",
);

const narrativeText = computed<string>(() => {
  if (props.selected === null) return "";
  const narrative = props.selected.narrative ?? props.selected.display;
  return narrative === "" ? "未记录" : narrative;
});

function onInput(event: Event, field: "query" | "since" | "until"): void {
  const value = (event.target as HTMLInputElement).value;
  if (field === "query") emit("update:query", value);
  if (field === "since") emit("update:since", value);
  if (field === "until") emit("update:until", value);
}

watch(
  () => props.selected?.id,
  () => {
    confirmingForget.value = "";
  },
);

function confirmForget(id: string): void {
  confirmingForget.value = "";
  emit("forget", id);
}
</script>

<template>
  <section class="memory-browser" data-memory-browser>
    <div class="memory-browser-head">
      <div>
        <h3>记忆条目</h3>
        <p>按作用域向 Core 检索；关键词、时间与条数都可以再收窄。</p>
      </div>
      <code class="memory-browser-source">memory.search</code>
    </div>

    <form class="memory-filters" data-memory-filters @submit.prevent="emit('search')">
      <label class="memory-field">
        <span>作用域</span>
        <select
          :value="scope"
          data-memory-scope
          :disabled="!authed || searching"
          @change="emit('update:scope', ($event.target as HTMLSelectElement).value)"
        >
          <option v-for="option in scopes" :key="option.value" :value="option.value">
            {{ option.label }}
          </option>
        </select>
      </label>
      <label class="memory-field memory-field-wide">
        <span>关键词</span>
        <input
          :value="query"
          data-memory-query
          type="text"
          placeholder="留空表示不加关键词过滤"
          :disabled="!authed || searching"
          @input="onInput($event, 'query')"
        />
      </label>
      <label class="memory-field">
        <span>起始时间</span>
        <input
          :value="since"
          data-memory-since
          type="datetime-local"
          :disabled="!authed || searching"
          @input="onInput($event, 'since')"
        />
      </label>
      <label class="memory-field">
        <span>结束时间</span>
        <input
          :value="until"
          data-memory-until
          type="datetime-local"
          :disabled="!authed || searching"
          @input="onInput($event, 'until')"
        />
      </label>
      <label class="memory-field memory-field-narrow">
        <span>条数</span>
        <select
          :value="limit"
          data-memory-limit
          :disabled="!authed || searching"
          @change="emit('update:limit', Number(($event.target as HTMLSelectElement).value))"
        >
          <option v-for="size in MEMORY_SEARCH_LIMITS" :key="size" :value="size">{{ size }}</option>
        </select>
      </label>
      <button type="submit" data-memory-search-button :disabled="!authed || searching">
        {{ searching ? "检索中…" : "检索" }}
      </button>
    </form>

    <p v-if="!authed" class="muted" data-memory-search-waiting>等待 Core 连接建立后再检索。</p>
    <p v-if="searchError" class="error" role="alert" data-memory-search-error>{{ searchError }}</p>
    <p v-else-if="searching && !searched" class="muted" data-memory-search-loading>正在检索记忆…</p>

    <div v-if="authed" class="memory-browser-body">
      <div class="memory-list-pane">
        <p v-if="shown !== null && !searchError" class="memory-count" data-memory-search-count>
          显示 {{ shown }} 条
          <span v-if="more" class="memory-more" data-memory-more>还有更多；提高条数或缩小范围可以继续看。</span>
        </p>

        <ol v-if="hits.length" class="memory-hits" data-memory-hits>
          <li v-for="hit in hits" :key="hit.id">
            <button
              type="button"
              class="memory-hit"
              :class="{ active: selected !== null && selected.id === hit.id }"
              :data-memory-hit="hit.id"
              @click="emit('select', hit.id)"
            >
              <span class="memory-hit-text">{{ hit.display === "" ? "（没有显示文本）" : hit.display }}</span>
              <span class="memory-hit-claim">{{ claimText(hit) === "" ? "没有主张字段" : claimText(hit) }}</span>
              <span class="memory-hit-meta">
                <span>置信度 {{ formatConfidence(hit.confidence) }}</span>
                <span>{{ formatMemoryTime(hit.createdAt) }}</span>
              </span>
            </button>
          </li>
        </ol>

        <p
          v-else-if="searched && !searching && searchError === ''"
          class="memory-empty"
          data-memory-empty
        >
          <template v-if="hasFilters">没有匹配的记忆。换一个关键词或时间范围再试。</template>
          <template v-else>
            该作用域还没有记忆。
            <span class="memory-empty-scope">当前作用域：{{ scopeLabel(scope) }}</span>
          </template>
        </p>
        <p v-else-if="!searched && !searching && searchError === ''" class="muted">
          还没有检索过。
        </p>
      </div>

      <aside v-if="selected !== null" class="memory-detail" data-memory-detail :data-memory-hit-id="selected.id">
        <div class="memory-detail-head">
          <h4>这一条记忆</h4>
          <button type="button" class="ghost" data-memory-detail-close @click="emit('select', '')">关闭</button>
        </div>
        <p class="memory-detail-narrative" data-memory-detail-narrative>{{ narrativeText }}</p>
        <dl class="memory-detail-rows">
          <div class="memory-detail-row">
            <dt>陈述</dt>
            <dd data-memory-detail-claim>{{ claimText(selected) === "" ? "未记录" : claimText(selected) }}</dd>
          </div>
          <div class="memory-detail-row">
            <dt>置信度</dt>
            <dd data-memory-detail-confidence>{{ formatConfidence(selected.confidence) }}</dd>
          </div>
          <div class="memory-detail-row">
            <dt>强度</dt>
            <dd data-memory-detail-strength>{{ formatStrength(selected.strength) }}</dd>
          </div>
          <div class="memory-detail-row">
            <dt>来源证据</dt>
            <dd data-memory-detail-source>{{ selected.sourceEvidenceId === "" ? "未记录" : selected.sourceEvidenceId }}</dd>
          </div>
          <div class="memory-detail-row">
            <dt>类型</dt>
            <dd data-memory-detail-type>{{ selected.type === undefined ? "未返回" : memoryTypeLabel(selected.type) }}</dd>
          </div>
          <div class="memory-detail-row">
            <dt>作用域标签</dt>
            <dd data-memory-detail-scope-tags>{{ scopeTagSummary(selected.scopeTags) }}</dd>
          </div>
          <div class="memory-detail-row">
            <dt>记录时间</dt>
            <dd data-memory-detail-time>{{ formatMemoryTime(selected.createdAt) }}</dd>
          </div>
          <div class="memory-detail-row">
            <dt>条目 id</dt>
            <dd class="memory-detail-id" data-memory-detail-id>{{ selected.id }}</dd>
          </div>
        </dl>
        <p v-if="selected.strength === undefined || selected.scopeTags === undefined" class="memory-gap" data-memory-detail-gap>
          当前的 memory.search 应答不含强度与作用域标签，这两项显示「未返回」。
        </p>
        <div class="memory-forget" data-memory-forget>
          <template v-if="confirmingForget !== selected.id">
            <button type="button" class="danger" data-memory-forget-arm @click="confirmingForget = selected.id">
              遗忘这一条
            </button>
            <p>遗忘之后，她检索时不再返回这一条。</p>
          </template>
          <template v-else>
            <button
              type="button"
              class="danger"
              data-memory-forget-confirm
              :disabled="forgettingId !== ''"
              @click="confirmForget(selected.id)"
            >
              {{ forgettingId === selected.id ? "正在遗忘…" : "确认遗忘？" }}
            </button>
            <button type="button" data-memory-forget-cancel @click="confirmingForget = ''">取消</button>
            <p>这一步会直接写回 Core，不能撤销。</p>
          </template>
        </div>
      </aside>
    </div>
  </section>
</template>

<style scoped>
.memory-browser { display: grid; gap: 14px; padding: 18px 20px; border: 1px solid var(--line); border-radius: var(--radius-l); background: var(--surface); box-shadow: var(--shadow-1); }
.memory-browser-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
.memory-browser-head h3 { margin: 0 0 4px; font-size: var(--text-lg); font-weight: 600; }
.memory-browser-head p { margin: 0; font-size: var(--text-sm); color: var(--muted); line-height: 1.7; }
.memory-browser-source { font-size: var(--text-xs); color: var(--faint); }
.memory-filters { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(160px, 100%), 1fr)); align-items: end; gap: 10px; }
.memory-field { display: grid; gap: 5px; font-size: var(--text-xs); color: var(--muted); min-width: 0; }
.memory-field-wide { grid-column: span 2; }
.memory-field-narrow { max-width: 120px; }
.memory-field input, .memory-field select { width: 100%; }
.memory-browser-body { display: grid; grid-template-columns: minmax(0, 1.35fr) minmax(280px, 1fr); gap: 16px; align-items: start; }
@media (max-width: 900px) { .memory-browser-body { grid-template-columns: 1fr; } .memory-field-wide { grid-column: auto; } }
.memory-list-pane { display: grid; gap: 10px; min-width: 0; }
.memory-count { margin: 0; font-size: var(--text-xs); color: var(--muted); display: flex; flex-wrap: wrap; gap: 8px; }
.memory-more { color: var(--warning); }
.memory-hits { list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; }
.memory-hit { display: grid; gap: 4px; width: 100%; text-align: left; padding: 10px 12px; border: 1px solid var(--line-soft); border-radius: var(--radius-s); background: var(--surface-raised); cursor: pointer; }
.memory-hit:hover { border-color: var(--accent-line); background: var(--accent-faint); }
.memory-hit.active { border-color: var(--accent); background: var(--accent-soft); }
.memory-hit-text { font-size: var(--text-md); color: var(--ink); line-height: 1.6; overflow-wrap: anywhere; }
.memory-hit-claim { font-size: var(--text-xs); color: var(--accent-strong); overflow-wrap: anywhere; }
.memory-hit-meta { display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: var(--text-2xs); color: var(--faint); }
.memory-empty { margin: 0; padding: 34px 18px; border: 1px dashed var(--line-strong); border-radius: var(--radius-m); text-align: center; font-size: var(--text-md); color: var(--muted); line-height: 1.8; }
.memory-empty-scope { display: block; font-size: var(--text-xs); color: var(--faint); }
.memory-detail { display: grid; gap: 12px; padding: 14px 16px; border: 1px solid var(--accent-line); border-radius: var(--radius-m); background: var(--accent-faint); min-width: 0; }
.memory-detail-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; }
.memory-detail-head h4 { margin: 0; font-size: var(--text-md); font-weight: 600; }
.memory-detail-narrative { margin: 0; font-size: var(--text-md); line-height: 1.7; color: var(--ink); overflow-wrap: anywhere; }
.memory-detail-rows { margin: 0; display: grid; gap: 7px; }
.memory-detail-row { display: grid; grid-template-columns: 84px 1fr; gap: 10px; font-size: var(--text-sm); }
.memory-detail-row dt { color: var(--muted); }
.memory-detail-row dd { margin: 0; color: var(--ink); overflow-wrap: anywhere; line-height: 1.6; }
.memory-detail-id { font-family: Consolas, monospace; font-size: var(--text-xs); }
.memory-gap { margin: 0; font-size: var(--text-xs); color: var(--faint); line-height: 1.7; }
.memory-forget { display: grid; gap: 6px; padding-top: 10px; border-top: 1px dashed var(--accent-line); }
.memory-forget p { margin: 0; font-size: var(--text-xs); color: var(--muted); }
.memory-forget button.danger { color: var(--danger); border-color: var(--danger-line); background: var(--danger-soft); }
.muted { margin: 0; }
</style>
