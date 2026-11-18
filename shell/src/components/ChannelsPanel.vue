<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { Cable, CircleCheck, MessageCircle, RefreshCw, Copy } from "@lucide/vue";
import { describeGatewayError, gatewayStateLabel } from "../lib/gatewayErrorText";
import { errorSentence } from "../lib/userFacingError";
import type { SendFn } from "./SettingsPanel.vue";
const props = defineProps<{ send: SendFn; authed: boolean }>();
// Adapter state comes from the Core's `gateway.status`. The platform bridge is
// a separate concern from the local listener: `state === "listening"` says the
// loopback endpoint is up, while an outbound adapter is connected when
// its `adapters.<name>.connected` is true. Never render a credential: Core's payload
// does not carry one, and this type must not invite one.
//
type Adapter = { state: string; connected: boolean; error: string | null; accepted_messages: number; sent_messages: number; configured: boolean; authorized_senders: number };
type Gateway = { enabled: boolean; state: string; platforms: string[]; binding_count: number; endpoint: string | null; inflight: number; error: string | null; native_adapters: string[]; adapters?: Record<string, Adapter> };
import { createCoalescingQueue } from "../lib/refreshQueue";

const gateway = ref<Gateway | null>(null), error = ref("");
const copied = ref(false), busy = ref(false);
async function loadGateway() {
  if (!props.authed) return;
  error.value = "";
  try { gateway.value = (await props.send("gateway.status")).payload as unknown as Gateway; }
  catch (e) { error.value = errorSentence(e); }
}

