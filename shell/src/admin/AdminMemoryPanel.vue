<script setup lang="ts">
import { computed } from "vue";
import type { AdminRequest } from "./useAdminSession";
import { useAdminMemorySystem } from "./useAdminMemorySystem";
import AdminMemoryBrowser from "./AdminMemoryBrowser.vue";
import AdminMemoryCandidates from "./AdminMemoryCandidates.vue";
import AdminMemoryInsights from "./AdminMemoryInsights.vue";
import AdminMemoryOverview from "./AdminMemoryOverview.vue";
import AdminMemorySuppressions from "./AdminMemorySuppressions.vue";

// 「数据与记忆」分区里的记忆系统面板。读数、检索、洞见、知识候选与抑制列表共用
// 管理窗的同一根 bridge：memory.provider_status、memory.search、memory.insights、
// memory.candidates、memory.suppressions，以及 memory.forget、memory.review_candidate
// 与解除抑制。打开面板时重读一次；记忆是她的事，常驻的旧读数会骗人。
const props = defineProps<{ request: AdminRequest; authed: boolean }>();

const authed = computed<boolean>(() => props.authed);
const memory = useAdminMemorySystem(props.request, authed);
const {
  status,
  statusLoading,
  statusError,
  distribution,
  distributionLoading,
  distributionError,
  insights,
  insightsLoading,
  insightsError,
  personProfile,
  personLoading,
  personError,
  selectedPersonId,
  openPerson,
  closePerson,
  suppressions,
  suppressionsLoading,
  suppressionsError,
  clearingSuppressionId,
  candidateStatus,
  candidates,
  candidatesTotal,
  candidatesOffset,
  candidatesPageSize,
  candidatesLoading,
  candidatesError,
  candidatesRead,
  candidateReviewError,
  reviewingCandidateId,
  reviewCandidate,
  scopeChoices,
  scope,
  query,
  since,
  until,
  limit,
  hits,
  shown,
  more,
  searching,
  searched,
  searchError,
  selected,
  forgettingId,
  refreshAll,
  refreshInsights,
  refreshCandidates,
  nextCandidates,
  previousCandidates,
  refreshSuppressions,
  runSearch,
  select,
  forget,
  clearSuppression,
} = memory;

const anyLoading = computed<boolean>(
  () =>
    statusLoading.value ||
    distributionLoading.value ||
    insightsLoading.value ||
    candidatesLoading.value ||
    suppressionsLoading.value ||
    searching.value,
);
</script>

<template>
  <section class="admin-memory" data-memory-system>
    <header class="admin-memory-head">
      <div>
        <p class="eyebrow">MEMORY</p>
        <h2>记忆系统</h2>
        <p class="admin-memory-hint">
          读数与检索都来自 Core 的记忆 provider；遗忘与解除抑制会直接写回 Core。
        </p>
      </div>
      <button
        type="button"
        data-memory-refresh
        :disabled="!authed || anyLoading"
        @click="refreshAll"
      >{{ anyLoading ? "刷新中…" : "刷新读数" }}</button>
    </header>

    <AdminMemoryOverview
      :authed="authed"
      :status="status"
      :status-loading="statusLoading"
      :status-error="statusError"
      :distribution="distribution"
      :distribution-loading="distributionLoading"
      :distribution-error="distributionError"
    />

    <AdminMemoryBrowser
      v-model:scope="scope"
      v-model:query="query"
      v-model:since="since"
      v-model:until="until"
      v-model:limit="limit"
      :authed="authed"
      :scopes="scopeChoices"
      :hits="hits"
      :shown="shown"
      :more="more"
      :searching="searching"
      :searched="searched"
      :search-error="searchError"
      :selected="selected"
      :forgetting-id="forgettingId"
      @search="runSearch"
      @select="select"
      @forget="forget"
    />

    <AdminMemoryInsights
      :authed="authed"
      :insights="insights"
      :loading="insightsLoading"
      :error="insightsError"
      :refresh="refreshInsights"
      :person-profile="personProfile"
      :person-loading="personLoading"
      :person-error="personError"
      :selected-person-id="selectedPersonId"
      :open-person="openPerson"
      :close-person="closePerson"
    />

    <AdminMemoryCandidates
      v-model:status="candidateStatus"
      :authed="authed"
      :rows="candidates"
      :total="candidatesTotal"
      :offset="candidatesOffset"
      :page-size="candidatesPageSize"
      :loading="candidatesLoading"
      :read="candidatesRead"
      :error="candidatesError"
      :review-error="candidateReviewError"
      :reviewing-id="reviewingCandidateId"
      :refresh="refreshCandidates"
      :next="nextCandidates"
      :previous="previousCandidates"
      :review="reviewCandidate"
    />

    <AdminMemorySuppressions
      :authed="authed"
      :rows="suppressions"
      :loading="suppressionsLoading"
      :error="suppressionsError"
      :clearing-id="clearingSuppressionId"
      :refresh="refreshSuppressions"
      :clear="clearSuppression"
    />
  </section>
</template>

<style scoped>
.admin-memory { display: grid; gap: 18px; }
.admin-memory-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; flex-wrap: wrap; padding-bottom: 14px; border-bottom: 1px solid var(--line-soft); }
.admin-memory-head h2 { margin: 6px 0 4px; font-size: var(--text-xl); font-weight: 500; }
.admin-memory-hint { margin: 0; font-size: var(--text-md); color: var(--muted); line-height: 1.8; }
</style>
