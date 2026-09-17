<script setup lang="ts">
import { invoke } from "@tauri-apps/api/core";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { onMounted, onUnmounted, ref } from "vue";
import AvatarStage from "./components/AvatarStage.vue";
import type { PresentationState } from "./avatar/types";

type CoreStatus = {
  phase: string;
  ready: { host: string; port: number; token: string } | null;
};

const status = ref<CoreStatus | null>(null);
const presentation = ref<PresentationState | null>(null);
const lastUser = ref("");
const lastAssistant = ref("");
const connected = ref(false);

let socket: WebSocket | null = null;
let timer: number | undefined;

function send(type: string, payload: Record<string, unknown> = {}) {
  socket?.send(JSON.stringify({ v: 1, revision: 0, type, payload }));
}

async function ensureWs() {
  const st = await invoke<CoreStatus>("core_status");
  status.value = st;
  if (st.phase !== "ready" || !st.ready) return;
  if (
    socket &&
    (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)
  ) {
    return;
  }
  const ready = st.ready;
  socket = new WebSocket(`ws://${ready.host}:${ready.port}/ws`);
  socket.onopen = () => {
    send("auth", { token: ready.token });
  };
  socket.onmessage = (ev) => {
    try {
      const msg = JSON.parse(ev.data as string);
      if (msg.type === "hello.ack") {
        connected.value = true;
        send("presentation.get");
        send("core.snapshot");
      } else if (msg.type === "presentation.state") {
        presentation.value = msg.payload as PresentationState;
      } else if (msg.type === "core.snapshot_state") {
        const messages = (msg.payload.messages as Array<{ role: string; content: string }>) || [];
        const users = messages.filter((m) => m.role === "user");
        const bots = messages.filter((m) => m.role === "assistant");
        lastUser.value = users[users.length - 1]?.content ?? "";
        lastAssistant.value = bots[bots.length - 1]?.content ?? "";
      } else if (msg.type === "conversation.delta") {
        if (!msg.payload.done) {
          lastAssistant.value += msg.payload.text || "";
        }
      } else if (msg.type === "conversation.message") {
        if (msg.payload.role === "user") lastUser.value = msg.payload.content;
        if (msg.payload.role === "assistant") lastAssistant.value = msg.payload.content;
      }
    } catch {
      /* ignore */
    }
  };
  socket.onclose = () => {
    connected.value = false;
    socket = null;
  };
}

async function openMain() {
  await invoke("show_main_window");
  await getCurrentWindow().hide();
}

onMounted(() => {
  void ensureWs();
  timer = window.setInterval(() => void ensureWs(), 3000);
});

onUnmounted(() => {
  if (timer) window.clearInterval(timer);
  socket?.close();
});
</script>

<template>
  <div class="float-root">
    <div class="bar">
      <span class="dot" :class="{ on: connected }" />
      <button type="button" class="ghost" @click="openMain">主窗</button>
      <button type="button" class="ghost" @click="getCurrentWindow().hide()">隐藏</button>
    </div>
    <AvatarStage :state="presentation" />
    <p class="line user" v-if="lastUser">{{ lastUser.slice(0, 48) }}</p>
    <p class="line bot" v-if="lastAssistant">{{ lastAssistant.slice(0, 64) }}</p>
  </div>
</template>

<style>
html,
body,
#app {
  margin: 0;
  height: 100%;
  background: transparent;
  font-family: "Segoe UI", "PingFang SC", sans-serif;
}
.float-root {
  margin: 8px;
  padding: 10px;
  border-radius: 16px;
  background: rgba(255, 255, 255, 0.92);
  border: 1px solid #e0d8cc;
  box-sizing: border-box;
  height: calc(100% - 16px);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
}
.bar {
  width: 100%;
  display: flex;
  justify-content: flex-end;
  align-items: center;
  gap: 6px;
}
.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #c9c;
  margin-right: auto;
}
.dot.on {
  background: #6a9;
}
button.ghost {
  border: none;
  background: #efe6da;
  border-radius: 6px;
  padding: 2px 8px;
  font-size: 12px;
  cursor: pointer;
}
.line {
  margin: 0;
  width: 100%;
  font-size: 11px;
  color: #4a4038;
  line-height: 1.35;
  max-height: 2.7em;
  overflow: hidden;
}
.line.user {
  color: #8a5a2b;
}
</style>
