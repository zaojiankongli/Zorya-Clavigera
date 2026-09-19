<script setup lang="ts">
import { invoke } from "@tauri-apps/api/core";
import { computed, onMounted, onUnmounted, ref } from "vue";
import AvatarStage from "./components/AvatarStage.vue";
import SettingsPanel from "./components/SettingsPanel.vue";
import type { ToolApprovalItem } from "./components/SettingsPanel.vue";
import type { PresentationState } from "./avatar/types";
import { AudioProbe } from "./audio/probe";
import type { AudioProbeState } from "./audio/probe";

type CoreReady = {
  version: string;
  protocol_v: number;
  token: string;
  host: string;
  port: number;
  data_dir: string;
};

type CoreStatus = {
  phase: "idle" | "starting" | "ready" | "failed" | "stopped";
  ready: CoreReady | null;
  error: string | null;
  restarts: number;
};

type Health = {
  status: string;
  core_version: string;
  db_ok: boolean;
  providers: Record<string, string>;
  uptime_ms: number;
  sqlite_vec?: string | null;
};

type Onboarding = {
  state: string;
  vault_mode: string | null;
  vault_exists: boolean;
  nickname: string | null;
  providers: Record<string, string>;
  sqlite_vec: string | null;
  data_dir: string;
};

const status = ref<CoreStatus | null>(null);
const health = ref<Health | null>(null);
const onboarding = ref<Onboarding | null>(null);
const presentation = ref<PresentationState | null>(null);
const wsState = ref<"idle" | "connecting" | "authed" | "error">("idle");
const wsError = ref<string | null>(null);
type ChatMsg = {
  id: string;
  role: string;
  content: string;
  status: string;
};

const chatText = ref("");
const chatMessages = ref<ChatMsg[]>([]);
const conversationId = ref<string | null>(null);
const activeRunId = ref<string | null>(null);
const chatError = ref<string | null>(null);
const pendingApprovals = ref<ToolApprovalItem[]>([]);
const lastToolResult = ref<Record<string, unknown> | null>(null);
const lastOpenUrl = ref<string | null>(null);

function applyChatEvent(msg: { type: string; payload: Record<string, unknown> }) {
  if (msg.type === "conversation.ack") {
    conversationId.value = (msg.payload.conversation_id as string) ?? conversationId.value;
    activeRunId.value = (msg.payload.run_id as string) ?? null;
    const uid = msg.payload.user_message_id as string | undefined;
    const aid = msg.payload.assistant_message_id as string | undefined;
    // user message content already in local echo; ensure assistant placeholder
    if (aid && !chatMessages.value.some((m) => m.id === aid)) {
      chatMessages.value.push({
        id: aid,
        role: "assistant",
        content: "",
        status: "streaming",
      });
    }
    if (uid) {
      // mark last user message id if needed
    }
  } else if (msg.type === "conversation.delta") {
    const mid = msg.payload.message_id as string;
    const text = (msg.payload.text as string) || "";
    const done = Boolean(msg.payload.done);
    let m = chatMessages.value.find((x) => x.id === mid);
    if (!m) {
      m = { id: mid, role: "assistant", content: "", status: "streaming" };
      chatMessages.value.push(m);
    }
    if (text) m.content += text;
    if (done) m.status = "complete";
  } else if (msg.type === "conversation.message") {
    const mid = msg.payload.id as string;
    const existing = chatMessages.value.find((x) => x.id === mid);
    if (existing) {
      existing.content = (msg.payload.content as string) || existing.content;
      existing.status = (msg.payload.status as string) || existing.status;
    } else {
      chatMessages.value.push({
        id: mid,
        role: msg.payload.role as string,
        content: (msg.payload.content as string) || "",
        status: (msg.payload.status as string) || "complete",
      });
    }
  } else if (msg.type === "conversation.run_state") {
    const st = msg.payload.status as string;
    if (st === "cancelled" || st === "complete" || st === "error") {
      activeRunId.value = null;
    }
    const mid = msg.payload.message_id as string | undefined;
    if (mid && st === "cancelled") {
      const m = chatMessages.value.find((x) => x.id === mid);
      if (m) m.status = "cancelled";
    }
  } else if (msg.type === "conversation.history_state") {
    const list = (msg.payload.messages as ChatMsg[]) || [];
    chatMessages.value = list;
    conversationId.value = (msg.payload.conversation_id as string) ?? conversationId.value;
  }
}

