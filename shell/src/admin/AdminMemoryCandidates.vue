<script setup lang="ts">
import { computed, ref } from "vue";
import {
  MEMORY_CANDIDATE_ACTIONS,
  MEMORY_CANDIDATE_LIMIT,
  candidateReasonLabel,
  candidateSourceLabel,
  candidateStatusLabel,
  candidateVisibilityLabel,
  formatConfidence,
  formatMemoryTime,
  type MemoryCandidate,
  type MemoryCandidateAction,
  type MemoryCandidateReviewStatus,
  type MemoryCandidateStatus,
} from "./memoryData";

// 知识候选审核：她静默学习时写下的陈述先停在候选表里，等人决定要不要写进世界
// 知识。列表来自 memory.candidates，审核走 memory.review_candidate；三条写都会
// 直接改 Core 的候选状态，所以每一步都要点两次。
const props = defineProps<{
  authed: boolean;
  status: MemoryCandidateStatus;
  rows: MemoryCandidate[];
  total: number | null;
  offset: number;
  pageSize: number;
  loading: boolean;
  read: boolean;
  error: string;
  reviewError: string;
  reviewingId: string;
  refresh: () => Promise<void> | void;
  next: () => Promise<void> | void;
  previous: () => Promise<void> | void;
  review: (
    id: string,
    status: MemoryCandidateReviewStatus,
    reason?: string,
  ) => Promise<void> | void;
}>();

const emit = defineEmits<{
  "update:status": [value: MemoryCandidateStatus];
}>();

const STATUS_CHOICES: MemoryCandidateStatus[] = [
  "candidate",
  "approved",
  "rejected",
  "retracted",
  "expired",
];

// 两步确认的两步：先点候选这一行的动作，再点「确认」。
const armedId = ref<string>("");
const armedStatus = ref<MemoryCandidateReviewStatus | "">("");
const reviewReason = ref<string>("");

const armedAction = computed<MemoryCandidateAction | null>(() => {
  if (armedStatus.value === "") return null;
  return MEMORY_CANDIDATE_ACTIONS.find((action) => action.status === armedStatus.value) ?? null;
});

const armedRow = computed<MemoryCandidate | null>(
  () => props.rows.find((row) => row.candidateId === armedId.value) ?? null,
);

const pageStart = computed<number>(() => (props.rows.length ? props.offset + 1 : 0));
const pageEnd = computed<number>(() =>
  props.total === null ? props.rows.length : Math.min(props.offset + props.rows.length, props.total),
);
const hasPrevious = computed<boolean>(() => props.offset > 0);
const hasNext = computed<boolean>(
  () => props.total !== null && props.offset + props.pageSize < props.total,
);

function arm(id: string, status: MemoryCandidateReviewStatus): void {
  armedId.value = id;
  armedStatus.value = status;
  reviewReason.value = "";
}

function cancel(): void {
  armedId.value = "";
  armedStatus.value = "";
  reviewReason.value = "";
}

function confirm(): void {
  const row = armedRow.value;
  const status = armedStatus.value;
  if (row === null || status === "") return;
  const reason = reviewReason.value.trim();
  cancel();
  void props.review(row.candidateId, status, reason);
}

function onStatusChange(event: Event): void {
  emit("update:status", (event.target as HTMLSelectElement).value as MemoryCandidateStatus);
}

function speakerText(row: MemoryCandidate): string {
  if (row.speakerName !== "") return row.speakerName;
  if (row.speakerId !== "") return row.speakerId;
  return "未记录";
}
</script>

