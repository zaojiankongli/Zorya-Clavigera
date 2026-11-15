<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import {
  CheckCircle2,
  Clock3,
  FolderKanban,
  HeartHandshake,
  Pause,
  Play,
  Plus,
  RefreshCw,
  ShieldCheck,
  Sparkles,
} from "@lucide/vue";
import type { SendFn } from "./SettingsPanel.vue";
import type { Agreement } from "../composables/useCompanion";
import { describeTechnicalFailure, errorSentence } from "../lib/userFacingError";

const props = defineProps<{
  send: SendFn;
  authed: boolean;
  chatConfigured: boolean;
  conversationId: string;
  // 管理窗收到 project.updated 时递增；面板据此重新读取，不必等人点刷新。
  revision?: number;
  agreements: Agreement[];
  agreementBusy: boolean;
  agreementError: string;
  addAgreement: (text: string) => void;
  supersedeAgreement: (agreementId: string, text: string) => void;
}>();

// P-220: named, with a reason, so a page size is a decision rather than a magic number.
const PROJECT_LIMITS = {
  // Steps shown under a project: enough to see the shape of the work.
  steps: 10,
  // Candidate evidence rows for one step: a picker, not a ledger.
  evidence: 8,
} as const;

// P-226: whether the steps list is a slice. The flag was already in the payload
// (the store computes it from the page it read) -- the panel just never looked.
const stepMore = ref(false);

type ProjectSummary = {
  project_id: string;
  title: string;
  kind: string;
  status: string;
  current_version: number;
  shared_goal: string;
  waiting_on: string | null;
  next_step: string | null;
  revision: number;
  owner: string;
  updated_at: string;
};

type Artifact = {
  artifact_id: string;
  version: number;
  content: string;
  actor: string;
  status: string;
  source_evidence_id: string | null;
};

type Question = { id: string; question: string; status: string };
type Decision = { decision_id: string; question: string; selected_option: string; actor: string };
type NextStep = {
  next_step_id: string;
  text: string;
  status: string;
  waiting_on: string | null;
  actor: string;
  source_evidence_id: string | null;
};
type StepRecord = {
  step_id: string;
  activity_kind: string;
  trigger: string;
  phase: string;
  reason_code: string | null;
  completed_artifact_id: string | null;
  ended_at: string | null;
  created_at: string;
  // The attempt this row is about. Core's retry names the attempt it saw, so
  // without it the shell cannot say "this one, again" (and two retries of the
  // same failure would each be charged).
  attempt_id: string | null;
};
// One node of the trail (P-58): a decision, an open question or a
// disagreement, with the time it happened. Core derives the order; the panel
// only renders it.
type TimelineRow = {
  at: string;
  kind: "decision" | "question" | "disagreement";
  who: string;
  text: string;
  id: string;
  status: string;
};

type ProjectDetail = ProjectSummary & {
  artifacts: Artifact[];
  open_questions: Question[];
  decisions: Decision[];
  next_step: NextStep | null;
  artifact_count: number;
  has_more_artifacts: boolean;
  timeline: TimelineRow[];
};

const projects = ref<ProjectSummary[]>([]);
// The agreement form. One input serves both jobs: an empty box adds a new
// agreement, and "换一句" on a row switches that row's text (the store's
// vocabulary is supersede -- there is no "remove", and inventing one would be
// inventing product semantics).
const agreementDraft = ref("");
const replacingId = ref<string | null>(null);
function startReplace(agreementId: string) {
  replacingId.value = replacingId.value === agreementId ? null : agreementId;
  agreementDraft.value = "";
}
function submitAgreement() {
  const body = agreementDraft.value.trim();
  if (!body) return;
  if (replacingId.value) props.supersedeAgreement(replacingId.value, body);
  else props.addAgreement(body);
  agreementDraft.value = "";
  replacingId.value = null;
}
const selected = ref<ProjectDetail | null>(null);

// The trail's clock (P-58). The times are stored in UTC; the panel shows the
// local clock, and names the day when it is not today -- a trail that spans
// two days must not show the same "15:04" twice.
const clockOf = (at: string) => {
  const when = new Date(at);
  if (Number.isNaN(when.getTime())) return "";
  const time = when.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
  const today = new Date();
  const sameDay =
    when.getFullYear() === today.getFullYear() &&
    when.getMonth() === today.getMonth() &&
    when.getDate() === today.getDate();
  if (sameDay) return time;
  return when.toLocaleDateString("zh-CN", { month: "numeric", day: "numeric" }) + " " + time;
};

// The three kinds are facts about what happened, so the labels say exactly
// that: a choice she made, a question still open, a difference that stood.
// P-151: the trail said WHEN and WHAT, never WHO. A decision she made and a
// decision the person made read identically, and a disagreement -- the one row
// whose whole meaning is 两个人不一致 -- did not say which half was whose. Core
// has carried `who` on every node since P-58; this only renders it.
const WHO_LABELS: Record<string, string> = {
  user: "你",
  companion: "她",
  system: "系统",
};
const whoLabel = (who: string) => WHO_LABELS[who] ?? who;

const timelineKindLabel = (kind: string) =>
  kind === "decision" ? "取舍" : kind === "question" ? "未决" : "分歧";