async function sendChat() {
  const text = chatText.value.trim();
  if (!text || wsState.value !== "authed") return;
  chatError.value = null;
  chatMessages.value.push({
    id: `local-${Date.now()}`,
    role: "user",
    content: text,
    status: "complete",
  });
  chatText.value = "";
  try {
    await send("conversation.send", {
      conversation_id: conversationId.value,
      text,
    });
  } catch (e) {
    chatError.value = String(e);
  }
}

async function cancelChat() {
  if (!activeRunId.value) return;
  try {
    await send("conversation.cancel", { run_id: activeRunId.value });
  } catch (e) {
    chatError.value = String(e);
  }
}

async function loadHistory() {
  if (!conversationId.value) return;
  try {
    await send("conversation.history", { conversation_id: conversationId.value });
  } catch {
    /* ignore */
  }
}

async function approveTool(operationId: string) {
  await send("tool.approve", { operation_id: operationId }, ["tool.result"]);
}

async function rejectTool(operationId: string) {
  await send("tool.reject", { operation_id: operationId }, ["tool.result"]);
}

const demoEmotion = ref("happy");
const demoLip = ref(0.4);
const modelProfiles = ref<Array<Record<string, unknown>>>([]);
const audioProbe = new AudioProbe();
const audio = ref<AudioProbeState>(audioProbe.snapshot());
const linkLip = ref(true);
let audioUnsub: (() => void) | null = null;

const vaultMode = ref<"convenience" | "privacy">("convenience");
const privacyPassword = ref("");
const nickname = ref("");
const busy = ref(false);

const needsWizard = computed(
  () =>
    onboarding.value &&
    onboarding.value.state !== "completed" &&
    status.value?.phase === "ready",
);

const wizardStep = computed(() => {
  if (!onboarding.value) return "status";
  switch (onboarding.value.state) {
    case "install_ready":
      return "vault";
    case "vault_ready":
      return "nickname";
    case "capability_selected":
      return "finish";
    default:
      return "status";
  }
});

let timer: number | undefined;
let socket: WebSocket | null = null;

type CoreReply = { type: string; payload: Record<string, unknown> };

function send(
  type: string,
  payload: Record<string, unknown> = {},
  expect?: string[],
): Promise<CoreReply> {
  return new Promise<CoreReply>((resolve, reject) => {
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      reject(new Error("ws not open"));
      return;
    }
    const id = `cmd-${Date.now()}`;
    const accepted = expect ?? [
      "onboarding.state",
      "presentation.state",
      "conversation.ack",
      "conversation.history_state",
      "conversation.run_state",
      "core.snapshot_state",
      "model.profiles_state",
      "tool.result",
      "hello.ack",
    ];
    const onMsg = (ev: MessageEvent) => {
      try {
        const msg = JSON.parse(ev.data as string);
        if (accepted.includes(msg.type) || msg.type === "error") {
          socket?.removeEventListener("message", onMsg);
          if (msg.type === "error") reject(new Error(msg.payload?.message ?? "error"));
          else resolve(msg);
        }
      } catch {
        /* ignore */
      }
    };
    socket.addEventListener("message", onMsg);
    socket.send(JSON.stringify({ v: 1, revision: 0, type, id, payload }));
  });
}

async function refreshOnboarding() {
  try {
    const msg = await send("onboarding.status");
    if (msg.type === "onboarding.state") {
      onboarding.value = msg.payload as unknown as Onboarding;
    }
  } catch {
    /* may not be authed yet */
  }
}

