<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { Cable, CircleCheck, MessageCircle, RefreshCw, Copy } from "@lucide/vue";
import type { SendFn } from "./SettingsPanel.vue";
const props = defineProps<{ send: SendFn; authed: boolean }>();
type Gateway = { enabled: boolean; state: string; platforms: string[]; binding_count: number; endpoint: string | null; inflight: number; error: string | null; native_adapters: string[] };
const gateway = ref<Gateway | null>(null), error = ref("");
const copied = ref(false), busy = ref(false);
async function refresh() {
  if (!props.authed || busy.value) return;
  busy.value = true; error.value = "";
  try { gateway.value = (await props.send("gateway.status")).payload as unknown as Gateway; }
  catch (e) { error.value = String(e); }
  finally { busy.value = false; }
}
async function copyEndpoint() {
  try { await navigator.clipboard.writeText(gateway.value?.endpoint || ""); copied.value = true; }
  catch { error.value = "复制失败"; }
}
watch(() => props.authed, refresh);
onMounted(refresh);
</script>
<template>
  <div class="channels-view">
    <div class="section-heading"><div><span class="eyebrow">CONNECTIONS</span><h2>换个地方，继续聊</h2></div><button class="icon-button ghost" title="刷新渠道状态" aria-label="刷新渠道状态" :disabled="!authed || busy" @click="refresh"><RefreshCw :size="18" /></button></div>
    <div class="channel-row desktop-channel"><span class="channel-symbol"><CircleCheck :size="22" /></span><div><h3>桌面</h3><p>早空 Sora</p></div><span class="status-label" :class="{ online: authed }">{{ authed ? '已连接' : '未连接' }}</span></div>
    <div v-for="channel in [{ id: 'wechat', name: '微信' }, { id: 'qq', name: 'QQ' }, { id: 'custom', name: '自定义渠道' }]" :key="channel.id" class="channel-row">
      <span class="channel-symbol" :class="channel.id"><component :is="channel.id === 'custom' ? Cable : MessageCircle" :size="22" /></span>
      <div><h3>{{ channel.name }}</h3><p>{{ gateway?.platforms.includes(channel.id) ? '已绑定身份 · 等待平台桥接' : '未绑定身份' }}</p></div><span class="status-label">{{ gateway?.native_adapters.includes(channel.id) ? '适配器可用' : '未连接' }}</span>
    </div>
    <section class="settings-section gateway-status">
      <div class="section-heading"><h3>本地网关</h3><span class="status-label" :class="{ online: gateway?.state === 'ready' }">{{ !gateway ? '等待连接' : gateway.state === 'disabled' ? '未启用' : gateway.state === 'ready' ? '可用' : gateway.state }}</span></div>
      <dl><div><dt>已绑定身份</dt><dd>{{ gateway?.binding_count ?? 0 }}</dd></div><div><dt>正在处理</dt><dd>{{ gateway?.inflight ?? 0 }}</dd></div></dl>
      <div v-if="gateway?.endpoint" class="endpoint"><code>{{ gateway.endpoint }}</code><button class="icon-button ghost" :title="copied ? '已复制' : '复制地址'" aria-label="复制地址" @click="copyEndpoint"><Copy :size="16" /></button></div>
      <p v-if="gateway?.error || error" class="error" role="alert">{{ error || gateway?.error }}</p>
    </section>
  </div>
</template>
<style scoped>
.section-heading h2 { font-size: 24px; margin: 9px 0 24px; }
.channel-row { display: flex; gap: 15px; align-items: center; min-height: 92px; border-bottom: 1px solid var(--line); }
.channel-row h3 { font-size: 14px; margin: 0 0 6px; }
.channel-row p { font-size: 12px; color: var(--muted); margin: 0; }
.channel-symbol { width: 44px; height: 44px; display: grid; place-items: center; color: var(--accent); background: #edf3ef; border-radius: 8px; flex: none; }
.channel-symbol.qq { color: #477fa0; background: #edf3f7; }
.channel-symbol.custom { color: #987483; background: #f7eff2; }
.channel-row .status-label { margin-left: auto; flex: none; font-size: 11px; }
.gateway-status { margin-top: 28px; }
dl div { display: flex; justify-content: space-between; font-size: 13px; padding: 10px 0; }
dt { color: var(--muted); }
dd { margin: 0; }
.endpoint { display: flex; align-items: center; gap: 8px; }
.endpoint code { overflow-wrap: anywhere; min-width: 0; }
</style>