// How many of the trail's nodes are still open -- the count the old
// "未决问题" heading carried, so nothing the user could read before goes
// missing.
const openQuestionCount = computed(
  () => selected.value?.timeline.filter((row) => row.kind === "question").length ?? 0,
);
const title = ref("");
const goal = ref("");
const nextStepText = ref("");
const waitingOn = ref("");
// Her step must cite a source that exists. `evidence.recent` is the only place
// in the protocol that hands out citable ids, and it drops forgotten evidence --
// so the picker is both the affordance and the honest ceiling: no source, no step.
type CitableEvidence = {
  evidence_id: string;
  kind: string;
  source: string;
  snippet: string;
  occurred_at: string;
};
const nextStepSource = ref("");
const citableSources = ref<CitableEvidence[]>([]);
// P-228: whether the picker is showing a slice.
const citableMore = ref(false);
const busy = ref(false);
// 一次读取还没回来时又来了推送：记下还要再读一次，等这次结束就补上。
// 直接丢弃会让面板停在那次读取开始之前的状态上，看上去却是新的。
const refreshPending = ref(false);
const error = ref("");
// D2.1: "共同项目" and "她的作品" are different lists to a user, so the filter
// rides on the request instead of being a local re-sort of one blended list.
const ownerFilter = ref<"all" | "shared" | "companion">("all");
// The consent ledger decides whether SHE may write at all (维护项目), which is
// a different authorization from autonomous advancement (settings page).
const consent = ref<{ consented: boolean; last_action: string | null; updated_at: string | null } | null>(null);
const consentBusy = ref(false);
const stepBusy = ref(false);
const stepNotice = ref("");
const stepHistory = ref<StepRecord[]>([]);

const selectedId = computed(() => selected.value?.project_id ?? "");
const statusLabel = (status: string) =>
  status === "paused" ? "已暂停" : status === "done" ? "已完成" : "进行中";
const ownerLabel = (owner: string) => (owner === "companion" ? "她的作品" : "共同项目");
const phaseLabel = (phase: string) =>
  ({
    queued: "排队中",
    dispatched: "执行中",
    running: "执行中",
    succeeded: "已完成",
    failed: "失败了",
    cancelled: "已取消",
    interrupted: "被打断",
  })[phase] ?? phase;

// goals-life §6: the UI must distinguish activity kinds, not print the
// internal enum. A step history is one of the few places a user ever sees
// what she was doing, and "memory_curation" tells them nothing.
const kindLabel = (kind: string) =>
  ({
    memory_curation: "整理已有内容",
    story: "写一段故事",
    reading: "读一段材料",
  })[kind] ?? kind;
// Step reasons are machine codes, same problem. A refusal reason lands inside
// a user-facing sentence, so the code has to become a phrase first.
const reasonLabel = (code: string) =>
  ({
    source_invalidated: "来源已失效",
    privacy_locked: "保险库已锁定",
    consent_required: "需要你的同意",
    budget_exhausted: "自主预算用完了",
    foreground_preempted: "你说话时先让开了",
    deadline_exceeded: "超出了时间上限",
    no_material: "没有可用的材料",
    retry_exhausted: "已经试够了次数",
    provider_unconfigured: "没有配置模型",
    provider_failed: "模型没有完成",
    invalid_request: "请求本身不成立",
    idempotency_conflict: "同样的请求已经在进行",
    revision_conflict: "项目在这期间变了",
    cancelled: "被取消",
    interrupted: "被中断",
  })[code] ?? code;
// A step needs a source to cite: a companion completion without evidence is
// refused by Core, so the button is only honest when the next step carries one.
const canRunStep = computed(
  () =>
    !!selected.value &&
    selected.value.owner === "companion" &&
    !!consent.value?.consented &&
    selected.value.status === "active" &&
    !!selected.value.next_step?.source_evidence_id,
);

async function refresh() {
  if (!props.authed) return;
  if (busy.value) {
    refreshPending.value = true;
    return;
  }
  busy.value = true;
  error.value = "";
  try {
    const reply = await props.send(
      "project.list",
      ownerFilter.value === "all" ? {} : { owner: ownerFilter.value },
      ["project.state"],
    );
    projects.value = (reply.payload.projects as ProjectSummary[] | undefined) ?? [];
    const keep = projects.value.find((item) => item.project_id === selectedId.value);
    const first = keep ?? projects.value[0];
    if (first) await loadProject(first.project_id);
    else selected.value = null;
  } catch (cause) {
    error.value = errorSentence(cause);
  } finally {
    busy.value = false;
    if (refreshPending.value) {
      refreshPending.value = false;
      void refresh();
    }
  }
}

async function refreshConsent() {
  if (!props.authed) return;
  try {
    // Read-only: no action field, so Core answers the current state without
    // appending a ledger row.
    const reply = await props.send("project.companion.consent", {}, ["project.consent"]);
    consent.value = reply.payload as unknown as NonNullable<typeof consent.value>;
  } catch (cause) {
    error.value = errorSentence(cause);
  }
}

async function setConsent(grant: boolean) {
  consentBusy.value = true;
  error.value = "";
  try {
    const reply = await props.send(
      "project.companion.consent",
      { action: grant ? "grant" : "revoke" },
      ["project.consent"],
    );
    consent.value = reply.payload as unknown as NonNullable<typeof consent.value>;
  } catch (cause) {
    error.value = errorSentence(cause);
  } finally {
    consentBusy.value = false;
  }
}

async function loadProject(projectId: string) {
  const reply = await props.send(
    "project.get",
    { project_id: projectId },
    ["project.state"],
  );
  selected.value = reply.payload.project as ProjectDetail;
  nextStepText.value = selected.value.next_step?.text ?? "";
  waitingOn.value = selected.value.next_step?.waiting_on ?? "";
  nextStepSource.value = selected.value.next_step?.source_evidence_id ?? "";
  void loadCitableSources();
  await loadStepHistory(projectId);
}

async function loadStepHistory(projectId: string) {
  try {
    // The authoritative query (not an event replay): what finished, oldest first.
    const reply = await props.send(
      "project.step.list",
      { project_id: projectId, limit: PROJECT_LIMITS.steps },
      ["project.step.list"],
    );
    // P-226: Core answers from a limit+1 read, so the panel can say whether the
    // history below is everything.
    stepMore.value = Boolean(reply.payload.has_more);
    stepHistory.value = (reply.payload.steps as StepRecord[] | undefined) ?? [];
  } catch (cause) {
    // 清单要清空（上一个项目的步骤不能留着），但「一条都没有」是假话，要说出来。
    stepHistory.value = [];
    error.value = describeTechnicalFailure("步骤历史没能读出来", cause);
  }
}