async function refreshPresentation() {
  try {
    const msg = await send("presentation.get");
    if (msg.type === "presentation.state") {
      presentation.value = msg.payload as unknown as PresentationState;
    }
  } catch {
    /* ignore */
  }
}

async function applyDemoPresentation() {
  try {
    const msg = await send("presentation.set", {
      emotion: demoEmotion.value,
      expression: demoEmotion.value === "happy" ? "smile" : "neutral",
      lip_sync: { active: demoLip.value > 0.05, level: demoLip.value },
      listen: { active: demoEmotion.value === "listening" },
    });
    presentation.value = msg.payload as unknown as PresentationState;
  } catch (e) {
    wsError.value = String(e);
  }
}

async function refresh() {
  try {
    status.value = await invoke<CoreStatus>("core_status");
    if (status.value?.phase === "ready") {
      try {
        health.value = await invoke<Health>("core_health");
      } catch (e) {
        health.value = null;
        wsError.value = String(e);
      }
      await ensureWs();
    }
  } catch (e) {
    status.value = {
      phase: "failed",
      ready: null,
      error: String(e),
      restarts: 0,
    };
  }
}

async function ensureWs() {
  if (
    socket &&
    (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)
  ) {
    if (socket.readyState === WebSocket.OPEN && wsState.value === "authed") {
      await refreshOnboarding();
    }
    return;
  }
  const ready = status.value?.ready;
  if (!ready) return;
  wsState.value = "connecting";
  wsError.value = null;
  socket = new WebSocket(`ws://${ready.host}:${ready.port}/ws`);
  socket.onopen = () => {
    socket?.send(
      JSON.stringify({
        v: 1,
        revision: 0,
        type: "auth",
        payload: { token: ready.token },
      }),
    );
  };
  socket.onmessage = (ev) => {
    try {
      const msg = JSON.parse(ev.data as string);
      if (msg.type === "hello.ack") {
        wsState.value = "authed";
        // a fresh core knows nothing of approvals queued for a previous one
        pendingApprovals.value = [];
        void refreshOnboarding();
        void refreshPresentation();
      } else if (msg.type === "onboarding.state") {
        onboarding.value = msg.payload as unknown as Onboarding;
      } else if (msg.type === "presentation.state") {
        presentation.value = msg.payload as unknown as PresentationState;
      } else if (msg.type === "tool.approval_required") {
        const p = (msg.payload ?? {}) as Record<string, unknown>;
        const opId = p.operation_id as string | undefined;
        if (opId && !pendingApprovals.value.some((a) => a.operation_id === opId)) {
          pendingApprovals.value.push({
            operation_id: opId,
            name: (p.name as string) ?? "",
            args: (p.args as Record<string, unknown>) ?? {},
            expires_in_s: typeof p.expires_in_s === "number" ? p.expires_in_s : null,
            received_at: Date.now(),
          });
        }
      } else if (msg.type === "tool.result") {
        const p = (msg.payload ?? {}) as Record<string, unknown>;
        const opId = p.operation_id as string | undefined;
        if (opId) {
          pendingApprovals.value = pendingApprovals.value.filter(
            (a) => a.operation_id !== opId,
          );
        }
        lastToolResult.value = p;
      } else if (msg.type === "shell.open_url") {
        const p = (msg.payload ?? {}) as Record<string, unknown>;
        lastOpenUrl.value = (p.url as string) ?? null;
      } else if (msg.type.startsWith("conversation.")) {
        applyChatEvent(msg as { type: string; payload: Record<string, unknown> });
      } else if (msg.type === "core.snapshot_state") {
        const messages = (msg.payload.messages as ChatMsg[]) || [];
        if (messages.length) chatMessages.value = messages;
        conversationId.value =
          (msg.payload.conversation_id as string) ?? conversationId.value;
      } else if (msg.type === "model.profiles_state") {
        modelProfiles.value = (msg.payload.profiles as Array<Record<string, unknown>>) || [];
      } else if (msg.type === "error") {
        wsError.value = msg.payload?.message ?? "error";
      }
    } catch {
      wsError.value = "bad message";
    }
  };
  socket.onerror = () => {
    wsState.value = "error";
    wsError.value = "websocket error";
  };
  socket.onclose = () => {
    if (wsState.value !== "error") wsState.value = "idle";
  };
}

