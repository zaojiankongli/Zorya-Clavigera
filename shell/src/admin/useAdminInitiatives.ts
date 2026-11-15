import { computed, ref, watch, type Ref } from "vue";
import type { AdminRequest } from "./useAdminSession";
import type {
  InitiativeCandidate,
  InitiativeSilence,
  InitiativeVerdict,
  InitiativeWould,
  StepEvent,
} from "../composables/useCompanion";
import { errorText } from "./format";

// 管理端的主动提议数据。与 `useAdminSkills` 同一条纪律：管理窗只有一条 WS，
// 这里不引 `useCompanion`，而是把面板需要的命令经同一条 bridge 发出去。
//
// 形状与主窗一致（`initiative.list` 的 candidates/decided/silence/mode/would、
// `initiative.arbitrate` 的 allowed/reason、`project.step.list` 的 steps），
// 面板因此可以原样复用。

export interface AdminInitiatives {
  candidates: Ref<InitiativeCandidate[]>;
  decided: Ref<InitiativeCandidate[]>;
  steps: Ref<StepEvent[]>;
  verdicts: Ref<Record<string, InitiativeVerdict>>;
  silence: Ref<InitiativeSilence | null>;
  // 第一次读取之前没有模式可显示：null 让面板不点亮任何芯片，比先报一个
  // "speak"（Core 的默认值，但不是这台机器当前的值）诚实。
  mode: Ref<string | null>;
  would: Ref<InitiativeWould[]>;
  busy: Ref<boolean>;
  error: Ref<string>;
  refresh: () => Promise<void>;
  decide: (candidateId: string, accept: boolean) => Promise<void>;
  setMode: (mode: string) => Promise<void>;
}

const RECENT_STEPS_MAX = 8;

