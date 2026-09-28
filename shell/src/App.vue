<script setup lang="ts">
import { computed, ref } from "vue";
import { MessageCircle, BookHeart, Cable, Settings2, Monitor, ArrowUpRight, ShieldCheck, VolumeX, Volume2, RotateCw, FolderKanban, BellRing, Coffee } from "@lucide/vue";
import AvatarStage from "./components/AvatarStage.vue";
import ChatPane from "./components/ChatPane.vue";
import SettingsPanel from "./components/SettingsPanel.vue";
import ChannelsPanel from "./components/ChannelsPanel.vue";
import OnboardingPanel from "./components/OnboardingPanel.vue";
import AudioSettings from "./components/AudioSettings.vue";
import ProviderConfig from "./components/ProviderConfig.vue";
import ProjectPanel from "./components/ProjectPanel.vue";
import InitiativesPanel from "./components/InitiativesPanel.vue";
import CoPresencePanel from "./components/CoPresencePanel.vue";
import VaultPanel from "./components/VaultPanel.vue";
import { useCompanion } from "./composables/useCompanion";
import { useBodySurface } from "./composables/useBodySurface";

const { status, health, onboarding, presentation, error, messages, activeRunId, sending,
  pendingApprovals, lastToolResult, lastOpenUrl, profiles, authed, needsWizard, connectionLabel,
  voiceMuted, voiceReady, ttsState, setVoiceMuted,
  recording, transcribing, startTalk, stopTalkAndSend,
  send, request, sendChat, cancel, history, restart, approve, reject } = useCompanion();
const { active, error: bodyError, switchTo } = useBodySurface("main");
const view = ref("chat");
const nav = [
  { id: "chat", label: "相伴", icon: MessageCircle },
  { id: "projects", label: "项目", icon: FolderKanban },
  { id: "copresence", label: "共处", icon: Coffee },
  { id: "initiatives", label: "提议", icon: BellRing },
  { id: "memory", label: "记忆", icon: BookHeart },
  { id: "channels", label: "渠道", icon: Cable },
  { id: "settings", label: "设置", icon: Settings2 },
];
const title = computed(() => ({ chat: "和早空在一起", projects: "共同项目", copresence: "安静共处", initiatives: "主动提议", memory: "我们记得的事", channels: "相连的地方", settings: "偏好与设置" })[view.value]);
const providerLabel = computed(() => profiles.value.find(p => p.active)?.label || (health.value?.providers.chat?.includes("disabled") ? "离线" : "未配置"));
const ttsLabel = computed(() => ttsState.value === "configured" ? "已启用 · 回复后自动朗读" : ttsState.value === "needs_profile" ? "已设 API Key，未开启语音档位" : "未启用");
const voiceStatusText = computed(() => voiceReady.value ? (voiceMuted.value ? "语音已静音" : "语音已就绪") : "语音未启用");
function navigate(id: string) {
  view.value = id;
  if (id === "settings" && authed.value) void request("model.profiles");
}
</script>

