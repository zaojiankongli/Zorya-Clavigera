import { computed, ref, watch, type Ref } from "vue";
import type { AdminRequest } from "./useAdminSession";
import { errorText } from "./format";
import {
  normalizeCandidates,
  normalizeDistribution,
  normalizeInsights,
  normalizePersonProfile,
  normalizeProviderStatus,
  normalizeSearchResult,
  normalizeSuppressions,
  scopeOptions,
  type MemoryCandidate,
  type MemoryCandidateReviewStatus,
  type MemoryCandidateStatus,
  type MemoryCandidatesResult,
  type MemoryDistribution,
  type MemoryHit,
  type MemoryInsights,
  type MemoryPersonProfile,
  type MemoryProviderStatus,
  type MemoryScopeOption,
  type MemorySearchResult,
  type MemorySuppression,
} from "./memoryData";

// 管理端「记忆系统」的数据层。五条读（provider_status / autonomy.status 的类型
// 分布 / insights / candidates / suppressions）与检索共用管理窗的同一根 bridge，
// 不另开 WS。
//
// 只让最新一次读取写回：刷新按钮与进入分区会重叠，先发后到会把旧读数盖在新
// 读数上（主窗为此记过这个坑）。

export interface AdminMemorySystem {
  status: Ref<MemoryProviderStatus | null>;
  statusLoading: Ref<boolean>;
  statusError: Ref<string>;
  distribution: Ref<MemoryDistribution | null>;
  distributionLoading: Ref<boolean>;
  distributionError: Ref<string>;
  insights: Ref<MemoryInsights | null>;
  insightsLoading: Ref<boolean>;
  insightsError: Ref<string>;
  personProfile: Ref<MemoryPersonProfile | null>;
  personLoading: Ref<boolean>;
  personError: Ref<string>;
  selectedPersonId: Ref<string>;
  openPerson: (personId: string) => Promise<void>;
  closePerson: () => void;
  suppressions: Ref<MemorySuppression[]>;
  suppressionsLoading: Ref<boolean>;
  suppressionsError: Ref<string>;
  clearingSuppressionId: Ref<string>;
  candidateStatus: Ref<MemoryCandidateStatus>;
  candidates: Ref<MemoryCandidate[]>;
  candidatesTotal: Ref<number | null>;
  candidatesOffset: Ref<number>;
  candidatesPageSize: number;
  candidatesLoading: Ref<boolean>;
  candidatesError: Ref<string>;
  candidatesRead: Ref<boolean>;
  candidateReviewError: Ref<string>;
  reviewingCandidateId: Ref<string>;
  reviewCandidate: (
    id: string,
    status: MemoryCandidateReviewStatus,
    reason?: string,
  ) => Promise<void>;
  scopeChoices: Ref<MemoryScopeOption[]>;
  scope: Ref<string>;
  query: Ref<string>;
  since: Ref<string>;
  until: Ref<string>;
  limit: Ref<number>;
  hits: Ref<MemoryHit[]>;
  shown: Ref<number | null>;
  more: Ref<boolean>;
  searching: Ref<boolean>;
  searched: Ref<boolean>;
  searchError: Ref<string>;
  selectedId: Ref<string>;
  selected: Ref<MemoryHit | null>;
  forgettingId: Ref<string>;
  refreshAll: () => Promise<void>;
  refreshInsights: () => Promise<void>;
  refreshCandidates: () => Promise<void>;
  nextCandidates: () => Promise<void>;
  previousCandidates: () => Promise<void>;
  refreshSuppressions: () => Promise<void>;
  runSearch: () => Promise<void>;
  select: (id: string) => void;
  forget: (id: string) => Promise<void>;
  clearSuppression: (id: string) => Promise<void>;
}

export const MEMORY_SEARCH_LIMITS: number[] = [10, 20, 50];

//: 记忆洞见的读取上限：Core 侧默认 20，管理端只展示这 20 条。
export const MEMORY_INSIGHTS_LIMIT = 20;

