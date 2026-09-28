<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { Coffee, Eye, Moon, RefreshCw, X } from "@lucide/vue";
import type { SendFn } from "./SettingsPanel.vue";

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
    error.value = String(cause);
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
    error.value = String(cause);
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
    error.value = String(cause);
  } finally {
    busy.value = false;
  }
}

watch(() => props.authed, (authed) => { if (authed) void refresh(); });
onMounted(() => void refresh());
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
.mode-card { display: grid; gap: 6px; text-align: left; border: 1px solid var(--line); border-radius: 10px; padding: 16px; background: #fff; color: inherit; }
.mode-card:hover:not(:disabled) { border-color: #bdd0c2; background: #f4f9f5; }
.mode-card strong { font-size: 13px; font-weight: 550; }
.mode-card span { color: var(--muted); font-size: 11px; line-height: 1.6; }
.mode-active { display: flex; align-items: center; gap: 14px; border: 1px solid #bdd0c2; border-radius: 10px; padding: 16px; background: #f4f9f5; color: #38634e; }
.mode-active-text { flex: 1; min-width: 0; display: grid; gap: 3px; }
.mode-active-text strong { font-size: 14px; }
.mode-active-text span { font-size: 12px; }
.mode-active-text p { margin: 0; color: var(--muted); font-size: 11px; }
.exit-button { display: inline-flex; align-items: center; gap: 5px; border: 1px solid #d8b0b6; border-radius: 7px; padding: 7px 12px; background: #f7eced; color: #7d4550; font-size: 12px; flex: none; }
.error { color: #a2535f; font-size: 12px; margin: 0; }
</style>
