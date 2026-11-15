<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { Coffee, Eye, Moon, RefreshCw, X } from "@lucide/vue";
import type { SendFn } from "./SettingsPanel.vue";
import { errorSentence } from "../lib/userFacingError";

// 11.8: explicit quiet-coexistence modes. The mode lives in Core; focus mode
// holds proactive candidates there, so exiting is a Core decision too.
const props = defineProps<{ send: SendFn; authed: boolean }>();

type CoPresenceSession = {
  session_id: string;
  mode: string;
  declared_activity: string;
  started_at: string;
  status: string;
};

const active = ref<CoPresenceSession | null>(null);
const busy = ref(false);
const error = ref("");

const modeLabel: Record<string, string> = {
  focus: "专注共处",
  ambient: "安静在场",
  shared_break: "一起休息",
  sleep_timer: "低刺激计时",
};
const modeHint: Record<string, string> = {
  focus: "各自做事，早空减少主动，只处理你明确提到的事。",
  ambient: "低频在场，早空只分享真正有价值的内容。",
  shared_break: "短暂聊天、听歌或休息，之后回到各自的事。",
  sleep_timer: "只有轻量计时和低刺激表现，不假装一起入睡。",
};

async function refresh() {
  if (!props.authed || busy.value) return;
  try {
    const reply = await props.send("copresence.status", {}, ["copresence.state"]);
    active.value = (reply.payload.session as CoPresenceSession | null) ?? null;
  } catch (cause) {
    error.value = errorSentence(cause);
  }
}

async function start(mode: string) {
  busy.value = true;
  error.value = "";
  try {
    const reply = await props.send(
      "copresence.start",
      { mode, declared_activity: "" },
      ["copresence.state"],
    );
    active.value = (reply.payload.session as CoPresenceSession) ?? null;
  } catch (cause) {
    error.value = errorSentence(cause);
  } finally {
    busy.value = false;
  }
}

async function exitMode() {
  busy.value = true;
  error.value = "";
  try {
    await props.send("copresence.end", { reason: "user_exit" }, ["copresence.state"]);
    active.value = null;
  } catch (cause) {
    error.value = errorSentence(cause);
  } finally {
    busy.value = false;
  }
}

// --- E9: joint attention highlight + shared activity progress ---
// The store had six tests and zero callers; this surface is what "capability
// reaches IPC/runtime" means for shared activities. Companion-side steps stay
// manual-wait offline ("waiting on her") — a fabricated reading position
// would violate the honesty rule, so progress is contribution steps only.
type JointSession = {
  session_id: string;
  status: string;
  target_ref: string;
  target_type: string;
  purpose: string;
};
type SharedActivity = {
  activity_id: string;
  joint_attention_id: string;
  user_step: string;
  companion_step: string;
  shared_progress: number;
  turn_policy: string;
  waiting_on: string | null;
  status: string;
};
const joint = ref<JointSession | null>(null);
const shared = ref<SharedActivity | null>( null);
const sharedList = ref<SharedActivity[]>([]);
const sharedBusy = ref(false);
const sharedError = ref("");
// 两块读取各自留痕：读不到与「没有正在进行的事」不能都表现为一块空地。
const jointReadError = ref("");
const sharedReadError = ref("");
const stepDraft = ref("");
const attentionDraft = ref("");

async function refreshJoint() {
  try {
    const reply = await props.send("joint.status", {}, ["joint.state"]);
    const state = reply.payload.session as { sessions?: JointSession[] } | undefined;
    const sessions = state?.sessions ?? [];
    joint.value = sessions.find((s) => s.status === "jointly_attending") ?? null;
    jointReadError.value = "";
  } catch (cause) { jointReadError.value = errorSentence(cause); }
}

async function proposeJoint() {
  const ref = attentionDraft.value.trim();
  if (!ref) return;
  sharedBusy.value = true;
  sharedError.value = "";
  try {
    const reply = await props.send(
      "joint.propose",
      { target_ref: ref, target_type: "document_range", purpose: "一起看这个", initiator: "user" },
      ["joint.state"],
    );
    const sessionId = (reply.payload.session as { session_id: string }).session_id;
    await props.send(
      "joint.ack",
      { session_id: sessionId, user_action: "看这个" },
      ["joint.state"],
    );
    attentionDraft.value = "";
    await refreshJoint();
    await refreshShared();
  } catch (cause) {
    sharedError.value = errorSentence(cause);
  } finally {
    sharedBusy.value = false;
  }
}

async function refreshShared() {
  try {
    const reply = await props.send("shared.activity.status", {}, ["shared.activity.state"]);
    sharedList.value = (reply.payload.activities ?? []) as SharedActivity[];
    shared.value = sharedList.value.find((a) => a.status === "active") ?? sharedList.value[0] ?? null;
    sharedReadError.value = "";
  } catch (cause) { sharedReadError.value = errorSentence(cause); }
}