/** D2.5: the user presses the button; SHE still does the work (actor=-
 * companion) and Core cites the next step's own evidence. The reply is the
 * terminal snapshot — execute() awaits it — so no polling is needed here. */
// The step kind mirrors what Core actually has executors for: only the local
// curation kind exists without a Provider, so offering story/reading offline
// would be a button that can only fail. Core re-checks anyway (normalize
// refuses unknown kinds) — the UI gate is for honesty, not authority.
const kindOptions = computed(() => {
  const options = [{ id: "memory_curation", label: "整理现有内容" }];
  if (props.chatConfigured) {
    options.push({ id: "story", label: "写一段故事" }, { id: "reading", label: "读一段材料" });
  }
  return options;
});
const stepKind = ref("memory_curation");
const stepKindHint = computed(() => {
  if (stepKind.value === "story") return "她会基于项目已有内容写一段新的片段（需要已配置模型，消耗自主预算）。";
  if (stepKind.value === "reading") return "她会读一段允许的材料并记下理解（需要已配置模型，消耗自主预算）。";
  return "她会在本机整理当前进展并保存为新的一个版本；不联网、不消耗预算。";
});

/** Run the SAME step again (Core's retry).

  * A step that was interrupted or failed can run again: the inputs are frozen,
    so it is the same work, not a new one. A CANCELLED step is never revived
    (the user said stop) and a succeeded one is already done -- so the button
    only shows for the first two.
  * The attempt id names which failure is being retried, and the retry key is
    stable per (step, attempt) so a double click cannot open two attempts. */
async function retryStep(record: StepRecord) {
  if (stepBusy.value || !selected.value || !record.attempt_id) return;
  stepBusy.value = true;
  stepNotice.value = "";
  try {
    const reply = await props.send(
      "project.step.retry",
      {
        project_id: selected.value.project_id,
        step_id: record.step_id,
        expected_attempt_id: record.attempt_id,
        retry_key: `retry:${record.step_id}:${record.attempt_id}`,
      },
      ["project.step.state"],
    );
    const retried = (reply.payload as { step?: StepRecord } | undefined)?.step ?? null;
    stepNotice.value = retried
      ? retried.phase === "succeeded"
        ? "她刚又做完了一步。"
        : `这一次还是没完成：${phaseLabel(retried.phase)}${retried.reason_code ? `（${reasonLabel(retried.reason_code)}）` : ""}`
      : "她又试了一次。";
    await loadProject(selected.value.project_id);
  } catch (cause) {
    // A refusal (the attempts are used up, the step was cancelled, the attempt
    // moved on) is a message, not a silent retry: the user decides what next.
    stepNotice.value = errorSentence(cause);
  } finally {
    stepBusy.value = false;
  }
}

// 双方轮流贡献 (P-67): the trail above shows the decisions and the open
// questions, and until now only the OTHER side could add any. The person
// takes a turn too.
// P-150: a third kind. A decision is a choice that was made; a disagreement is a
// position that still stands -- §10 keeps them apart, so the form does too.
const contributeKind = ref<"decision" | "question" | "disagreement">("decision");
const contributeQuestion = ref("");
const contributeOption = ref("");
const contributeSource = ref("");

async function contribute() {
  if (!selected.value || busy.value) return;
  const question = contributeQuestion.value.trim();
  if (!question) return;
  const source = contributeSource.value.trim() || undefined;
  try {
    if (contributeKind.value === "decision") {
      const option = contributeOption.value.trim();
      if (!option) return;
      await props.send(
        "project.decision.add",
        {
          project_id: selected.value.project_id,
          question,
          selected_option: option,
          actor: "user",
          source_evidence_id: source,
        },
        ["project.state"],
      );
    } else if (contributeKind.value === "disagreement") {
      // P-150: 分歧 is a turn too. §10 keeps a decision and a standing difference
      // apart, so this records the position -- not a choice that was made.
      const position = contributeOption.value.trim();
      if (!position) return;
      await props.send(
        "project.disagree.add",
        {
          project_id: selected.value.project_id,
          topic: question,
          position,
          actor: "user",
          source_evidence_id: source,
        },
        ["project.state"],
      );
    } else {
      await props.send(
        "project.question.add",
        {
          project_id: selected.value.project_id,
          question,
          actor: "user",
          source_evidence_id: source,
        },
        ["project.state"],
      );
    }
    contributeQuestion.value = "";
    contributeOption.value = "";
    contributeSource.value = "";
    await loadProject(selected.value.project_id);
  } catch (cause) {
    error.value = errorSentence(cause);
  }
}

// §10: a disagreement is not a decision. It stays standing until the two sides
// converge, so "settled" is something a person says -- and until this slice the
// protocol could record one and settle one with no surface doing either.
async function settleDisagreement(row: TimelineRow) {
  if (!selected.value || busy.value) return;
  try {
    await props.send(
      "project.disagree.settle",
      { project_id: selected.value.project_id, disagreement_id: row.id, actor: "user" },
      ["project.state"],
    );
    await loadProject(selected.value.project_id);
  } catch (cause) {
    error.value = errorSentence(cause);
  }
}

/** Which steps may run again: interrupted or failed. Not cancelled, not done. */
function canRetry(record: StepRecord): boolean {
  return (record.phase === "interrupted" || record.phase === "failed") && !!record.attempt_id;
}

// P-147: the same interrupted/failed step also needs a "stop asking" entrance.
// The retry button answers "try again"; without a cancel the only other option is
// to keep seeing the same row forever, and `project.step.cancel` existed in the
// protocol with no caller. A cancelled step is never revived (Core's rule), so
// this deliberately asks first -- saying stop is a decision, not a toggle.
const cancellingStepId = ref("");