<template>
  <main class="sora-app">
    <aside class="nav-rail">
      <a class="brand-mark" href="#" aria-label="早空首页" @click.prevent="navigate('chat')">早</a>
      <nav aria-label="主要导航">
        <button v-for="item in nav" :key="item.id" :class="{ selected: view === item.id }" :aria-current="view === item.id ? 'page' : undefined" :title="item.label" @click="navigate(item.id)"><component :is="item.icon" :size="21" :stroke-width="1.65" /><span>{{ item.label }}</span><i v-if="item.id === 'settings' && pendingApprovals.length" class="notification-dot" /></button>
      </nav>
      <div class="rail-bottom"><span class="status-dot" :class="{ online: authed }" :title="connectionLabel" /><span>SORA</span></div>
    </aside>
    <div class="app-content">
      <header class="app-header"><div class="header-title"><span class="header-brand">早空 <span>Sora</span></span><i /><span class="current-view">{{ title }}</span></div><button class="desktop-switch" title="到桌面陪伴" :disabled="!!needsWizard" @click="switchTo('float')"><Monitor :size="16" /><span>桌面陪伴</span><ArrowUpRight :size="14" /></button></header>
      <div v-if="error || bodyError" class="connection-error" role="alert">{{ error || bodyError }}<button class="icon-button ghost" title="重试连接" aria-label="重试连接" @click="restart"><RotateCw :size="15" /></button></div>
      <div v-show="view === 'chat'" class="companion-view">
        <section class="presence-area" aria-label="早空">
          <div class="presence-heading"><span class="eyebrow">SORA / 早空</span><h1>今天，也在这里。</h1><span class="presence-status"><span class="status-dot" :class="{ online: authed }" />{{ activeRunId ? '正在回应你' : authed ? '在你身边' : '等待连接' }}</span></div>
          <div class="character-space"><AvatarStage v-if="active && view === 'chat'" :state="presentation" /></div>
          <div class="presence-footer"><span><ShieldCheck :size="14" /> 本地相伴</span><button v-if="voiceReady" type="button" class="voice-toggle" :title="voiceMuted ? '开启语音' : '静音'" :aria-label="voiceMuted ? '开启语音' : '静音'" @click="setVoiceMuted(!voiceMuted)"><component :is="voiceMuted ? VolumeX : Volume2" :size="14" /> {{ voiceStatusText }}</button><span v-else><VolumeX :size="14" /> {{ voiceStatusText }}</span></div>
        </section>
        <section class="conversation-area" aria-label="对话">
          <div class="conversation-heading"><div><h2>聊聊吧</h2><span>此刻，和你</span></div><span class="connection-state" :data-state="authed ? 'authed' : 'offline'"><span class="status-dot" :class="{ online: authed }" />{{ connectionLabel }}</span></div>
          <ChatPane :messages="messages" :authed="authed" :sending="sending" :active-run-id="activeRunId" :send-chat="sendChat" :cancel="cancel" :history="history" :recording="recording" :transcribing="transcribing" :start-talk="startTalk" :stop-talk-and-send="stopTalkAndSend" />
          <div class="conversation-footer"><span>{{ onboarding?.nickname ? `${onboarding.nickname}与早空` : '你与早空' }}</span><span>{{ health?.providers.chat?.includes('disabled') ? '离线模式' : '本机保存' }}</span></div>
        </section>
      </div>
      <div v-show="view !== 'chat'" class="detail-scroll">
        <div class="detail-content">
          <ChannelsPanel v-if="view === 'channels'" :send="send" :authed="authed" />
          <ProjectPanel v-if="view === 'projects'" :send="send" :authed="authed" />
          <CoPresencePanel v-if="view === 'copresence'" :send="send" :authed="authed" />
          <InitiativesPanel v-if="view === 'initiatives'" :send="send" :authed="authed" />
          <template v-if="view === 'memory'"><span class="eyebrow">OUR MEMORIES</span><h1 class="detail-title">我们记得的事</h1></template>
          <template v-if="view === 'settings'">
            <span class="eyebrow">PREFERENCES</span><h1 class="detail-title">让相处更自在</h1>
            <section class="settings-section provider-section"><div class="section-heading"><h2>模型与声音</h2><button class="icon-button ghost" title="刷新服务状态" aria-label="刷新服务状态" :disabled="!authed" @click="request('model.profiles')"><RotateCw :size="16" /></button></div>
              <div class="preference-row"><span>对话</span><span class="muted">{{ providerLabel }}</span></div>
              <div v-for="profile in profiles" :key="String(profile.id)" class="preference-row"><span>{{ profile.label }}</span><span class="muted">{{ profile.active ? '当前' : profile.available ? '可用' : '未配置' }}</span></div>
              <div class="preference-row"><span>语音 / TTS</span><span class="muted">{{ ttsLabel }}</span></div>
              <div class="preference-row"><span>实时多模态 / Omni</span><span class="muted">未配置</span></div>
              <p v-if="!voiceReady" class="voice-hint">语音也可直接在下方「自定义 Provider 配置」里填写，保存后自动重启生效；无需手动设环境变量。</p>
              <ProviderConfig :restart="restart" />
            </section>
            <AudioSettings v-if="active" />
            <VaultPanel v-if="authed" :send="send" :authed="authed" />
          </template>
          <SettingsPanel v-show="view === 'memory' || view === 'settings'" :mode="view === 'memory' ? 'memory' : 'settings'" :send="send" :authed="authed" :pending-approvals="pendingApprovals" :last-tool-result="lastToolResult" :last-open-url="lastOpenUrl" :approve="approve" :reject="reject" />
          <section v-if="view === 'settings'" class="settings-section"><div class="section-heading"><h2>本机连接</h2><button :disabled="!status" @click="restart"><RotateCw :size="15" />重新启动</button></div><p class="muted">{{ status?.ready?.version || '尚未启动' }} · {{ connectionLabel }}</p><p class="muted">{{ status?.ready?.data_dir }}</p><p v-if="status?.error" class="error">{{ status.error }}</p></section>
        </div>
      </div>
    </div>
    <OnboardingPanel v-if="needsWizard && onboarding" :onboarding="onboarding" :send="send" />
  </main>