<template>
  <section class="memory-candidates" data-memory-candidates>
    <div class="memory-candidates-head">
      <div>
        <h3>知识候选</h3>
        <p>她静默学习时写下的陈述先停在这里。通过之后才会写进世界知识，检索时才可能用上。</p>
      </div>
      <div class="memory-candidates-actions">
        <code class="memory-candidates-source">memory.candidates</code>
        <label class="memory-candidates-status">
          <span>状态</span>
          <select
            :value="status"
            data-memory-candidate-status
            :disabled="!authed || loading"
            @change="onStatusChange"
          >
            <option v-for="choice in STATUS_CHOICES" :key="choice" :value="choice">
              {{ candidateStatusLabel(choice) }}
            </option>
          </select>
        </label>
        <button
          type="button"
          class="ghost"
          data-memory-candidates-refresh
          :disabled="!authed || loading"
          @click="refresh"
        >刷新候选</button>
      </div>
    </div>

    <p v-if="reviewError" class="error" role="alert" data-memory-candidate-review-error>
      {{ reviewError }}
    </p>

    <p v-if="!authed" class="muted" data-memory-candidates-waiting>等待 Core 连接建立后再读取。</p>
    <p v-else-if="error" class="error" role="alert" data-memory-candidates-error>{{ error }}</p>
    <p v-else-if="loading && !read" class="muted" data-memory-candidates-loading>
      正在读取知识候选…
    </p>
    <p v-else-if="!read" class="muted" data-memory-candidates-idle>尚未读取知识候选。</p>
    <template v-else>
      <p v-if="loading" class="muted memory-stale">正在刷新…（以下为上一次成功读取的读数）</p>
      <p v-if="rows.length" class="memory-candidates-count" data-memory-candidates-count>
        <span v-if="total !== null">显示 {{ rows.length }} 条，这一档共 {{ total }} 条。</span>
        <span v-else>显示 {{ rows.length }} 条，这一档最多 {{ MEMORY_CANDIDATE_LIMIT }} 条。</span>
      </p>
      <div
        v-if="total !== null && total > pageSize"
        class="memory-candidates-pager"
        data-memory-candidates-pager
      >
        <button type="button" :disabled="!hasPrevious || loading" data-memory-candidates-previous @click="previous">上一页</button>
        <span>第 {{ pageStart }}–{{ pageEnd }} 条</span>
        <button type="button" :disabled="!hasNext || loading" data-memory-candidates-next @click="next">下一页</button>
      </div>
      <ul v-if="rows.length" class="memory-candidate-list" data-memory-candidate-list>
        <li
          v-for="row in rows"
          :key="row.candidateId"
          class="memory-candidate-row"
          :data-memory-candidate="row.candidateId"
        >
          <div class="memory-candidate-main">
            <p class="memory-candidate-claim" data-memory-candidate-claim>
              {{ row.claim === "" ? "（这条候选没有陈述）" : row.claim }}
            </p>
            <p class="memory-candidate-evidence" data-memory-candidate-evidence>
              原文证据：{{ row.evidence === "" ? "未记录" : row.evidence }}
            </p>
            <div class="memory-candidate-meta">
              <span data-memory-candidate-source>来源 {{ candidateSourceLabel(row.sourceKind) }}</span>
              <span v-if="row.sourceRef !== ''">链接 {{ row.sourceRef }}</span>
              <span>可见范围 {{ candidateVisibilityLabel(row.visibility) }}</span>
              <span data-memory-candidate-speaker>说话人 {{ speakerText(row) }}</span>
              <span v-if="row.conversationId !== ''">会话 {{ row.conversationId }}</span>
              <span data-memory-candidate-confidence>置信度 {{ formatConfidence(row.confidence) }}</span>
              <span data-memory-candidate-status-label>状态 {{ candidateStatusLabel(row.status) }}</span>
            </div>
            <div class="memory-candidate-meta">
              <span>记录 {{ formatMemoryTime(row.createdAt) }}</span>
              <span v-if="row.reviewedAt !== ''">审核 {{ formatMemoryTime(row.reviewedAt) }}</span>
              <span v-if="row.reason !== ''" data-memory-candidate-reason>理由 {{ candidateReasonLabel(row.reason) }}</span>
            </div>
          </div>

          <div class="memory-candidate-review">
            <template v-if="armedId !== row.candidateId">
              <button
                v-for="action in MEMORY_CANDIDATE_ACTIONS"
                :key="action.status"
                type="button"
                :class="{ danger: action.danger }"
                :data-memory-candidate-arm="action.status"
                :disabled="reviewingId !== ''"
                @click="arm(row.candidateId, action.status)"
              >{{ action.label }}</button>
            </template>
            <template v-else>
              <button
                type="button"
                :class="{ danger: armedAction !== null && armedAction.danger }"
                data-memory-candidate-confirm
                :disabled="reviewingId !== ''"
                @click="confirm"
              >
                {{ reviewingId === row.candidateId ? "正在写回…" : "确认" + (armedAction === null ? "" : armedAction.label) + "？" }}
              </button>
              <input
                v-model="reviewReason"
                type="text"
                class="memory-candidate-reason"
                data-memory-candidate-reason-input
                placeholder="审核理由（可选）"
                maxlength="120"
              />
              <button type="button" data-memory-candidate-cancel @click="cancel">取消</button>
            </template>
          </div>

          <p v-if="armedId === row.candidateId && armedAction !== null" class="memory-candidate-warning" data-memory-candidate-warning>
            {{ armedAction.hint }}这一步会直接写回 Core，不能撤销。
          </p>
        </li>
      </ul>
      <p v-else class="memory-candidates-empty" data-memory-candidates-empty>
        这一档还没有知识候选。她在私聊或群里学到新东西、或你分享视频之后，候选会出现在这里。
      </p>
    </template>
  </section>