async function doSetVault() {
  busy.value = true;
  wsError.value = null;
  try {
    const payload =
      vaultMode.value === "privacy"
        ? { mode: "privacy", password: privacyPassword.value }
        : { mode: "convenience" };
    const msg = await send("onboarding.set_vault", payload);
    onboarding.value = msg.payload as unknown as Onboarding;
  } catch (e) {
    wsError.value = String(e);
  } finally {
    busy.value = false;
  }
}

async function doNickname(skip: boolean) {
  busy.value = true;
  wsError.value = null;
  try {
    const msg = skip
      ? await send("onboarding.skip_nickname")
      : await send("onboarding.set_nickname", { nickname: nickname.value });
    onboarding.value = msg.payload as unknown as Onboarding;
    if (!skip) {
      const ack = await send("onboarding.ack_capabilities");
      onboarding.value = ack.payload as unknown as Onboarding;
    }
  } catch (e) {
    wsError.value = String(e);
  } finally {
    busy.value = false;
  }
}

async function doAckAndFinish() {
  busy.value = true;
  wsError.value = null;
  try {
    if (onboarding.value?.state === "vault_ready") {
      const ack = await send("onboarding.ack_capabilities");
      onboarding.value = ack.payload as unknown as Onboarding;
    }
    const done = await send("onboarding.complete");
    onboarding.value = done.payload as unknown as Onboarding;
  } catch (e) {
    wsError.value = String(e);
  } finally {
    busy.value = false;
  }
}

async function restart() {
  try {
    status.value = await invoke<CoreStatus>("core_restart");
    health.value = null;
    onboarding.value = null;
    if (socket) {
      socket.close();
      socket = null;
    }
  } catch (e) {
    wsError.value = String(e);
  }
}

onMounted(() => {
  void refresh();
  timer = window.setInterval(() => void refresh(), 2500);
  audioUnsub = audioProbe.subscribe((s) => {
    audio.value = s;
    if (linkLip.value && (s.phase === "playing" || s.phase === "recording")) {
      if (socket && wsState.value === "authed") {
        socket.send(
          JSON.stringify({
            v: 1,
            revision: 0,
            type: "presentation.set",
            payload: {
              lip_sync: { active: s.level > 0.05, level: s.level },
              listen: { active: s.phase === "recording" },
            },
          }),
        );
      }
    }
  });
  void audioProbe.listDevices();
});

onUnmounted(() => {
  if (timer) window.clearInterval(timer);
  socket?.close();
  audioUnsub?.();
  audioProbe.dispose();
});
</script>