// 采纳身份之后要立刻重读一次。若那一刻正好有一轮读取在跑，直接丢弃会让面板停
// 在采纳之前的状态上；合流队列把这一次记下来，等那轮结束补读。
const refresh = createCoalescingQueue(async () => {
  busy.value = true;
  try { await loadGateway(); } finally { busy.value = false; }
});
async function copyEndpoint() {
  try { await navigator.clipboard.writeText(gateway.value?.endpoint || ""); copied.value = true; }
  catch { error.value = "复制失败"; }
}
// The local listener's own state, which is NOT the same thing as an outbound
// adapter's connection. `ready` is accepted alongside `listening` because the
// status contract documents `listening` while older shells rendered `ready`.
const localState = computed(() => {
  const value = gateway.value;
  if (!value) return { label: "等待连接", online: false };
  // The label goes through the mapping: this chip used to fall through to
  // `value.state`, so a gateway that was up but misconfigured showed the user
  // "misconfigured" (seen in the recorded screenshot, not inferred).
  return {
    label: gatewayStateLabel(value.state),
    online: value.state === "listening" || value.state === "ready",
  };
});
function adapterOf(id: string): Adapter | null {
  return gateway.value?.adapters?.[id] ?? null;
}
// A QQ row must say what is actually true: connected, connecting, refused with
// a reason, or simply not configured. The old copy claimed "等待平台桥接 /
// 未连接" forever, which hid a real credential or connection failure.
function channelState(id: string): { detail: string; label: string; online: boolean } {
  const bound = gateway.value?.platforms.includes(id) ?? false;
  const adapter = adapterOf(id);
  if (!adapter) {
    return { detail: bound ? "已绑定身份 · 未配置平台凭据" : "未绑定身份", label: "未连接", online: false };
  }
  if (adapter.connected) {
    return { detail: `已连接 · 已收 ${adapter.accepted_messages} 条 · 已回 ${adapter.sent_messages} 条`, label: "已连接", online: true };
  }
  if (adapter.error) {
    // The error value is an English CODE from Core (see gatewayErrorText.ts);
    // rendering it bare is what §6.183 left unmeasured here. The sentence is
    // Chinese and the code stays as labelled detail.
    return { detail: describeGatewayError(adapter.error), label: "连接异常", online: false };
  }
  return { detail: adapter.state === "connecting" ? "正在连接…" : "已配置 · 等待连接", label: adapter.state === "connecting" ? "连接中" : "等待连接", online: false };
}
// The one adapter-specific thing worth surfacing as an alarm: configured
// credentials that are not working. Silence is what this row used to render.
const adapterError = computed(() => {
  const out: string[] = [];
  for (const [id, adapter] of Object.entries(gateway.value?.adapters ?? {})) {
    if (adapter.error) out.push(`${id}: ${describeGatewayError(adapter.error)}`);
  }
  return out.join("；");
});
// The gateway-wide error is an English code too, and the alert below used to
// print it as the whole message. Translated at the boundary like every other
// Core error, so the primary text is readable and the code survives as detail.
const gatewayError = computed(() =>
  gateway.value?.error ? describeGatewayError(gateway.value.error) : "",
);
watch(() => props.authed, refresh);
onMounted(refresh);
</script>
<template>
  <div class="channels-view">
    <div class="section-heading"><div><span class="eyebrow">CONNECTIONS</span><h2>换个地方，继续聊</h2></div><button class="icon-button ghost" title="刷新渠道状态" aria-label="刷新渠道状态" :disabled="!authed || busy" @click="refresh"><RefreshCw :size="18" /></button></div>
    <div class="channel-row desktop-channel"><span class="channel-symbol"><CircleCheck :size="22" /></span><div><h3>桌面</h3><p>早空 Sora</p></div><span class="status-label" :class="{ online: authed }">{{ authed ? '已连接' : '未连接' }}</span></div>
    <div v-for="channel in [{ id: 'wechat', name: '微信' }, { id: 'qq', name: 'QQ' }, { id: 'onebot', name: 'SnowLuma / OneBot' }, { id: 'custom', name: '自定义渠道' }]" :key="channel.id" class="channel-row">
      <span class="channel-symbol" :class="channel.id"><component :is="channel.id === 'custom' ? Cable : MessageCircle" :size="22" /></span>
      <div><h3>{{ channel.name }}</h3><p :data-state="channelState(channel.id).online ? 'online' : 'offline'">{{ channelState(channel.id).detail }}</p></div><span class="status-label" :class="{ online: channelState(channel.id).online }">{{ channelState(channel.id).label }}</span>
    </div>
    <section class="settings-section gateway-status">
      <div class="section-heading"><h3>本地网关</h3><span class="status-label" :class="{ online: localState.online }">{{ localState.label }}</span></div>
      <dl><div><dt>已绑定身份</dt><dd>{{ gateway?.binding_count ?? 0 }}</dd></div><div><dt>正在处理</dt><dd>{{ gateway?.inflight ?? 0 }}</dd></div></dl>
      <div v-if="gateway?.endpoint" class="endpoint"><code>{{ gateway.endpoint }}</code><button class="icon-button ghost" :title="copied ? '已复制' : '复制地址'" aria-label="复制地址" @click="copyEndpoint"><Copy :size="16" /></button></div>
      <p v-if="gatewayError || adapterError || error" class="error" role="alert">{{ error || gatewayError || adapterError }}</p>
    </section>
  </div>
</template>
<style scoped>
.section-heading h2 { font-size: 24px; margin: 9px 0 24px; }
.channel-row { display: flex; gap: 15px; align-items: center; min-height: 92px; border-bottom: 1px solid var(--line); }
.channel-row h3 { font-size: 14px; margin: 0 0 6px; }
.channel-row p { font-size: 12px; color: var(--muted); margin: 0; }
.channel-symbol { width: 44px; height: 44px; display: grid; place-items: center; color: var(--accent-strong); background: var(--accent-soft); border-radius: 12px; flex: none; }
.channel-symbol.qq { color: var(--info); background: var(--info-soft); }
.channel-symbol.custom { color: var(--rose-strong); background: var(--rose-soft); }
.channel-row .status-label { margin-left: auto; flex: none; font-size: 11px; }
.gateway-status { margin-top: 28px; }
dl div { display: flex; justify-content: space-between; font-size: 13px; padding: 10px 0; }
dt { color: var(--muted); }
dd { margin: 0; }
.endpoint { display: flex; align-items: center; gap: 8px; }
.endpoint code { overflow-wrap: anywhere; min-width: 0; }
</style>
