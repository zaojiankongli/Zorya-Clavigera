<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { invoke, isTauri } from "@tauri-apps/api/core";
import { Cable, CircleCheck, MessageCircle, RefreshCw, Copy } from "@lucide/vue";
import { describeGatewayError, gatewayStateLabel } from "../lib/gatewayErrorText";
import { describeTechnicalFailure } from "../lib/userFacingError";
import type { SendFn } from "./SettingsPanel.vue";
// 管理端从 bridge 派生写入通道；桌面端不传 backend，仍走 Tauri invoke 路径。
const props = defineProps<{ send: SendFn; authed: boolean; restart: () => Promise<void> | void; backend?: { set(v: Record<string, string>): Promise<unknown> } }>();
// Adapter state comes from the Core's `gateway.status`. The platform bridge is
// a separate concern from the local listener: `state === "listening"` says the
// loopback endpoint is up, while an outbound adapter (QQ) is connected when
// `adapters.qq.connected` is true. Never render a credential: Core's payload
// does not carry one, and this type must not invite one.
//
// `pairing_candidates` IS an openid, and it is the one deliberate exception:
// the user turns the pairing window on precisely to learn their own openid.
// Core only sends it while the window is open (and sends [] once it is closed),
// and the value rides the authenticated loopback WS, never a log.
type Adapter = { state: string; connected: boolean; error: string | null; accepted_messages: number; sent_messages: number; configured: boolean; authorized_senders: number; pairing: boolean; pairing_candidates: string[] };
type Gateway = { enabled: boolean; state: string; platforms: string[]; binding_count: number; endpoint: string | null; inflight: number; error: string | null; native_adapters: string[]; adapters?: Record<string, Adapter> };
const gateway = ref<Gateway | null>(null), error = ref("");
const copied = ref(false), busy = ref(false);
// Adoption result, shown next to the button. Kept separate from `error` so a
// successful adopt cannot be rendered as a failure (and vice versa).
const pairingNotice = ref(""), adopting = ref("");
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
// The QQ pairing window's candidates, if the user opened one and someone wrote
// in. Empty whenever Core reports pairing=false, so a closed window cannot
// leave stale openids on screen.
const pairingCandidates = computed<string[]>(() => adapterOf("qq")?.pairing_candidates ?? []);
const pairingOpen = computed(() => adapterOf("qq")?.pairing === true);
// Adopt one candidate as the owner: write it into SORA_QQ_ALLOWED_SENDERS and
// clear SORA_QQ_PAIRING in the SAME payload, so the discovery window closes the
// moment an identity is chosen (safe default). Nothing here auto-trusts: the
// user has to click, which is the point of the whole flow.
//
// The read-modify-write and DPAPI treatment live behind the existing
// `provider_config_set` command; no new IPC command is introduced.
//
// Then restart Core, because the allowlist is read once at boot:
// `QqBotConfig.from_env()` builds the adapter, and `CoreProcess::start()`
// re-reads provider-env.json on every spawn. Without the restart the user has
// clicked, been told "adopted", and still gets nothing -- the adapter is still
// running with the empty allowlist, so their next message is still rejected.
// The pre-existing `restart` prop (already used by ProviderConfig for the same
// reason) closes the socket and brings Core back with the new env, so no new
// IPC command and no second config-reading path is introduced.
async function adopt(openid: string) {
  if (adopting.value) return;
  adopting.value = openid; pairingNotice.value = ""; error.value = "";
  try {
    if (!isTauri() && !props.backend) { error.value = "请在桌面应用内采纳（浏览器预览不写本机配置）。"; return; }
    if (props.backend) {
      await props.backend.set({
        SORA_QQ_ALLOWED_SENDERS: JSON.stringify([openid]),
        SORA_QQ_PAIRING: "",
      });
    } else {
      await invoke("provider_config_set", {
        config: {
          SORA_QQ_ALLOWED_SENDERS: JSON.stringify([openid]),
          // Empty string = delete this key (merge semantics): the window closes.
          SORA_QQ_PAIRING: "",
        },
      });
    }
    // Applied now, not "after you restart". Restart is only claimed once it
    // actually returned: a failure lands in `error`, never in the success note.
    await props.restart();
    pairingNotice.value = "已采纳为你的身份，配对窗口已关闭，Core 已重启生效。";
    await refresh();
  } catch (e) {
    // Tauri commands reject with a plain ENGLISH sentence (core_process.rs:
    // "CryptProtectData failed"), and this ref is the alert text -- without a
    // Chinese sentence in front, that sentence is the whole message.
    // Tauri commands reject with a plain ENGLISH sentence (core_process.rs:
    // "CryptProtectData failed"); this helper keeps that as labelled detail behind a
    // Chinese sentence -- one shape for every technical boundary in the shell.
    error.value = describeTechnicalFailure("渠道设置没能生效", e);
  } finally { adopting.value = ""; }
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
    <section v-if="pairingOpen" class="settings-section pairing" data-testid="qq-pairing">
      <div class="section-heading"><h3>QQ 身份配对</h3><span class="status-label">窗口已开</span></div>
      <p class="muted">配对窗口开着时，陌生人发来的消息<strong>不会</strong>进入她、也不会写进记忆；只把对方 openid 记在这里，等你点一下确认那是不是你。</p>
      <template v-if="pairingCandidates.length">
        <p class="muted">收到下列 openid 的消息（最多记 4 个）：</p>
        <div v-for="openid in pairingCandidates" :key="openid" class="pairing-candidate">
          <code>{{ openid }}</code>
          <button type="button" class="adopt-button" :disabled="!!adopting" @click="adopt(openid)">
            {{ adopting === openid ? "采纳中…" : "采纳为我的身份" }}
          </button>
        </div>
      </template>
      <p v-else class="muted">还没有收到消息。请用你的 QQ 给机器人发一条私聊消息，然后刷新本页。</p>
      <p v-if="pairingNotice" class="muted" data-testid="qq-pairing-notice">{{ pairingNotice }}</p>
    </section>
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
.pairing { margin-top: 28px; }
.pairing-candidate { display: flex; align-items: center; gap: 10px; justify-content: space-between; padding: 8px 0; }
.pairing-candidate code { overflow-wrap: anywhere; min-width: 0; font-size: 12px; }
.adopt-button { flex: none; }
</style>