async function cancelStep(record: StepRecord) {
  if (stepBusy.value || !selected.value) return;
  stepBusy.value = true;
  cancellingStepId.value = record.step_id;
  stepNotice.value = "";
  try {
    const reply = await props.send(
      "project.step.cancel",
      { project_id: selected.value.project_id, step_id: record.step_id },
      ["project.step.state"],
    );
    const cancelled = (reply.payload as { step?: StepRecord } | undefined)?.step ?? null;
    stepNotice.value = cancelled
      ? "这一步先不做了。已经做完的产物会留着。"
      : "这一步先不做了。";
    await loadProject(selected.value.project_id);
  } catch (cause) {
    stepNotice.value = errorSentence(cause);
  } finally {
    stepBusy.value = false;
    cancellingStepId.value = "";
  }
}

async function runStep() {
  if (!selected.value || !canRunStep.value) return;
  stepBusy.value = true;
  stepNotice.value = "";
  try {
    const reply = await props.send(
      "project.step.execute",
      {
        project_id: selected.value.project_id,
        activity_kind: stepKind.value,
        actor: "companion",
        trigger: "manual",
        idempotency_key: crypto.randomUUID(),
        expected_project_revision: selected.value.revision,
        input_refs: [{ source_id: selected.value.next_step?.source_evidence_id }],
      },
      ["project.step.state"],
    );
    const record = (reply.payload.step as StepRecord) ?? null;
    stepNotice.value = record
      ? record.phase === "succeeded"
        ? "她刚完成了一步，产物已经保存。"
        : `这一步没有完成：${phaseLabel(record.phase)}${record.reason_code ? `（${reasonLabel(record.reason_code)}）` : ""}`
      : "";
    await loadProject(selected.value.project_id);
  } catch (cause) {
    // A refused step (consent revoked mid-click, revision moved) is a message,
    // not a silent retry: the user decides what happens next.
    stepNotice.value = errorSentence(cause);
  } finally {
    stepBusy.value = false;
  }
}

async function createProject() {
  const projectTitle = title.value.trim();
  if (!projectTitle || !props.authed) return;
  busy.value = true;
  error.value = "";
  try {
    const reply = await props.send(
      "project.create",
      { title: projectTitle, shared_goal: goal.value.trim() },
      ["project.state"],
    );
    const project = reply.payload.project as ProjectDetail;
    title.value = "";
    goal.value = "";
    selected.value = project;
    await refreshListOnly();
  } catch (cause) {
    error.value = errorSentence(cause);
  } finally {
    busy.value = false;
  }
}

async function refreshListOnly() {
  const reply = await props.send("project.list", {}, ["project.state"]);
  projects.value = (reply.payload.projects as ProjectSummary[] | undefined) ?? [];
}

async function setStatus(status: "active" | "paused") {
  if (!selected.value) return;
  busy.value = true;
  try {
    const reply = await props.send(
      "project.status",
      { project_id: selected.value.project_id, status },
      ["project.state"],
    );
    selected.value = reply.payload.project as ProjectDetail;
    await refreshListOnly();
  } catch (cause) {
    error.value = errorSentence(cause);
  } finally {
    busy.value = false;
  }
}

async function loadCitableSources() {
  if (!props.authed || !props.conversationId) {
    citableSources.value = [];
    return;
  }
  try {
    const reply = await props.send(
      "evidence.recent",
      { conversation_id: props.conversationId, limit: PROJECT_LIMITS.evidence },
      ["evidence.recent"],
    );
    // P-228: Core answers from a limit+1 read, so the picker can say whether the
    // list it offers is everything.
    citableMore.value = Boolean(reply.payload.more);
    citableSources.value = (reply.payload.items as CitableEvidence[]) ?? [];
  } catch (cause) {
    // 选不中证据就等于不能引用任何东西：空选择器会被读成「没有可引用的」。
    citableSources.value = [];
    error.value = describeTechnicalFailure("可引用的证据没能读出来", cause);
  }
}

async function saveNextStep() {
  if (!selected.value || !nextStepText.value.trim()) return;
  busy.value = true;
  try {
    const reply = await props.send(
      "project.next_step.set",
      {
        project_id: selected.value.project_id,
        text: nextStepText.value.trim(),
        status: waitingOn.value.trim() ? "waiting" : "ready",
        waiting_on: waitingOn.value.trim() || undefined,
        source_evidence_id: nextStepSource.value || undefined,
      },
      ["project.state"],
    );
    selected.value = reply.payload.project as ProjectDetail;
    await refreshListOnly();
  } catch (cause) {
    error.value = errorSentence(cause);
  } finally {
    busy.value = false;
  }
}

// 会话变了就重取可引用的证据：管理端的「证据来源会话」可以随时改，主窗切
// 会话时同样适用——否则挑到的证据仍来自上一段会话。
watch(() => props.conversationId, () => { void loadCitableSources(); });
// 管理窗收到 project.updated 时 revision 加一；重新读取，让人不必点刷新。
watch(() => props.revision, () => { void refresh(); });

watch(() => props.authed, (authed) => {
  if (authed) {
    void refresh();
    void refreshConsent();
  }
});
watch(ownerFilter, () => void refresh());
onMounted(() => {
  void refresh();
  void refreshConsent();
});
</script>

