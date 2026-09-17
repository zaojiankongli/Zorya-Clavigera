<script setup lang="ts">
import { invoke } from "@tauri-apps/api/core";
import { onMounted, onUnmounted, ref } from "vue";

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
};

const status = ref<CoreStatus | null>(null);
const health = ref<Health | null>(null);
const wsState = ref<"idle" | "connecting" | "authed" | "error">("idle");
const wsError = ref<string | null>(null);

let timer: number | undefined;
let socket: WebSocket | null = null;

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
      ensureWs();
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

function ensureWs() {
  if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)) {
    return;
  }
  const ready = status.value?.ready;
  if (!ready) return;
  wsState.value = "connecting";
  wsError.value = null;
  // ADR-06: token is NEVER in the URL. Auth is the first WS message.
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
      } else if (msg.type === "error") {
        wsState.value = "error";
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

async function restart() {
  try {
    status.value = await invoke<CoreStatus>("core_restart");
    health.value = null;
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
  timer = window.setInterval(() => void refresh(), 2000);
});

onUnmounted(() => {
  if (timer) window.clearInterval(timer);
  socket?.close();
});
</script>

<template>
  <main class="page">
    <header>
      <h1>早空 Sora</h1>
      <p class="sub">M0 壳进程监督 · 零 Provider</p>
    </header>

    <section class="card">
      <h2>Core</h2>
      <p>状态：<strong>{{ status?.phase ?? "…" }}</strong></p>
      <p v-if="status?.ready">
        {{ status.ready.version }} · {{ status.ready.host }}:{{ status.ready.port }}
      </p>
      <p class="muted" v-if="status?.ready">{{ status.ready.data_dir }}</p>
      <p class="error" v-if="status?.error">{{ status.error }}</p>
      <p class="muted">重启次数：{{ status?.restarts ?? 0 }}</p>
      <button type="button" @click="restart">重启 Core</button>
    </section>

    <section class="card">
      <h2>健康</h2>
      <template v-if="health">
        <p>{{ health.status }} · db_ok={{ health.db_ok }}</p>
        <ul class="providers">
          <li v-for="(v, k) in health.providers" :key="k">{{ k }}: {{ v }}</li>
        </ul>
      </template>
      <p v-else class="muted">暂无</p>
    </section>

    <section class="card">
      <h2>协议连接</h2>
      <p>
        WS 鉴权：<strong>{{ wsState }}</strong>
        <span class="muted">（token 不进 URL，首条 auth）</span>
      </p>
      <p class="error" v-if="wsError">{{ wsError }}</p>
    </section>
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
  margin: 0;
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
button:hover {
  background: #e5d6c4;
}
</style>