<template>
  <main class="page">
    <header>
      <h1>早空 Sora</h1>
      <p class="sub">本地伴侣 · M0 引导</p>
    </header>

    <section v-if="needsWizard" class="card wizard">
      <template v-if="wizardStep === 'vault'">
        <h2>1 · 隐私保险库</h2>
        <p class="muted">
          数据保存在本机：<code>{{ onboarding?.data_dir }}</code>
        </p>
        <label class="choice">
          <input v-model="vaultMode" type="radio" value="convenience" />
          <span>
            <strong>便捷模式</strong>
            <small>登录 Windows 后自动解锁；同一用户下的恶意进程仍有风险。</small>
          </span>
        </label>
        <label class="choice">
          <input v-model="vaultMode" type="radio" value="privacy" />
          <span>
            <strong>隐私锁定</strong>
            <small>每次启动需要密码；忘记密码将无法恢复数据。</small>
          </span>
        </label>
        <input
          v-if="vaultMode === 'privacy'"
          v-model="privacyPassword"
          type="password"
          placeholder="设置隐私密码"
        />
        <button type="button" :disabled="busy" @click="doSetVault">创建保险库</button>
      </template>

      <template v-else-if="wizardStep === 'nickname'">
        <h2>2 · 称呼（可跳过）</h2>
        <p class="muted">希望我怎么称呼你？也可以稍后再设置。</p>
        <input v-model="nickname" type="text" maxlength="64" placeholder="例如：阿策" />
        <div class="row">
          <button type="button" :disabled="busy || !nickname.trim()" @click="doNickname(false)">
            保存
          </button>
          <button type="button" class="ghost" :disabled="busy" @click="doNickname(true)">
            跳过
          </button>
        </div>
      </template>

      <template v-else>
        <h2>3 · 能力透明</h2>
        <p class="muted">当前没有配置任何云服务，不会自动联网生成回复。</p>
        <ul class="providers">
          <li v-for="(v, k) in onboarding?.providers" :key="k">{{ k }}: {{ v }}</li>
        </ul>
        <p class="muted">向量索引：{{ onboarding?.sqlite_vec ?? "disabled" }}</p>
        <button type="button" :disabled="busy" @click="doAckAndFinish">完成引导</button>
      </template>
      <p class="error" v-if="wsError">{{ wsError }}</p>
    </section>

    <section class="card">
      <h2>对话（离线核心）</h2>
      <p class="muted">
        会话 {{ conversationId ?? "（发送后创建）" }} · run {{ activeRunId ?? "无" }}
      </p>
      <div class="chat-log">
        <div v-for="m in chatMessages" :key="m.id" class="chat-row" :class="m.role">
          <span class="chat-role">{{ m.role }}</span>
          <span class="chat-body">{{ m.content }}</span>
          <span v-if="m.status !== 'complete'" class="chat-st">{{ m.status }}</span>
        </div>
      </div>
      <div class="row">
        <input
          v-model="chatText"
          type="text"
          placeholder="说点什么…（离线模式不会联网）"
          @keyup.enter="sendChat"
        />
        <button type="button" :disabled="wsState !== 'authed' || !chatText.trim()" @click="sendChat">
          发送
        </button>
        <button type="button" class="ghost" :disabled="!activeRunId" @click="cancelChat">
          取消
        </button>
        <button type="button" class="ghost" :disabled="!conversationId" @click="loadHistory">
          历史
        </button>
        <button
          type="button"
          class="ghost"
          :disabled="wsState !== 'authed'"
          @click="send('core.snapshot', {}).catch(() => {})"
        >
          快照
        </button>
      </div>
      <p class="error" v-if="chatError">{{ chatError }}</p>
      <p class="muted">状态存在 SQLite，重启后可恢复历史；取消后不会把半截回复标成完成。</p>
    </section>

    <section class="card">
      <h2>表现（AI 可驱动）</h2>
      <div class="avatar-row">
        <AvatarStage :state="presentation" />
        <div class="avatar-ctrl">
          <p class="muted">
            renderer：{{ presentation?.renderer ?? "stub" }} · emotion：{{
              presentation?.emotion ?? "—"
            }}
          </p>
          <label>
            情绪
            <select v-model="demoEmotion">
              <option>neutral</option>
              <option>happy</option>
              <option>sad</option>
              <option>surprised</option>
              <option>thinking</option>
              <option>listening</option>
            </select>
          </label>
          <label>
            口型 {{ Math.round(demoLip * 100) }}%
            <input v-model.number="demoLip" type="range" min="0" max="1" step="0.05" />
          </label>
          <button type="button" :disabled="wsState !== 'authed'" @click="applyDemoPresentation">
            应用 presentation.set
          </button>
          <button
            type="button"
            class="ghost"
            :disabled="wsState !== 'authed'"
            @click="send('presentation.reset').then((m) => (presentation = m.payload as any))"
          >
            重置
          </button>
          <p class="muted">语义端口已就绪；Cubism / 自研网格可替换 Stub，不必改 Core 协议。</p>
        </div>
      </div>
    </section>

    <section class="card">
      <h2>音频探针（本地，零 Provider）</h2>
      <p class="muted">
        状态：<strong>{{ audio.phase }}</strong>
        <span v-if="audio.durationMs"> · {{ Math.round(audio.durationMs / 1000) }}s</span>
        · 电平 {{ Math.round(audio.level * 100) }}%
      </p>
      <label>
        输入设备
        <select
          :value="audio.selectedDeviceId ?? ''"
          @change="audioProbe.selectDevice(($event.target as HTMLSelectElement).value)"
        >
          <option value="">系统默认</option>
          <option
            v-for="d in audio.devices.filter((x) => x.kind === 'audioinput')"
            :key="d.deviceId"
            :value="d.deviceId"
          >
            {{ d.label }}
          </option>
        </select>
      </label>
      <div class="row">
        <button
          type="button"
          :disabled="audio.phase === 'recording' || audio.phase === 'requesting'"
          @click="audioProbe.startRecording()"
        >
          录音
        </button>
        <button
          type="button"
          :disabled="audio.phase !== 'recording'"
          @click="audioProbe.stopRecording()"
        >
          停止
        </button>
        <button
          type="button"
          class="ghost"
          :disabled="audio.phase === 'idle'"
          @click="audioProbe.cancelRecording(); audioProbe.stopPlayback()"
        >
          取消
        </button>
        <button type="button" :disabled="!audio.hasClip || audio.phase === 'playing'" @click="audioProbe.playClip()">
          回放
        </button>
        <button type="button" class="ghost" :disabled="audio.phase !== 'playing'" @click="audioProbe.stopPlayback()">
          停播
        </button>
      </div>
      <label class="choice">
        <input v-model="linkLip" type="checkbox" />
        <span>回放/录音电平驱动口型（presentation lip_sync）</span>
      </label>
      <p class="error" v-if="audio.error">{{ audio.error }}</p>
      <p class="muted">不上传、不调用 ASR/TTS；仅验证设备与取消链路。</p>
    </section>

    <section class="card">
      <h2>Core</h2>
      <p>状态：<strong>{{ status?.phase ?? "…" }}</strong></p>
      <p v-if="status?.ready">
        {{ status.ready.version }} · {{ status.ready.host }}:{{ status.ready.port }}
      </p>
      <p class="muted" v-if="status?.ready">{{ status.ready.data_dir }}</p>
      <p class="muted" v-if="onboarding">
        Onboarding：{{ onboarding.state }}
        <span v-if="onboarding.nickname"> · {{ onboarding.nickname }}</span>
      </p>
      <p class="error" v-if="status?.error">{{ status.error }}</p>
      <button type="button" @click="restart">重启 Core</button>
      <button type="button" class="ghost" @click="invoke('toggle_float_window')">
        浮窗
      </button>
      <button type="button" class="ghost" @click="send('model.profiles').catch(() => {})">
        模型 Profile
      </button>
    </section>

    <section class="card">
      <h2>健康</h2>
      <template v-if="health">
        <p>{{ health.status }} · db_ok={{ health.db_ok }}</p>
        <p class="muted">sqlite_vec：{{ health.sqlite_vec ?? "n/a" }}</p>
        <ul class="providers">
          <li v-for="(v, k) in health.providers" :key="k">{{ k }}: {{ v }}</li>
        </ul>
      </template>
      <p v-else class="muted">暂无</p>
    </section>

    <section class="card" v-if="modelProfiles.length">
      <h2>模型 Profile</h2>
      <ul class="providers">
        <li v-for="p in modelProfiles" :key="p.id as string">
          {{ p.id }} · {{ p.available ? "可用" : "无 Key/不可用" }}
          <span v-if="p.active">（当前）</span>
          — {{ p.label }}
        </li>
      </ul>
      <p class="muted">
        有 Key 时设置环境变量 SORA_OPENAI_API_KEY / SORA_MODEL_PROFILE=openai-compatible-default
      </p>
    </section>

    <section class="card">
      <h2>协议连接</h2>
      <p>
        WS 鉴权：<strong>{{ wsState }}</strong>
        <span class="muted">（token 不进 URL，首条 auth）</span>
      </p>
    </section>

    <SettingsPanel
      :send="send"
      :authed="wsState === 'authed'"
      :pending-approvals="pendingApprovals"
      :last-tool-result="lastToolResult"
      :last-open-url="lastOpenUrl"
      :approve="approveTool"
      :reject="rejectTool"
    />
  </main>
