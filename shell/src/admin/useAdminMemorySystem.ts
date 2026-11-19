import { computed, ref, watch, type Ref } from "vue";
import type { AdminRequest } from "./useAdminSession";
import { errorText } from "./format";
import {
  normalizeDistribution,
  normalizeInsights,
  normalizeProviderStatus,
  normalizeSearchResult,
  normalizeSuppressions,
  scopeOptions,
  type MemoryDistribution,
  type MemoryHit,
  type MemoryInsights,
  type MemoryProviderStatus,
  type MemoryScopeOption,
  type MemorySearchResult,
  type MemorySuppression,
} from "./memoryData";

// 管理端「记忆系统」的数据层。四条读（provider_status / autonomy.status 的类型
// 分布 / insights / suppressions）与检索共用管理窗的同一根 bridge，不另开 WS。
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
  suppressions: Ref<MemorySuppression[]>;
  suppressionsLoading: Ref<boolean>;
  suppressionsError: Ref<string>;
  clearingSuppressionId: Ref<string>;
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
  refreshSuppressions: () => Promise<void>;
  runSearch: () => Promise<void>;
  select: (id: string) => void;
  forget: (id: string) => Promise<void>;
  clearSuppression: (id: string) => Promise<void>;
}

export const MEMORY_SEARCH_LIMITS: number[] = [10, 20, 50];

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

  const suppressions = ref<MemorySuppression[]>([]);
  const suppressionsLoading = ref<boolean>(false);
  const suppressionsError = ref<string>("");
  const clearingSuppressionId = ref<string>("");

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
  let suppressionsTicket = 0;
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
      const payload = await request("memory.insights", { limit: 20 });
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

  async function refreshAll(): Promise<void> {
    if (!authed.value) return;
    await Promise.all([
      refreshStatus(),
      refreshDistribution(),
      refreshInsights(),
      refreshSuppressions(),
      runSearch(),
    ]);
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

  // 换作用域是一次新的范围读取：直接重读，不要求再点一次「检索」。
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
    suppressions,
    suppressionsLoading,
    suppressionsError,
    clearingSuppressionId,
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