export function useAdminInitiatives(
  request: AdminRequest,
  authed: Ref<boolean>,
  onEvent?: (handler: (type: string) => void) => () => void,
): AdminInitiatives {
  const candidates = ref<InitiativeCandidate[]>([]);
  const decided = ref<InitiativeCandidate[]>([]);
  const steps = ref<StepEvent[]>([]);
  const verdicts = ref<Record<string, InitiativeVerdict>>({});
  const silence = ref<InitiativeSilence | null>(null);
  const mode = ref<string | null>(null);
  const would = ref<InitiativeWould[]>([]);
  const error = ref("");

  // 两把小锁替代一把大锁：模式切换与候选采纳互不阻塞。共用一把锁会让用户在
  // 切模式时点「采纳」被静默忽略（反之亦然）——主窗为此专门分开过。
  const modeBusy = ref(false);
  const decideBusy = ref(false);
  const busy = computed(() => modeBusy.value || decideBusy.value);

  // 只让最新一次读取写回：切换模式会连发两次读（命令回包与广播），先发后到的
  // 旧口径不能盖住新模式。
  let refreshToken = 0;

  async function arbitrate(list: InitiativeCandidate[]): Promise<void> {
    // 与主窗同规：裁定的两个字段都由 Core 给，读不到就抛给 refresh 的 catch 报
    // 「主动提议读取失败」；替 Core 编一条「暂不出现」是不允许的。
    const next: Record<string, InitiativeVerdict> = {};
    for (const candidate of list) {
      const payload = await request("initiative.arbitrate", {
        candidate_id: candidate.candidate_id,
      });
      const allowed = payload.allowed;
      const reason = payload.reason;
      if (typeof allowed !== "boolean" || typeof reason !== "string" || reason.length === 0) {
        throw new Error("initiative.arbitrate 的应答缺少裁定");
      }
      next[candidate.candidate_id] = { allowed, reason };
    }
    verdicts.value = next;
  }

  async function refresh(): Promise<void> {
    if (!authed.value) return;
    const token = ++refreshToken;
    error.value = "";
    try {
      const payload = await request("initiative.list");
      if (token !== refreshToken) return;
      candidates.value = (payload.candidates as InitiativeCandidate[] | undefined) ?? [];
      decided.value = (payload.decided as InitiativeCandidate[] | undefined) ?? [];
      silence.value = (payload.silence as InitiativeSilence | undefined) ?? null;
      // 模式由 Core 的回包给出（successful list 一定有它：说话器只有一份实现，
      // would_report 无条件存在）。缺字段时退回 "speak" 是替 Core 报一个它没说过的
      // 模式——面板的模式芯片会因此指错。
      const modeText = payload.mode;
      if (typeof modeText !== "string" || modeText.length === 0) {
        throw new Error("initiative.list 的应答缺少 mode");
      }
      mode.value = modeText;
      would.value = (payload.would as InitiativeWould[] | undefined) ?? [];
      await arbitrate(candidates.value);
      // 提议里引用的下一步：面板用它把「已采纳」接到「她已经开始做了」。
      try {
        const stepPayload = await request("project.step.list", { latest: RECENT_STEPS_MAX });
        steps.value = ((stepPayload.steps as StepEvent[] | undefined) ?? []).slice(0, RECENT_STEPS_MAX);
      } catch {
        // 步骤只用于补充说明，读不到不影响提议本身。
        steps.value = [];
      }
    } catch (cause) {
      if (token === refreshToken) error.value = "主动提议读取失败：" + errorText(cause);
    }
  }

  async function setMode(next: string): Promise<void> {
    if (modeBusy.value) return;
    modeBusy.value = true;
    try {
      const payload = await request("initiative.mode.set", { mode: next });
      const modeText = payload.mode;
      if (typeof modeText !== "string" || modeText.length === 0) {
        throw new Error("initiative.mode.set 的应答缺少 mode");
      }
      mode.value = modeText;
      // would 是写成功之后的附读，Core 明确让它 fail-soft（autonomy.py:743）：
      // 读不出来不该把已经生效的这次写报成失败，所以这里保留上一份读数。
      would.value = (payload.would as InitiativeWould[] | undefined) ?? would.value;
      error.value = "";
      await refresh();
    } catch (cause) {
      error.value = "切换开口模式失败：" + errorText(cause);
    } finally {
      modeBusy.value = false;
    }
  }

  async function decide(candidateId: string, accept: boolean): Promise<void> {
    if (decideBusy.value) return;
    decideBusy.value = true;
    error.value = "";
    try {
      // 采纳一条提议就是让那句话离开她的私密空间：分享要先发出去，再由决定
      // 关掉这条提议。拒绝不分享任何东西。
      if (accept) {
        const candidate = candidates.value.find((c) => c.candidate_id === candidateId);
        const thoughtId = (candidate?.payload as { thought_id?: string } | undefined)?.thought_id;
        if (thoughtId) await request("inner.share", { thought_id: thoughtId });
      }
      await request("initiative.decide", { candidate_id: candidateId, accept });
      const next = { ...verdicts.value };
      delete next[candidateId];
      verdicts.value = next;
      // 重读之后才写回：决定过的提议来自 Core，本地删一行会让面板对
      // 刚做出的决定没有任何痕迹。
      await refresh();
    } catch (cause) {
      error.value = "处理提议失败：" + errorText(cause);
      // Core 里的决定可能已经变了：重读一次，别让面板显示与事实相反的状态。
      void refresh();
    } finally {
      decideBusy.value = false;
    }
  }

  watch(
    authed,
    (ready) => {
      if (ready) void refresh();
    },
  );

  // 心跳提出一条候选时 Core 会广播 `initiative.surface`（不是任何一次请求的应答）。
  // 管理端不订阅的话，这一页永远停在加载时的那份：人在这扇窗里看不见她刚提出的
  // 那件事。订阅在页面存活期间不做退订，与 bridge 同一生命周期。
  onEvent?.((type) => {
    if (type === "initiative.surface") void refresh();
  });

  return {
    candidates,
    decided,
    steps,
    verdicts,
    silence,
    mode,
    would,
    busy,
    error,
    refresh,
    decide,
    setMode,
  };
}