</template>

<style>
:root {
  font-family: "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  color: #1c1b1f;
  background: #f7f5f2;
}
body {
  margin: 0;
}
.page {
  max-width: 720px;
  margin: 0 auto;
  padding: 28px 20px 48px;
}
header h1 {
  margin: 0 0 4px;
  font-size: 28px;
  font-weight: 600;
}
.sub {
  margin: 0 0 24px;
  color: #6b6560;
}
.card {
  background: #fff;
  border: 1px solid #e6e1db;
  border-radius: 12px;
  padding: 16px 18px;
  margin-bottom: 14px;
}
.card h2 {
  margin: 0 0 10px;
  font-size: 15px;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: #8a5a2b;
}
.muted {
  color: #7a746e;
  font-size: 13px;
}
.error {
  color: #a33;
  font-size: 13px;
}
.providers {
  margin: 0 0 8px;
  padding-left: 18px;
  font-size: 13px;
}
button {
  margin-top: 8px;
  border: 1px solid #c9b8a4;
  background: #efe6da;
  color: #3d2b1a;
  border-radius: 8px;
  padding: 6px 12px;
  cursor: pointer;
}
button:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
button.ghost {
  background: transparent;
}
.choice {
  display: flex;
  gap: 10px;
  align-items: flex-start;
  margin: 10px 0;
  font-size: 14px;
}
.choice small {
  display: block;
  color: #7a746e;
}
.wizard input[type="password"],
.wizard input[type="text"] {
  width: 100%;
  box-sizing: border-box;
  margin-top: 8px;
  padding: 8px 10px;
  border: 1px solid #d5cfc7;
  border-radius: 8px;
  font-size: 14px;
}
.row {
  display: flex;
  gap: 8px;
}
code {
  font-size: 12px;
  background: #f0ebe4;
  padding: 1px 4px;
  border-radius: 4px;
}
.avatar-row {
  display: flex;
  gap: 16px;
  align-items: flex-start;
  flex-wrap: wrap;
}
.avatar-ctrl {
  flex: 1;
  min-width: 200px;
  font-size: 13px;
}
.avatar-ctrl label {
  display: block;
  margin: 8px 0;
}
.avatar-ctrl select,
.avatar-ctrl input[type="range"] {
  width: 100%;
  margin-top: 4px;
}
.chat-log {
  max-height: 220px;
  overflow: auto;
  border: 1px solid #e6e1db;
  border-radius: 8px;
  padding: 8px;
  margin-bottom: 8px;
  background: #faf8f5;
}
.chat-row {
  display: grid;
  grid-template-columns: 64px 1fr auto;
  gap: 8px;
  font-size: 13px;
  padding: 4px 0;
  border-bottom: 1px solid #f0ebe4;
}
.chat-role {
  color: #8a5a2b;
  font-weight: 600;
}
.chat-st {
  color: #a33;
  font-size: 11px;
}
.chat-row input {
  /* noop */
}
</style>