</template>

<style scoped>
.sora-app { height: 100dvh; min-height: 480px; display: grid; grid-template-columns: 76px minmax(0, 1fr); }
.nav-rail { border-right: 1px solid var(--line); background: #f6f8f6; display: flex; flex-direction: column; align-items: center; padding: 22px 8px 18px; }
.brand-mark { display: grid; place-items: center; width: 38px; height: 38px; font-size: 22px; text-decoration: none; font-weight: 500; border: 1px solid #aac0b3; border-radius: 8px; color: #406e59; }
.nav-rail nav { width: 100%; margin-top: 48px; display: flex; flex-direction: column; gap: 12px; }
.nav-rail nav button { position: relative; display: flex; flex-direction: column; gap: 7px; width: 100%; min-height: 60px; background: none; border: 0; color: #87918a; padding: 10px 4px; }
.nav-rail nav button span { font-size: 10px; }
.nav-rail nav button.selected { color: var(--accent); background: #e9f0eb; }
.notification-dot { position: absolute; top: 9px; right: 11px; width: 5px; height: 5px; border-radius: 50%; background: var(--rose); }
.rail-bottom { display: flex; flex-direction: column; gap: 11px; align-items: center; margin-top: auto; font-size: 8px; color: #98a49b; }
.app-content { min-width: 0; min-height: 0; display: flex; flex-direction: column; }
.app-header { display: flex; justify-content: space-between; align-items: center; gap: 10px; height: 76px; flex: none; padding: 0 30px; border-bottom: 1px solid var(--line); background: #ffffffb3; }
.header-title { display: flex; align-items: center; gap: 18px; min-width: 0; }
.header-brand { font-size: 17px; font-weight: 600; white-space: nowrap; }
.header-brand span { font-size: 13px; color: #748b7c; font-weight: 400; margin-left: 6px; }
.header-title i { width: 1px; height: 14px; background: var(--line); }
.current-view { color: var(--muted); font-size: 12px; }
.desktop-switch { border-color: var(--line); background: white; font-size: 12px; padding: 7px 11px; }
.companion-view { flex: 1; display: grid; grid-template-columns: minmax(260px, 46%) minmax(0, 1fr); min-height: 0; }
.presence-area { position: relative; min-width: 0; min-height: 0; display: flex; flex-direction: column; background: #f1f6f2; border-right: 1px solid var(--line); overflow: hidden; }
.presence-heading { padding: 30px 30px 0; z-index: 1; flex: none; }
.presence-heading h1 { font-weight: 500; font-size: 26px; line-height: 1.5; margin: 10px 0 12px; }
.presence-status { font-size: 11px; color: #738578; display: flex; align-items: center; gap: 7px; }
.character-space { min-height: 0; flex: 1; width: 100%; }
.presence-footer { display: flex; justify-content: space-between; gap: 8px; padding: 14px 25px 22px; font-size: 10px; color: #839588; flex: none; }
.presence-footer span { display: inline-flex; align-items: center; gap: 5px; }
.conversation-area { min-width: 0; min-height: 0; padding: 28px 30px 16px; display: flex; flex-direction: column; background: #fdfefd; }
.conversation-heading { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex: none; padding-bottom: 12px; border-bottom: 1px solid var(--line); }
.conversation-heading h2 { font-size: 17px; font-weight: 500; margin: 0 0 6px; }
.conversation-heading div > span { font-size: 10px; color: #98a69d; }
.connection-state { display: inline-flex; gap: 6px; align-items: center; font-size: 10px; color: var(--muted); }
.conversation-footer { display: flex; justify-content: space-between; color: #a4aea7; font-size: 9px; padding: 10px 0 0; flex: none; }
.detail-scroll { overflow: auto; flex: 1; min-height: 0; }
.detail-content { max-width: 760px; padding: 38px 40px 60px; margin: 0 auto; }
.detail-title { font-size: 25px; font-weight: 500; margin: 10px 0 20px; }
.preference-row { display: flex; gap: 15px; justify-content: space-between; align-items: center; padding: 13px 0; font-size: 13px; border-top: 1px solid #edf1ee; }
.preference-row .muted { text-align: right; }
.voice-toggle { display: inline-flex; align-items: center; gap: 5px; background: none; border: 0; padding: 0; font-size: 10px; color: #839588; cursor: pointer; }
.voice-hint { margin: 4px 0 0; font-size: 12px; line-height: 1.7; }
.voice-hint code { background: #eef3ef; padding: 1px 6px; border-radius: 4px; font-size: 11px; }
.connection-error { padding: 5px 22px; background: #faf0f1; color: #9b515e; display: flex; justify-content: space-between; align-items: center; font-size: 12px; overflow-wrap: anywhere; }
@media (max-width: 900px) {
  .companion-view { grid-template-columns: minmax(230px, 42%) minmax(0, 1fr); }
  .conversation-area { padding: 22px 20px 14px; }
  .presence-heading { padding: 25px 22px 0; }
  .presence-heading h1 { font-size: 23px; }
  .presence-footer { padding: 12px 16px; }
  .current-view, .header-title i { display: none; }
}
@media (max-width: 620px) {
  .sora-app { height: auto; min-height: 100dvh; grid-template-columns: minmax(0, 1fr); padding-bottom: 64px; }
  .nav-rail { position: fixed; z-index: 10; inset: auto 0 0; padding: 0 12px; height: 64px; border-right: 0; border-top: 1px solid var(--line); background: #f7faf8f5; }
  .brand-mark, .rail-bottom { display: none; }
  .nav-rail nav { margin: 0; flex-direction: row; gap: 5px; }
  .nav-rail nav button { flex: 1 1 0; width: auto; min-width: 0; min-height: 58px; margin-top: 3px; gap: 4px; }
  .app-header { height: 64px; padding: 0 18px; }
  .desktop-switch { padding: 7px 9px; }
  .companion-view { grid-template-columns: minmax(0, 1fr); }
  .presence-area { height: 330px; border-right: 0; border-bottom: 1px solid var(--line); }
  .presence-heading { position: absolute; left: 0; top: 0; padding: 22px 18px; pointer-events: none; }
  .presence-heading h1 { font-size: 18px; max-width: 115px; margin-top: 9px; }
  .character-space { position: absolute; height: 310px; width: 75%; right: 0; bottom: 0; }
  .presence-footer { position: absolute; bottom: 6px; left: 18px; padding: 0; flex-direction: column; gap: 6px; }
  .conversation-area { height: 490px; padding: 22px 18px 12px; }
  .detail-content { padding: 28px 20px 38px; }
  .detail-scroll { overflow: visible; }
}
</style>
