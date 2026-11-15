import { ref, watch, type Ref } from "vue";
import type { AdminRequest } from "./useAdminSession";
import type { UserFact } from "../composables/useCompanion";
import { errorText } from "./format";

// 管理端「记忆」半块：她记得的关于你的事，以及她想知道的事。
//
// 这两块全部走请求，不依赖 WS 事件，所以管理端的 bridge 不需要额外的事件通道。
// 设置半块（工具批准、身份历史）依赖事件，留给 bridge 补上订阅之后再做。

export interface AdminMemory {
  userFacts: Ref<UserFact[]>;
  factsError: Ref<string>;
  refreshFacts: () => Promise<void>;
  forgetFact: (assertionId: string) => Promise<void>;
  curiosities: Ref<{ id: string; text: string; source: string; created_at: string }[]>;
  curiosityTotal: Ref<number>;
  curiositySweepAt: Ref<string | null>;
  curiositySweepAdded: Ref<number>;
  curiosityDecided: Ref<
    { id: string; text: string; status: string; decided_at: string | null }[]
  >;
  curiosityDecidedTotal: Ref<number>;
  curiosityError: Ref<string>;
  refreshCuriosities: () => Promise<void>;
  decideCuriosity: (id: string, ask: boolean) => Promise<void>;
  addCuriosity: (text: string) => Promise<void>;
}

// 与主窗同一个数：队列是轻推，不是收件箱。
const CURIOSITY_LIMIT = 50;

export function useAdminMemory(
  request: AdminRequest,
  authed: Ref<boolean>,
): AdminMemory {
  const userFacts = ref<UserFact[]>([]);
  const factsError = ref("");
  const curiosities = ref<{ id: string; text: string; source: string; created_at: string }[]>([]);
  const curiosityTotal = ref(0);
  const curiositySweepAt = ref<string | null>(null);
  const curiositySweepAdded = ref(0);
  const curiosityDecided = ref<
    { id: string; text: string; status: string; decided_at: string | null }[]
  >([]);
  const curiosityDecidedTotal = ref(0);
  const curiosityError = ref("");

  // 只让最新一次读取写回：视图打开时的刷新与遗忘后的刷新会重叠，先发后到会把
  // 刚忘掉的一条放回屏幕（主窗为此专门记过这个坑）。
  let factsTicket = 0;

  async function refreshFacts(): Promise<void> {
    if (!authed.value) return;
    const mine = ++factsTicket;
    try {
      const payload = await request("memory.working", {});
      if (mine !== factsTicket) return;
      userFacts.value = (payload.user_facts as UserFact[] | null) ?? [];
      factsError.value = "";
    } catch (cause) {
      if (mine === factsTicket) factsError.value = "记忆读取失败：" + errorText(cause);
    }
  }

  // 遗忘先问 Core，再重读：列表永远不抢在答案前面改。
  async function forgetFact(assertionId: string): Promise<void> {
    try {
      await request("memory.forget", { assertion_id: assertionId });
      await refreshFacts();
    } catch (cause) {
      factsError.value = "遗忘失败：" + errorText(cause);
    }
  }

  async function refreshCuriosities(): Promise<void> {
    if (!authed.value) return;
    try {
      const payload = await request("curiosity.list", { limit: CURIOSITY_LIMIT });
      curiosities.value =
        (payload.questions as { id: string; text: string; source: string; created_at: string }[]) ??
        [];
      curiosityTotal.value = Number(payload.total ?? 0);
      const sweep = (payload.sweep ?? {}) as { at?: string | null; added?: number };
      curiositySweepAt.value = sweep.at ?? null;
      curiositySweepAdded.value = Number(sweep.added ?? 0);
      curiosityDecided.value =
        (payload.decided as
          | { id: string; text: string; status: string; decided_at: string | null }[]
          | undefined) ?? [];
      curiosityDecidedTotal.value = Number(payload.decided_total ?? 0);
      curiosityError.value = "";
    } catch (cause) {
      // 读取失败不能看起来像「她没有想知道的事」。
      curiosityError.value = "好奇心读取失败：" + errorText(cause);
    }
  }

  async function decideCuriosity(id: string, ask: boolean): Promise<void> {
    try {
      await request("curiosity.decide", { curiosity_id: id, ask });
      await refreshCuriosities();
    } catch (cause) {
      curiosityError.value = "处理问题失败：" + errorText(cause);
    }
  }

  async function addCuriosity(text: string): Promise<void> {
    try {
      await request("curiosity.add", { text, source: "person" });
      await refreshCuriosities();
    } catch (cause) {
      curiosityError.value = "添加问题失败：" + errorText(cause);
    }
  }

  watch(
    authed,
    (ready) => {
      if (!ready) return;
      void refreshFacts();
      void refreshCuriosities();
    },
  );

  return {
    userFacts,
    factsError,
    refreshFacts,
    forgetFact,
    curiosities,
    curiosityTotal,
    curiositySweepAt,
    curiositySweepAdded,
    curiosityDecided,
    curiosityDecidedTotal,
    curiosityError,
    refreshCuriosities,
    decideCuriosity,
    addCuriosity,
  };
}