async function startShared() {
  if (!joint.value) return;
  sharedBusy.value = true;
  sharedError.value = "";
  try {
    const reply = await props.send(
      "shared.activity.start",
      { joint_attention_id: joint.value.session_id, turn_policy: "alternating" },
      ["shared.activity.state"],
    );
    shared.value = reply.payload.activity as SharedActivity;
  } catch (cause) {
    sharedError.value = errorSentence(cause);
  } finally {
    sharedBusy.value = false;
  }
}

async function contributeStep() {
  const step = stepDraft.value.trim().slice(0, 200);
  if (!shared.value || !step) return;
  sharedBusy.value = true;
  sharedError.value = "";
  try {
    const reply = await props.send(
      "shared.activity.contribute",
      { activity_id: shared.value.activity_id, actor: "user", step },
      ["shared.activity.state"],
    );
    shared.value = reply.payload.activity as SharedActivity;
    stepDraft.value = "";
  } catch (cause) {
    sharedError.value = errorSentence(cause);
  } finally {
    sharedBusy.value = false;
  }
}

async function pauseShared() {
  if (!shared.value) return;
  sharedBusy.value = true;
  sharedError.value = "";
  try {
    const reply = await props.send(
      "shared.activity.pause",
      { activity_id: shared.value.activity_id, waiting_on: "她的部分" },
      ["shared.activity.state"],
    );
    shared.value = reply.payload.activity as SharedActivity;
  } catch (cause) {
    sharedError.value = errorSentence(cause);
  } finally {
    sharedBusy.value = false;
  }
}

async function resumeShared() {
  if (!shared.value) return;
  sharedBusy.value = true;
  sharedError.value = "";
  try {
    const reply = await props.send(
      "shared.activity.resume",
      { activity_id: shared.value.activity_id },
      ["shared.activity.state"],
    );
    shared.value = reply.payload.activity as SharedActivity;
  } catch (cause) {
    sharedError.value = errorSentence(cause);
  } finally {
    sharedBusy.value = false;
  }
}

watch(() => props.authed, (authed) => { if (authed) { void refresh(); void refreshJoint(); void refreshShared(); } });
onMounted(() => { void refresh(); void refreshJoint(); void refreshShared(); });
</script>

<template>
  <section class="copresence-panel" data-testid="copresence-panel">
    <header class="copresence-header">
      <div>
        <span class="eyebrow">CO-PRESENCE</span>
        <h1>一起待着</h1>
        <p>安静共处是显式状态：选了模式，早空按模式陪伴；不打扰也不装忙。随时退出，不产生任何负面记录。</p>
      </div>
      <button class="icon-button ghost" title="刷新共处状态" aria-label="刷新共处状态" :disabled="!authed || busy" @click="refresh">
        <RefreshCw :size="17" />
      </button>
    </header>

    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="sharedError" class="error" role="alert">{{ sharedError }}</p>
    <p v-if="jointReadError" class="error" role="alert" data-testid="joint-read-error">{{ jointReadError }}</p>
    <p v-if="sharedReadError" class="error" role="alert" data-testid="shared-read-error">{{ sharedReadError }}</p>

    <!-- E9: joint-attention highlight — the referential surface. Rendered
         only while a jointly_attending session exists; no session, no bar. -->
    <div v-if="joint" class="joint-highlight" data-testid="joint-highlight">
      你们都在看：<strong>{{ joint.target_ref }}</strong>
      <span v-if="joint.purpose">（{{ joint.purpose }}）</span>
    </div>

    <!-- E9: shared activity progress. Companion-side steps wait for a model
         offline; progress is real contribution steps, not reading positions. -->
    <div class="shared-activity" data-testid="shared-activity">
      <h2>一起做的事</h2>
      <template v-if="shared">
        <div class="shared-progress" :data-shared-status="shared.status">
          <span data-shared-step-user>{{ shared.user_step || "你还没有出力" }}</span>
          <span data-shared-step-companion>{{ shared.companion_step || (shared.status === "paused" ? "等待她（暂停中）" : "等待她（需要模型）") }}</span>
          <span data-shared-count>共同进度 {{ shared.shared_progress }}</span>
          <span v-if="shared.waiting_on" data-shared-waiting>等：{{ shared.waiting_on }}</span>
        </div>
        <div class="shared-actions">
          <input v-model="stepDraft" class="shared-input" data-testid="shared-step-input"
            placeholder="你这一步做了什么（≤200 字）" maxlength="200"
            :disabled="sharedBusy || shared.status !== 'active'" @keydown.enter.prevent="contributeStep" />
          <button class="exit-button" data-testid="shared-contribute" :disabled="sharedBusy || !stepDraft.trim() || shared.status !== 'active'" @click="contributeStep">记一步</button>
          <button v-if="shared.status === 'active'" class="exit-button" data-testid="shared-pause" :disabled="sharedBusy" @click="pauseShared">暂停</button>
          <button v-else-if="shared.status === 'paused'" class="exit-button" data-testid="shared-resume" :disabled="sharedBusy" @click="resumeShared">继续</button>
        </div>
      </template>
      <template v-else-if="joint">
        <p class="shared-hint">已在一起注意，可以开始一件轮流推进的小事。</p>
        <button class="exit-button" data-testid="shared-start" :disabled="sharedBusy" @click="startShared">开始共同事项</button>
      </template>
      <template v-else-if="!jointReadError && !sharedReadError">
        <p class="shared-hint">先指一个你们都在看的东西，共同事项从共同注意开始。</p>
        <div class="shared-actions">
          <input v-model="attentionDraft" class="shared-input" data-testid="joint-ref-input"
            placeholder="在看什么？（如：文档第 3 段、某个项目产物）" maxlength="120" :disabled="sharedBusy" @keydown.enter.prevent="proposeJoint" />
          <button class="exit-button" data-testid="joint-propose" :disabled="sharedBusy || !attentionDraft.trim()" @click="proposeJoint">就这个，一起看</button>
        </div>
      </template>
    </div>

    <div v-if="active" class="mode-active" data-testid="copresence-active">
      <component :is="active.mode === 'focus' ? Eye : active.mode === 'sleep_timer' ? Moon : Coffee" :size="20" />
      <div class="mode-active-text">
        <strong>{{ modeLabel[active.mode] ?? active.mode }}</strong>
        <span v-if="active.declared_activity">{{ active.declared_activity }}</span>
        <p>{{ modeHint[active.mode] ?? "" }}</p>
      </div>
      <button class="exit-button" data-testid="copresence-exit" :disabled="busy" @click="exitMode">
        <X :size="14" />退出共处
      </button>
    </div>

    <div v-else class="mode-grid">
      <button v-for="(label, mode) in modeLabel" :key="mode" class="mode-card" :data-mode="mode" :disabled="busy || !authed" @click="start(mode)">
        <component :is="mode === 'focus' ? Eye : mode === 'sleep_timer' ? Moon : Coffee" :size="18" />
        <strong>{{ label }}</strong>
        <span>{{ modeHint[mode] }}</span>
      </button>
    </div>
  </section>