<template>
  <section class="project-panel" data-testid="project-panel">
    <header class="project-header">
      <div>
        <span class="eyebrow">PROJECTS</span>
        <h1>一起做完的事</h1>
        <p>项目、版本、取舍和下一步都从 Core 恢复，不由页面单独保存。</p>
      </div>
      <button class="icon-button ghost" title="刷新项目" aria-label="刷新项目" :disabled="!authed || busy" @click="refresh">
        <RefreshCw :size="17" />
      </button>
    </header>

    <!-- 约定 (11.5): Core had agreement.list / agreement.add /
         agreement.supersede all along and the shell used none of them, so the user
         could neither see 「我们之间的约定」 nor make one -- while §11.5 says the
         agreements steer how she listens, suggests and stays silent. -->
    <section class="agreement-card" data-testid="agreement-card">
      <div class="section-heading">
        <h3><HeartHandshake :size="15" />我们之间的约定</h3>
        <span>{{ agreements.length }} 条</span>
      </div>
      <p v-if="agreementError" class="error" role="status" data-testid="agreement-error">{{ agreementError }}</p>
      <ul v-if="agreements.length" class="agreement-list" data-testid="agreement-list">
        <li v-for="item in agreements" :key="item.agreement_id" class="agreement-row" :data-replacing="replacingId === item.agreement_id">
          <span class="agreement-text">{{ item.text }}</span>
          <button
            class="icon-button ghost"
            type="button"
            :disabled="agreementBusy"
            :data-testid="'agreement-replace-' + item.agreement_id"
            @click="startReplace(item.agreement_id)"
          >换一句</button>
        </li>
      </ul>
      <p v-else class="muted" data-testid="agreement-empty">
        还没有约定。写下你们说好的事——她之后会照着它听、照着它建议。
      </p>
      <div class="agreement-form">
        <input
          v-model="agreementDraft"
          class="agreement-input"
          type="text"
          maxlength="200"
          :placeholder="replacingId ? '换掉这一条…' : '再定一条…'"
          aria-label="约定的内容"
          data-testid="agreement-input"
          @keyup.enter="submitAgreement"
        />
        <button
          class="goal-accept"
          type="button"
          :disabled="agreementBusy || !agreementDraft.trim()"
          data-testid="agreement-submit"
          @click="submitAgreement"
        >{{ replacingId ? "换" : "记下" }}</button>
      </div>
    </section>

    <div class="consent-row" data-testid="project-consent">
      <ShieldCheck :size="16" />
      <div class="consent-text">
        <span>允许她维护自己的作品</span>
        <span class="muted">同意后她可以创建和推进自己的项目；撤回会立即停止她的新写入，已有作品仍可查看。</span>
      </div>
      <button
        v-if="!consent?.consented"
        data-testid="consent-grant"
        :disabled="consentBusy || !authed"
        @click="setConsent(true)"
      >同意</button>
      <button
        v-else
        class="consent-revoke"
        data-testid="consent-revoke"
        :disabled="consentBusy || !authed"
        @click="setConsent(false)"
      >撤回同意</button>
    </div>

    <div class="owner-filter" role="group" aria-label="按归属筛选" data-testid="project-owner-filter">
      <button
        v-for="choice in [
          { id: 'all', label: '全部' },
          { id: 'shared', label: '共同项目' },
          { id: 'companion', label: '她的作品' },
        ]"
        :key="choice.id"
        :aria-pressed="ownerFilter === choice.id"
        @click="ownerFilter = choice.id as 'all' | 'shared' | 'companion'"
      >{{ choice.label }}</button>
    </div>

    <form class="project-create" @submit.prevent="createProject">
      <div class="create-title"><FolderKanban :size="17" /><strong>新建共同项目</strong></div>
      <input v-model="title" aria-label="项目名称" placeholder="例如：共同写完第一章" />
      <input v-model="goal" aria-label="共同目标" placeholder="共同目标（可选）" />
      <button type="submit" :disabled="!authed || busy || !title.trim()"><Plus :size="15" />创建</button>
    </form>

    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <div v-if="!projects.length" class="project-empty">
      <FolderKanban :size="28" />
      <p>{{ ownerFilter === "companion" ? "她还没有自己的作品。先在上方同意，然后由她开始第一步。" : "还没有共同项目。先创建一个，下一次回来会从这里继续。" }}</p>
    </div>

    <div v-else class="project-layout">
      <aside class="project-list" aria-label="共同项目列表">
        <button
          v-for="project in projects"
          :key="project.project_id"
          class="project-list-item"
          :class="{ selected: project.project_id === selectedId }"
          @click="loadProject(project.project_id)"
        >
          <span class="project-list-title">{{ project.title }}</span>
          <span class="project-list-meta">
            <span class="owner-badge" :data-owner="project.owner">{{ ownerLabel(project.owner) }}</span>
            <span>{{ statusLabel(project.status) }}</span>
            <span>v{{ project.current_version }}</span>
          </span>
          <span v-if="project.next_step" class="project-list-next">{{ project.next_step }}</span>
        </button>
      </aside>

      <article v-if="selected" class="project-detail">
        <header class="detail-heading">
          <div>
            <span class="project-kind"><span class="owner-badge" :data-owner="selected.owner">{{ ownerLabel(selected.owner) }}</span></span>
            <h2>{{ selected.title }}</h2>
            <p v-if="selected.shared_goal">{{ selected.shared_goal }}</p>
          </div>
          <div class="detail-actions">
            <span class="status-label" :class="{ online: selected.status === 'active' }">{{ statusLabel(selected.status) }}</span>
            <button v-if="selected.status === 'active'" class="icon-button ghost" title="暂停项目" aria-label="暂停项目" :disabled="busy" @click="setStatus('paused')"><Pause :size="15" /></button>
            <button v-else-if="selected.status === 'paused'" class="icon-button ghost" title="恢复项目" aria-label="恢复项目" :disabled="busy" @click="setStatus('active')"><Play :size="15" /></button>
          </div>
        </header>

        <!-- D2.3: the work itself comes first; versions, then next step, then
             the control surfaces. A visitor reads what she made before they
             meet any form. -->
        <section class="project-section">
          <div class="section-heading"><h3>最近版本</h3><span>{{ selected.artifact_count }} 个版本<span v-if="selected.has_more_artifacts"> · 仅显示最近窗口</span></span></div>
          <div v-if="selected.artifacts.length" class="artifact-list">
            <div v-for="artifact in selected.artifacts.slice().reverse()" :key="artifact.artifact_id" class="artifact-row">
              <div class="artifact-meta"><span>v{{ artifact.version }}</span><span>{{ artifact.actor }}</span><span v-if="artifact.status === 'completed'"><CheckCircle2 :size="13" /></span></div>
              <p>{{ artifact.content }}</p>
            </div>
          </div>
          <p v-else class="muted">还没有产物。</p>
        </section>

        <section v-if="selected.owner === 'companion'" class="step-card" data-testid="companion-step-card">
          <div class="section-heading"><h3><Sparkles :size="15" />让她做一步</h3></div>
          <div class="step-kind-row">
            <label class="step-kind">
              这一步做什么
              <select v-model="stepKind" data-testid="step-kind" aria-label="这一步做什么">
                <option v-for="option in kindOptions" :key="option.id" :value="option.id">{{ option.label }}</option>
              </select>
            </label>
            <span v-if="!chatConfigured" class="muted">未配置模型：现在只能做本机整理，不联网。</span>
          </div>
          <p class="muted" data-testid="step-kind-hint">
            {{ canRunStep ? stepKindHint
              : !consent?.consented
                ? "先在上方同意她维护自己的作品，并给项目写一个下一步。"
                : "给项目写一个可执行的下一步（带来源），按钮才会生效。"
            }}
          </p>
          <button
            class="step-run"
            data-testid="step-run"
            :disabled="stepBusy || !canRunStep"
            @click="runStep"
          ><Sparkles :size="14" />{{ stepBusy ? "她正在做…" : "做一步" }}</button>
          <p v-if="stepNotice" class="step-notice" role="status" data-testid="step-notice">{{ stepNotice }}</p>
          <p v-if="stepHistory.length" class="muted small" data-testid="step-shown">
            显示 {{ stepHistory.length }} 步
            <span v-if="stepMore">，更早的没列出</span>
            <span v-else data-testid="step-complete">，已经是最早的一步</span>。
          </p>
          <ul v-if="stepHistory.length" class="step-history" data-testid="step-history">

            <li v-for="record in stepHistory" :key="record.step_id" :data-phase="record.phase">
              <span>{{ phaseLabel(record.phase) }}</span>
              <span>{{ kindLabel(record.activity_kind) }}</span>
              <span>{{ record.trigger === "autonomous" ? "自主" : "手动" }}</span>
              <span class="muted">{{ record.ended_at?.replace("T", " ").slice(0, 16) }}</span>
              <!-- She was interrupted (you spoke while she was writing); the same
                   step can run again. A cancelled step is never revived. -->
              <button
                v-if="canRetry(record)"
                class="inner-action"
                type="button"
                data-testid="step-retry"
                :disabled="stepBusy"
                @click="retryStep(record)"
              >再试一次</button>
              <!-- P-147: "stop asking" next to "try again". Two clicks, because
                   a cancelled step is never revived -- the person is deciding
                   that she should not do it, not muting one row. -->
              <button
                v-if="canRetry(record) && cancellingStepId !== record.step_id"
                class="inner-action"
                type="button"
                data-testid="step-cancel"
                :disabled="stepBusy"
                @click="cancellingStepId = record.step_id"
              >不用做了</button>
              <button
                v-else-if="cancellingStepId === record.step_id"
                class="inner-action"
                type="button"
                data-testid="step-cancel-confirm"
                :disabled="stepBusy"
                @click="cancelStep(record)"
              >确认不用做了？</button>
            </li>
          </ul>
        </section>

        <section class="next-step-card">
          <div class="section-heading"><h3>下一步</h3><span v-if="selected.waiting_on">等待：{{ selected.waiting_on }}</span></div>
          <div class="next-step-form">
            <input v-model="nextStepText" aria-label="下一步内容" placeholder="写下可执行的下一步" />
            <input v-model="waitingOn" aria-label="等待谁" placeholder="等待谁（可选）" />
            <select v-model="nextStepSource" aria-label="下一步来源" data-testid="next-step-source">
              <option value="">不指定来源（这一步不能交给她做）</option>
              <option v-for="item in citableSources" :key="item.evidence_id" :value="item.evidence_id">
                {{ item.snippet || item.kind }} · {{ item.occurred_at.slice(5, 16) }}
              </option>
            </select>
            <!-- P-229: three states, not two. With no conversation scope the picker used
             to say NOTHING at all -- and "there is no scope" is a different fact
             from "this conversation has no citable sources". -->
        <p v-if="!conversationId" class="muted small" data-testid="evidence-no-scope">
          还没有打开任何对话，所以选不到来源。
        </p>
        <p v-if="citableSources.length" class="muted small" data-testid="evidence-shown">
              显示 {{ citableSources.length }} 条可选来源
              <span v-if="citableMore">，更早的没列出</span>
              <span v-else data-testid="evidence-complete">，已经是这段对话的全部</span>。
            </p>
            <p
              v-if="conversationId && !citableSources.length"
              class="muted"
              data-testid="evidence-empty"
            >
              这段对话里还没有可引用的来源；没有来源她就只能空着手。
            </p>
            <button type="button" :disabled="busy || !nextStepText.trim()" @click="saveNextStep">保存</button>
          </div>
        </section>

        <!-- 走到这一步的经过 (P-58) -->
        <!--
             The decisions, the open questions and the disagreements used to be
             three separate lists, and none of them said WHEN. So the user could
             not see the order the reasoning unfolded in -- and "why are we doing
             this" had no answer, because a decision that came before a question
             looked like one that came after. One trail, one order, one clock.
             The versions stay in their own section (D2.3: the work comes
             first).
        -->
        <section class="project-section" data-testid="project-timeline">
          <div class="section-heading">
            <h3><Clock3 :size="15" />走到这一步的经过</h3>
            <span>{{ selected.timeline.length }} 个节点<span v-if="openQuestionCount"> · {{ openQuestionCount }} 个未决</span></span>
          </div>
          <ol v-if="selected.timeline.length" class="timeline-list">
            <li v-for="row in selected.timeline" :key="row.kind + '-' + row.id" class="timeline-row">
              <span class="timeline-time">{{ clockOf(row.at) }}</span>
              <span class="timeline-kind" :data-kind="row.kind">{{ timelineKindLabel(row.kind) }}</span>
              <span class="timeline-who" :data-who="row.who" data-testid="timeline-who">{{ whoLabel(row.who) }}</span>
              <span class="timeline-text">{{ row.text }}</span>
              <!-- Still standing: the two of you have not converged yet. -->
              <button
                v-if="row.kind === 'disagreement' && row.status === 'open'"
                type="button"
                class="inner-action"
                data-testid="disagreement-settle"
                :disabled="busy"
                @click="settleDisagreement(row)"
              >说开了</button>
            </li>
          </ol>
          <p v-else class="muted">还没有记录下任何取舍或问题。</p>
        </section>

        <!-- 双方轮流贡献 (P-67) -->
        <!--
             The trail above shows the decisions and the open questions -- and
             until now only the OTHER side could put any there. A shared
             project is 双方轮流贡献 (shared-culture §6), so the person takes a
             turn too: a choice they made, or a question they are asking.
        -->
        <section class="project-section" data-testid="project-contribute">
          <div class="section-heading"><h3><Plus :size="15" />记一条</h3></div>
          <div class="contribute-form">
            <select v-model="contributeKind" aria-label="记什么" data-testid="contribute-kind">
              <option value="decision">一个取舍</option>
              <option value="question">一个问题</option>
              <option value="disagreement">一处分歧</option>
            </select>
            <input
              v-model="contributeQuestion"
              class="contribute-input"
              aria-label="要定的是哪件事"
              placeholder="要定的是哪件事？"
              data-testid="contribute-question"
            />
            <input
              v-if="contributeKind === 'decision' || contributeKind === 'disagreement'"
              v-model="contributeOption"
              class="contribute-input"
              :aria-label="contributeKind === 'disagreement' ? '你站哪一边' : '定了哪一个'"
              :placeholder="contributeKind === 'disagreement' ? '你怎么看？（一处分歧不是取舍）' : '定了哪一个？'"
              data-testid="contribute-option"
            />
            <select v-model="contributeSource" aria-label="来源" data-testid="contribute-source">
              <option value="">不指定来源</option>
              <option v-for="item in citableSources" :key="item.evidence_id" :value="item.evidence_id">
                {{ item.snippet || item.kind }} · {{ item.occurred_at.slice(5, 16) }}
              </option>
            </select>
            <button
              type="button"
              :disabled="
                busy ||
                !contributeQuestion.trim() ||
                (contributeKind !== 'question' && !contributeOption.trim())
              "
              data-testid="contribute-submit"
              @click="contribute"
            >记下</button>
          </div>
        </section>
      </article>
    </div>
  </section>