// 时间过滤由 Core 按 ISO 8601 校验；日期时间选择器给的是本地时间，这里转成带
// 时区的绝对时刻再发，避免把「本地 10 点」当成 UTC 10 点。
function toIsoParam(value: string): string | null {
  const trimmed = value.trim();
  if (trimmed === "") return null;
  const when = new Date(trimmed);
  if (Number.isNaN(when.getTime())) {
    throw new Error("时间格式不正确：" + trimmed);
  }
  return when.toISOString();
}

export function useAdminMemorySystem(
  request: AdminRequest,
  authed: Ref<boolean>,
): AdminMemorySystem {
  const status = ref<MemoryProviderStatus | null>(null);
  const statusLoading = ref<boolean>(false);
  const statusError = ref<string>("");

  const distribution = ref<MemoryDistribution | null>(null);
  const distributionLoading = ref<boolean>(false);
  const distributionError = ref<string>("");

  const insights = ref<MemoryInsights | null>(null);
  const insightsLoading = ref<boolean>(false);
  const insightsError = ref<string>("");

  const personProfile = ref<MemoryPersonProfile | null>(null);
  const personLoading = ref<boolean>(false);
  const personError = ref<string>("");
  const selectedPersonId = ref<string>("");

  const suppressions = ref<MemorySuppression[]>([]);
  const suppressionsLoading = ref<boolean>(false);
  const suppressionsError = ref<string>("");
  const clearingSuppressionId = ref<string>("");

  const candidateStatus = ref<MemoryCandidateStatus>("candidate");
  const candidates = ref<MemoryCandidate[]>([]);
  const candidatesOffset = ref<number>(0);
  const candidatesPageSize = 50;
  const candidatesTotal = ref<number | null>(null);
  const candidatesLoading = ref<boolean>(false);
  const candidatesError = ref<string>("");
  const candidatesRead = ref<boolean>(false);
  const candidateReviewError = ref<string>("");
  const reviewingCandidateId = ref<string>("");

  const scope = ref<string>("private");
  const query = ref<string>("");
  const since = ref<string>("");
  const until = ref<string>("");
  const limit = ref<number>(20);

  const hits = ref<MemoryHit[]>([]);
  const shown = ref<number | null>(null);
  const more = ref<boolean>(false);
  const searching = ref<boolean>(false);
  const searched = ref<boolean>(false);
  const searchError = ref<string>("");
  const selectedId = ref<string>("");
  const forgettingId = ref<string>("");

  let statusTicket = 0;
  let distributionTicket = 0;
  let insightsTicket = 0;
  let personTicket = 0;
  let suppressionsTicket = 0;
  let candidatesTicket = 0;
  let searchTicket = 0;

  const selected = computed<MemoryHit | null>(
    () => hits.value.find((hit) => hit.id === selectedId.value) ?? null,
  );
  const scopeChoices = computed<MemoryScopeOption[]>(() =>
    scopeOptions(status.value?.byScope ?? [], scope.value),
  );

  async function refreshStatus(): Promise<void> {
    if (!authed.value) return;
    const ticket = ++statusTicket;
    statusLoading.value = true;
    try {
      const payload = await request("memory.provider_status");
      if (ticket !== statusTicket) return;
      status.value = normalizeProviderStatus(payload);
      statusError.value = "";
    } catch (cause) {
      if (ticket !== statusTicket) return;
      statusError.value = "记忆 provider 状态读取失败：" + errorText(cause);
    } finally {
      if (ticket === statusTicket) statusLoading.value = false;
    }
  }

  async function refreshDistribution(): Promise<void> {
    if (!authed.value) return;
    const ticket = ++distributionTicket;
    distributionLoading.value = true;
    try {
      const payload = await request("autonomy.status");
      if (ticket !== distributionTicket) return;
      const next = normalizeDistribution(payload);
      if (next === null) {
        // 读到了应答但没有 memory 字段：这是「没读到」，不是「类型分布为零」。
        distribution.value = null;
        distributionError.value = "autonomy.status 的应答里没有记忆读数。";
      } else {
        distribution.value = next;
        distributionError.value = "";
      }
    } catch (cause) {
      if (ticket !== distributionTicket) return;
      distributionError.value = "记忆类型分布读取失败：" + errorText(cause);
    } finally {
      if (ticket === distributionTicket) distributionLoading.value = false;
    }
  }

  async function refreshInsights(): Promise<void> {
    if (!authed.value) return;
    const ticket = ++insightsTicket;
    insightsLoading.value = true;
    try {
      const payload = await request("memory.insights", {
        limit: MEMORY_INSIGHTS_LIMIT,
      });
      if (ticket !== insightsTicket) return;
      const next = normalizeInsights(payload);
      if (next === null) {
        insights.value = null;
        insightsError.value = "memory.insights 的应答里没有 insights 字段。";
      } else {
        insights.value = next;
        insightsError.value = "";
      }
    } catch (cause) {
      if (ticket !== insightsTicket) return;
      insightsError.value = "记忆洞见读取失败：" + errorText(cause);
    } finally {
      if (ticket === insightsTicket) insightsLoading.value = false;
    }
  }

  // 打开一个人物的档案：这次读只属于这个人，所以切换行时旧档案要真的消失，
  // 不能让上一个人的事实挂在新名字下面。
  async function openPerson(personId: string): Promise<void> {
    if (!authed.value) return;
    const ticket = ++personTicket;
    selectedPersonId.value = personId;
    personProfile.value = null;
    personError.value = "";
    personLoading.value = true;
    try {
      const payload = await request("memory.person", { person_id: personId });
      if (ticket !== personTicket) return;
      const next = normalizePersonProfile(payload);
      if (next === null) {
        personError.value = "memory.person 的应答里没有人物档案。";
      } else {
        personProfile.value = next;
      }
    } catch (cause) {
      if (ticket !== personTicket) return;
      personProfile.value = null;
      personError.value = "人物档案读取失败：" + errorText(cause);
    } finally {
      if (ticket === personTicket) personLoading.value = false;
    }
  }

  function closePerson(): void {
    personTicket += 1;
    selectedPersonId.value = "";
    personProfile.value = null;
    personError.value = "";
    personLoading.value = false;
  }

  async function refreshSuppressions(): Promise<void> {
    if (!authed.value) return;
    const ticket = ++suppressionsTicket;
    suppressionsLoading.value = true;
    try {
      const payload = await request("memory.suppressions", { action: "list" });
      if (ticket !== suppressionsTicket) return;
      suppressions.value = normalizeSuppressions(payload);
      suppressionsError.value = "";
    } catch (cause) {
      if (ticket !== suppressionsTicket) return;
      suppressionsError.value = "抑制列表读取失败：" + errorText(cause);
    } finally {
      if (ticket === suppressionsTicket) suppressionsLoading.value = false;
    }
  }

  async function refreshCandidates(): Promise<void> {
    if (!authed.value) return;
    const ticket = ++candidatesTicket;
    candidatesLoading.value = true;
    try {
      const payload = await request("memory.candidates", {
        status: candidateStatus.value,
        offset: candidatesOffset.value + 1,
        limit: candidatesPageSize,
      });
      if (ticket !== candidatesTicket) return;
      const result: MemoryCandidatesResult = normalizeCandidates(payload);
      candidates.value = result.candidates;
      candidatesTotal.value = result.total;
      candidatesRead.value = true;
      candidatesError.value = "";
      candidateReviewError.value = "";
    } catch (cause) {
      if (ticket !== candidatesTicket) return;
      // 读失败不能留成「这一档没有候选」：清掉行，并记住已经读过一次。
      candidates.value = [];
      candidatesTotal.value = null;
      candidatesRead.value = true;
      candidatesError.value = "知识候选读取失败：" + errorText(cause);
    } finally {
      if (ticket === candidatesTicket) candidatesLoading.value = false;
    }
  }

  async function runSearch(): Promise<void> {
    if (!authed.value) return;
    const ticket = ++searchTicket;
    searching.value = true;
    searchError.value = "";
    try {
      const payload: Record<string, unknown> = {
        query: query.value.trim(),
        scope: scope.value,
        limit: limit.value,
      };
      const sinceIso = toIsoParam(since.value);
      const untilIso = toIsoParam(until.value);
      if (sinceIso !== null) payload.since = sinceIso;
      if (untilIso !== null) payload.until = untilIso;
      const result: MemorySearchResult = normalizeSearchResult(
        await request("memory.search", payload),
      );
      if (ticket !== searchTicket) return;
      hits.value = result.hits;
      shown.value = result.shown;
      more.value = result.more;
      searched.value = true;
    } catch (cause) {
      if (ticket !== searchTicket) return;
      searchError.value = "记忆检索失败：" + errorText(cause);
      searched.value = true;
    } finally {
      if (ticket === searchTicket) searching.value = false;
    }
  }

  async function nextCandidates(): Promise<void> {
    if (candidatesTotal.value === null) return;
    if (candidatesOffset.value + candidatesPageSize >= candidatesTotal.value) return;
    candidatesOffset.value += candidatesPageSize;
    await refreshCandidates();
  }

  async function previousCandidates(): Promise<void> {
    if (candidatesOffset.value === 0) return;
    candidatesOffset.value = Math.max(0, candidatesOffset.value - candidatesPageSize);
    await refreshCandidates();
  }

  async function refreshAll(): Promise<void> {
    if (!authed.value) return;
    await Promise.all([
      refreshStatus(),
      refreshDistribution(),
      refreshInsights(),
      refreshCandidates(),
      refreshSuppressions(),
      runSearch(),
    ]);
    // 档案与洞见里的名单是同一份 Core 数据，刷新读数时一起重读，页面才不留下
    // 一个已经被改掉的人。
    if (selectedPersonId.value !== "") {
      await openPerson(selectedPersonId.value);
    }
  }

  function select(id: string): void {
    selectedId.value = id;
  }

  async function forget(id: string): Promise<void> {
    if (forgettingId.value !== "") return;
    forgettingId.value = id;
    try {
      await request("memory.forget", { assertion_id: id });
      // 遗忘先问 Core，再重读：列表不抢在答案前面改。
      selectedId.value = "";
      await runSearch();
      await Promise.all([refreshStatus(), refreshDistribution()]);
    } catch (cause) {
      searchError.value = "遗忘失败：" + errorText(cause);
    } finally {
      forgettingId.value = "";
    }
  }

  async function clearSuppression(id: string): Promise<void> {
    if (clearingSuppressionId.value !== "") return;
    clearingSuppressionId.value = id;
    try {
      await request("memory.suppressions", { action: "clear", id });
      await refreshSuppressions();
    } catch (cause) {
      suppressionsError.value = "解除抑制失败：" + errorText(cause);
    } finally {
      clearingSuppressionId.value = "";
    }
  }

  async function reviewCandidate(
    id: string,
    status: MemoryCandidateReviewStatus,
    reason: string = "",
  ): Promise<void> {
    if (reviewingCandidateId.value !== "") return;
    reviewingCandidateId.value = id;
    candidateReviewError.value = "";
    try {
      // 先问 Core，再重读当前这一档：审核过的候选会离开待审核列表，
      // 页面不抢在答案前面自己改行。
      await request("memory.review_candidate", {
        candidate_id: id,
        status,
        reason: reason.trim(),
      });
      await refreshCandidates();
    } catch (cause) {
      // 审核失败是这一次点击的结果，与这一档能不能读无关：行留在原地，
      // 错误单独一行，重读成功时清掉。
      candidateReviewError.value = "审核失败：" + errorText(cause);
    } finally {
      reviewingCandidateId.value = "";
    }
  }

  // 换作用域是一次新的范围读取：直接重读，不要求再点一次「检索」。
  watch(candidateStatus, () => {
    candidatesOffset.value = 0;
    void refreshCandidates();
  });

  watch(scope, () => {
    void runSearch();
  });

  watch(
    authed,
    (ready) => {
      if (!ready) return;
      void refreshAll();
    },
    { immediate: true },
  );

  return {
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
    refreshCandidates,
    nextCandidates,
    previousCandidates,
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
    selectedId,
    selected,
    forgettingId,
    refreshAll,
    refreshInsights,
    refreshSuppressions,
    runSearch,
    select,
    forget,
    clearSuppression,
  };
}