</template>

<style scoped>
.copresence-panel { display: grid; gap: 20px; }
.copresence-header { display: flex; justify-content: space-between; gap: 20px; align-items: flex-start; }
.copresence-header h1 { font-size: 25px; font-weight: 500; margin: 9px 0 7px; }
.copresence-header p { color: var(--muted); font-size: 12px; margin: 0; line-height: 1.7; max-width: 520px; }
.mode-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; }
.mode-card { display: grid; gap: 6px; text-align: left; border: 1px solid var(--line-soft); border-radius: 12px; padding: 16px; background: var(--surface-raised); color: inherit; box-shadow: var(--shadow-0); }
.mode-card:hover:not(:disabled) { border-color: var(--accent-line); background: var(--accent-faint); }
.mode-card strong { font-size: 13px; font-weight: 550; }
.mode-card span { color: var(--muted); font-size: 11px; line-height: 1.6; }
.mode-active { display: flex; align-items: center; gap: 14px; border: 1px solid var(--accent-line); border-radius: 12px; padding: 16px; background: var(--accent-faint); color: var(--accent-strong); box-shadow: var(--shadow-0); }
.mode-active-text { flex: 1; min-width: 0; display: grid; gap: 3px; }
.mode-active-text strong { font-size: 14px; }
.mode-active-text span { font-size: 12px; }
.mode-active-text p { margin: 0; color: var(--muted); font-size: 11px; }
.exit-button { display: inline-flex; align-items: center; gap: 5px; border: 1px solid var(--rose-line); border-radius: 8px; padding: 7px 12px; background: var(--rose-soft); color: var(--rose-strong); font-size: 12px; flex: none; }
.error { color: var(--danger); font-size: 12px; margin: 0; }
.joint-highlight { display: flex; align-items: baseline; gap: 6px; border: 1px solid var(--success-line); border-left: 4px solid var(--success); border-radius: 8px; padding: 10px 14px; background: var(--success-soft); font-size: 12.5px; color: var(--success); }
.shared-activity { display: grid; gap: 10px; border: 1px solid var(--line-soft); border-radius: 12px; padding: 16px; background: var(--surface-raised); box-shadow: var(--shadow-0); }
.shared-activity h2 { font-size: 14px; font-weight: 550; margin: 0; }
.shared-progress { display: grid; gap: 4px; font-size: 12.5px; }
.shared-progress [data-shared-count] { color: var(--muted); font-size: 11.5px; }
.shared-progress [data-shared-waiting] { color: var(--warning); font-size: 11.5px; }
.shared-actions { display: flex; gap: 8px; flex-wrap: wrap; }
.shared-input { flex: 1; min-width: 200px; border: 1px solid var(--line); border-radius: 7px; padding: 8px 10px; font-size: 12.5px; }
.shared-hint { color: var(--muted); font-size: 12px; margin: 0; }
</style>