</template>

<style scoped>
.agreement-card { margin: 0 0 16px; padding: 12px 14px; border: 1px solid var(--line); border-radius: 12px; background: var(--surface); }
.agreement-list { list-style: none; margin: 0 0 8px; padding: 0; display: grid; gap: 6px; }
.agreement-row { display: flex; align-items: center; gap: 8px; justify-content: space-between; }
.agreement-text { font-size: 13px; line-height: 1.6; }
.agreement-form { display: flex; gap: 6px; align-items: center; }
.agreement-input { flex: 1 1 auto; min-width: 0; font-size: 13px; padding: 6px 9px; border-radius: 8px; border: 1px solid var(--line); background: var(--surface); color: var(--ink); }
.agreement-card { margin: 0 0 16px; padding: 12px 14px; border: 1px solid var(--line); border-radius: 12px; background: var(--surface); }
.agreement-list { list-style: none; margin: 0 0 8px; padding: 0; display: grid; gap: 6px; }
.agreement-row { display: flex; align-items: center; gap: 8px; justify-content: space-between; }
.agreement-text { font-size: 13px; line-height: 1.6; }
.agreement-form { display: flex; gap: 6px; align-items: center; }
.agreement-input { flex: 1 1 auto; min-width: 0; font-size: 13px; padding: 6px 9px; border-radius: 8px; border: 1px solid var(--line); background: var(--surface); color: var(--ink); }
.project-panel { display: grid; gap: 20px; }
.contribute-form { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.contribute-input { flex: 1 1 180px; min-width: 0; font-size: 12px; padding: 5px 9px; border-radius: 8px; border: 1px solid var(--line); background: var(--surface); color: var(--ink); }
.timeline-list { margin: 0; padding: 0 0 0 4px; list-style: none; display: grid; gap: 6px; }
.timeline-row { display: flex; align-items: baseline; gap: 7px; font-size: 12px; line-height: 1.6; }
.timeline-who { font-size: 10px; padding: 0 5px; border: 1px solid var(--line); border-radius: 6px; color: var(--muted); background: var(--surface, #fff); }
.timeline-time { flex: none; color: var(--muted); font-size: 10px; min-width: 62px; }
.timeline-kind { flex: none; font-size: 10px; color: var(--muted); border: 1px solid var(--line); border-radius: 6px; padding: 0 5px; }
.timeline-kind[data-kind="question"] { color: var(--warning); border-color: var(--warning-line); }
.timeline-text { min-width: 0; overflow-wrap: anywhere; }
.consent-row { display: flex; align-items: center; gap: 10px; padding: 12px 14px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface-soft); color: var(--accent); }
.consent-text { flex: 1; min-width: 0; display: grid; gap: 2px; color: inherit; font-size: 13px; }
.consent-row button { border: 1px solid var(--accent-line); border-radius: 7px; padding: 7px 12px; background: var(--accent-soft); color: var(--accent-strong); font-size: 12px; white-space: nowrap; }
.consent-row button.consent-revoke { border-color: var(--rose-line); background: var(--rose-soft); color: var(--rose-strong); }
.owner-filter { display: flex; gap: 6px; }
.owner-filter button { border: 1px solid var(--line); border-radius: 18px; padding: 6px 13px; background: transparent; color: var(--muted); font-size: 12px; }
.owner-filter button[aria-pressed="true"] { border-color: #a6c3b2; background: var(--accent-soft); color: var(--accent-strong); }
.owner-badge { border: 1px solid var(--accent-line); border-radius: 10px; padding: 1px 7px; font-size: 10px; color: var(--accent-strong); background: var(--accent-faint); }
.owner-badge[data-owner="companion"] { border-color: #cbb8d8; background: #f6f1fa; color: #6b4a86; }
.step-card { margin: 16px 0 0; padding: 13px; border-radius: 8px; background: #f6f1fa; display: grid; gap: 9px; }
.step-kind-row { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.step-kind { display: inline-flex; align-items: center; gap: 7px; font-size: 12px; color: var(--muted); }
.step-kind select { border: 1px solid var(--line); border-radius: 7px; padding: 7px 9px; background: white; color: inherit; font: inherit; font-size: 12px; }
.step-card .section-heading h3 { color: #6b4a86; }
.step-run { justify-self: start; display: inline-flex; align-items: center; gap: 6px; border: 1px solid #b9a3cc; border-radius: 7px; padding: 8px 14px; background: #efe7f6; color: #54376e; font-size: 12px; }
.step-run:disabled { opacity: .55; }
.step-notice { margin: 0; font-size: 12px; color: #54376e; }
.step-history { list-style: none; margin: 0; padding: 0; display: grid; gap: 4px; font-size: 11px; }
.step-history li { display: flex; gap: 10px; align-items: center; padding: 6px 8px; border-radius: 6px; background: var(--surface-raised); border: 1px solid #e6def0; }
.step-history li[data-phase="succeeded"] > span:first-child { color: var(--success); }
.step-history li[data-phase="failed"] > span:first-child,
.step-history li[data-phase="interrupted"] > span:first-child { color: var(--danger); }
.project-header { display: flex; justify-content: space-between; gap: 20px; align-items: flex-start; }
.project-header h1 { font-size: 25px; font-weight: 500; margin: 9px 0 7px; }
.project-header p { color: var(--muted); font-size: 12px; margin: 0; line-height: 1.7; }
.project-create { display: grid; grid-template-columns: auto minmax(150px, 1fr) minmax(150px, 1fr) auto; align-items: center; gap: 9px; padding: 14px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface-soft); }
.create-title { display: inline-flex; align-items: center; gap: 7px; color: var(--accent); font-size: 12px; white-space: nowrap; }
.project-create input, .next-step-form input { min-width: 0; border: 1px solid var(--line); border-radius: 7px; padding: 8px 10px; background: white; color: inherit; font: inherit; font-size: 12px; }
.project-create button, .next-step-form button { display: inline-flex; align-items: center; justify-content: center; gap: 5px; border: 1px solid var(--accent-line); border-radius: 7px; padding: 8px 12px; background: var(--accent-soft); color: var(--accent-strong); font-size: 12px; }
.project-layout { display: grid; grid-template-columns: 220px minmax(0, 1fr); gap: 18px; min-height: 380px; }
.project-list { display: grid; align-content: start; gap: 7px; }
.project-list-item { display: grid; gap: 5px; text-align: left; border: 1px solid transparent; border-radius: 9px; padding: 11px; background: transparent; color: inherit; }
.project-list-item:hover, .project-list-item.selected { border-color: var(--accent-line); background: var(--accent-faint); }
.project-list-title { font-size: 13px; font-weight: 550; }
.project-list-meta, .project-list-next { color: var(--muted); font-size: 10px; }
.project-list-meta { display: flex; justify-content: space-between; }
.project-list-next { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.project-detail { min-width: 0; border: 1px solid var(--line); border-radius: 10px; padding: 20px; background: var(--surface-raised); }
.detail-heading { display: flex; justify-content: space-between; gap: 12px; padding-bottom: 14px; border-bottom: 1px solid var(--line); }
.detail-heading h2 { margin: 6px 0 5px; font-size: 20px; font-weight: 550; }
.detail-heading p { margin: 0; color: var(--muted); font-size: 12px; }
.project-kind { color: var(--accent); font-size: 10px; text-transform: uppercase; letter-spacing: .08em; }
.detail-actions { display: flex; gap: 8px; align-items: center; }
.status-label { color: var(--muted); font-size: 11px; white-space: nowrap; }
.status-label.online { color: var(--success); }
.next-step-card { margin: 16px 0; padding: 13px; border-radius: 10px; background: var(--accent-faint); }
.section-heading { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.section-heading h3 { display: inline-flex; align-items: center; gap: 6px; margin: 0; font-size: 13px; font-weight: 550; }
.section-heading > span { color: var(--muted); font-size: 10px; }
.next-step-form { display: grid; grid-template-columns: minmax(0, 1fr) 120px auto; gap: 7px; margin-top: 10px; }
.project-section { margin-top: 18px; }
.artifact-list { margin-top: 8px; }
.artifact-row { padding: 10px 0; border-top: 1px solid var(--line-soft); }
.artifact-meta { display: flex; align-items: center; gap: 9px; color: var(--muted); font-size: 10px; }
.artifact-row p { white-space: pre-wrap; margin: 6px 0 0; font-size: 12px; line-height: 1.7; }
.project-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }
.project-section ul { margin: 9px 0 0; padding-left: 18px; color: var(--muted); font-size: 12px; line-height: 1.8; }
.project-empty { display: grid; justify-items: center; gap: 8px; padding: 70px 20px; color: var(--muted); text-align: center; border: 1px dashed var(--line-strong); border-radius: 10px; }
.project-empty p { margin: 0; font-size: 12px; }
.error { color: var(--danger); font-size: 12px; }
.muted { color: var(--muted); font-size: 12px; }
@media (max-width: 720px) {
  .project-create, .project-layout, .project-grid { grid-template-columns: 1fr; }
  .project-layout { gap: 12px; }
  .project-list { display: flex; overflow-x: auto; }
  .project-list-item { min-width: 185px; }
  .next-step-form { grid-template-columns: 1fr; }
}
</style>