</template>

<style scoped>
.memory-candidates { display: grid; gap: 12px; padding: 18px 20px; border: 1px solid var(--line); border-radius: var(--radius-l); background: var(--surface); box-shadow: var(--shadow-1); }
.memory-candidates-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; flex-wrap: wrap; }
.memory-candidates-head h3 { margin: 0 0 4px; font-size: var(--text-lg); font-weight: 600; }
.memory-candidates-head p { margin: 0; font-size: var(--text-sm); color: var(--muted); line-height: 1.7; }
.memory-candidates-actions { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.memory-candidates-source { font-size: var(--text-xs); color: var(--faint); }
.memory-candidates-status { display: flex; align-items: center; gap: 6px; font-size: var(--text-xs); color: var(--muted); white-space: nowrap; }
.memory-candidate-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }
.memory-candidate-row { display: flex; flex-wrap: wrap; align-items: flex-start; gap: 8px 14px; padding: 12px 14px; border: 1px solid var(--line-soft); border-radius: var(--radius-s); background: var(--surface-soft); }
.memory-candidate-main { display: grid; gap: 4px; flex: 1 1 320px; min-width: 0; }
.memory-candidate-claim { margin: 0; font-size: var(--text-md); color: var(--ink); line-height: 1.6; overflow-wrap: anywhere; }
.memory-candidate-evidence { margin: 0; font-size: var(--text-xs); color: var(--muted); line-height: 1.7; overflow-wrap: anywhere; }
.memory-candidate-meta { display: flex; flex-wrap: wrap; gap: 3px 14px; font-size: var(--text-2xs); color: var(--faint); overflow-wrap: anywhere; }
.memory-candidate-review { display: flex; flex-wrap: wrap; gap: 6px; }
.memory-candidate-review button.danger { color: var(--danger); border-color: var(--danger-line); background: var(--danger-soft); }
.memory-candidate-warning { flex: 1 1 100%; margin: 0; padding-top: 6px; border-top: 1px dashed var(--danger-line); font-size: var(--text-xs); color: var(--danger); line-height: 1.7; }
.memory-candidates-count { margin: 0; font-size: var(--text-xs); color: var(--muted); }
.memory-candidates-pager { display: flex; align-items: center; gap: 10px; font-size: var(--text-xs); color: var(--muted); }
.memory-candidate-reason { min-width: 180px; padding: 4px 8px; font: inherit; font-size: var(--text-xs); border: 1px solid var(--line-soft); border-radius: 6px; background: var(--surface); color: inherit; }
.memory-candidates-empty { margin: 0; padding: 26px 16px; border: 1px dashed var(--line-strong); border-radius: var(--radius-m); text-align: center; font-size: var(--text-md); color: var(--muted); line-height: 1.8; }
.memory-stale { font-size: var(--text-xs); }
.muted { margin: 0; }
</style>
