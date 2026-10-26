<script setup lang="ts">
import { computed, defineAsyncComponent, ref, watch } from "vue";
import { Monitor, ArrowUpRight, RotateCw, Palette, PanelLeftClose, PanelLeftOpen, LockOpen } from "@lucide/vue";
// Only the surfaces a window paints before the user touches anything are in the
// first-load chunk: the chat view, the navigation rail and the wizard. Everything
// behind a navigation click is split out, so opening the settings, projects or
// vault panels no longer costs every start-up their parse + CSS. Each of these is
// a local file served from disk, so the chunk arrives on the first click.
import PresenceScene from "./components/PresenceScene.vue";
import GoalCard from "./components/GoalCard.vue";
import AppNavigation from "./components/AppNavigation.vue";
import ChatPane from "./components/ChatPane.vue";
import OnboardingPanel from "./components/OnboardingPanel.vue";
import RecentActivityCard from "./components/RecentActivityCard.vue";
import CompanionLifeCard from "./components/CompanionLifeCard.vue";
import ReflectionReview from "./components/ReflectionReview.vue";
import InnerThoughtsCard from "./components/InnerThoughtsCard.vue";
import DiaryCard from "./components/DiaryCard.vue";
import AddressCard from "./components/AddressCard.vue";
import HerFocusCard from "./components/HerFocusCard.vue";
import CultureMemesCard from "./components/CultureMemesCard.vue";
import LandmarksCard from "./components/LandmarksCard.vue";
import RitualsCard from "./components/RitualsCard.vue";
import { useCompanion } from "./composables/useCompanion";
import { useOmniCall } from "./composables/useOmniCall";
import { useBodySurface } from "./composables/useBodySurface";

const AppearanceSettings = defineAsyncComponent(() => import("./components/AppearanceSettings.vue"));
const SettingsPanel = defineAsyncComponent(() => import("./components/SettingsPanel.vue"));
const ChannelsPanel = defineAsyncComponent(() => import("./components/ChannelsPanel.vue"));
const AudioSettings = defineAsyncComponent(() => import("./components/AudioSettings.vue"));
const ProviderConfig = defineAsyncComponent(() => import("./components/ProviderConfig.vue"));
const ProjectPanel = defineAsyncComponent(() => import("./components/ProjectPanel.vue"));
const InitiativesPanel = defineAsyncComponent(() => import("./components/InitiativesPanel.vue"));
const CoPresencePanel = defineAsyncComponent(() => import("./components/CoPresencePanel.vue"));
const VaultPanel = defineAsyncComponent(() => import("./components/VaultPanel.vue"));
const AutonomyPanel = defineAsyncComponent(() => import("./components/AutonomyPanel.vue"));
const SkillsPanel = defineAsyncComponent(() => import("./components/SkillsPanel.vue"));

const { status, webviewNotice, health, onboarding, presentation, error, messages, activeRunId, sending,
  pendingApprovals, lastToolResult, lastOpenUrl, profiles, authed, needsWizard, connectionLabel,
  startupBlocked, startupBlockReason, unlockVault,
  voiceMuted, voiceReady, ttsState, setVoiceMuted,
  recording, transcribing, startTalk, stopTalkAndSend,
  recentSteps,
  conversationId,
  reflectionCandidates, promoteReflection, rejectReflection,
  innerThoughts, sharedThoughts, innerError, shareThought, hideThought,
  innerSpaceEnabled, setInnerSpace, forgetThought, cultureMemes, retireMeme,
  landmarks, addLandmark, removeLandmark, landmarkError,
  rituals, ritualError, addRitual, confirmRitual, skipRitual, pauseRitual, updateRitual,
  herGoals, herNextSteps, herQuestions, herImpulses, refreshHerFocus,
  skills, skillsError, refreshSkills, setSkillEnabled, deleteSkill,
  skillLimits, skillLimitError, explainSkill,
  skillCompetence, skillCompetenceError, readSkillCompetence,
  // The initiatives panel used to call useCompanion() itself -- a second WebSocket,
  // a second 2.5s core_status poll and a second reading of the SAME facts in one
  // window. It now renders the state of this instance instead.
  initiativeCandidates, initiativeDecided, initiativeVerdicts, initiativeBusy, initiativeError,
  goals, goalProposals, goalsCompleted, goalsAbandoned, goalExplanation, goalExplained, goalBusy, goalError, acceptGoal, explainGoal, createGoal, completeGoal, pauseGoal, abandonGoal, goalOwnerFilter, setGoalOwnerFilter,
  agreements, agreementBusy, agreementError, addAgreement, supersedeAgreement,
  refreshInitiatives, decideInitiative,
  lifeSnapshot,
  typingLine,
  awayLine,
  diaryEntries, diaryToday, diaryError, refreshDiary,
    send, request, sendChat, cancel, history, restart, approve, reject, onOmniEvent,
  loadOlder, historyExhausted, loadAround,
  focusMessageId, jumpToMessage, clearFocusMessage, startNewConversation,
  conversations, conversationsMore, refreshConversations, switchConversation,
  curiosities, curiosityTotal, curiosityError, refreshCuriosities, decideCuriosity,
  curiositySweepAt, curiositySweepAdded, curiosityDecided, curiosityDecidedTotal,
  addCuriosity,
  userFacts, forgetUserFact, refreshUserFacts,
} = useCompanion("main");
// P-162: the call lives beside the chat, not inside the store: it owns browser
// audio resources, and they must die with the component that opened them.
const {
  state: omniState,
  line: omniLine,
  error: omniError,
  start: startOmniCall,
  interrupt: interruptOmniCall,
  end: endOmniCall,
} = useOmniCall(send, onOmniEvent);
const omniConfigured = computed(() => health.value?.providers.omni === "configured");
const { active, error: bodyError, switchTo } = useBodySurface("main");
// P-07: a dismissible notice, not an error -- the app works, it just lost the old
// WebView2 profile (local state) because the default location was unwritable.
const webviewNoticeDismissed = ref(false);
const view = ref("chat");

/// P-196: a search hit can take the person back to the line it found: switch to the
/// conversation, load the window that ends at it, and mark it.
async function onJumpToMessage(seq: number): Promise<void> {
  view.value = "chat";
  await jumpToMessage(seq);
}
const focusChat = ref(false);

// W1/W2 (measured 2026-10-19, U1 -- docs/compose/spec/sealed-window-u1-measured-20261019.md):
// a key-less boot (privacy vault, S2b sealed window) leaves Core READY with no store, so
// every store-backed command answers `unavailable` and the window used to render as an
// application-level red banner -- "Error: 该能力当前不可用（技术原因：conversation not
// initialized）" -- with the landing page saying nothing about the vault. The window is not
// a failure: the data is still there, it is waiting for the password. So the unlock screen
// is a FIRST-CLASS surface of this view, and the condition is Core's own report
// (`startup_blocked`), never a guessed error code.
//
// It must be split off the top level rather than v-if'd inside .app-content: the caption
// under the field has to name the reason Core gave ("vault-locked" means a password opens
// it), and every other top-level node stays untouched so the panels that already exist
// keep their own error bindings.
const unlockPassword = ref("");
const unlockBusy = ref(false);
const unlockError = ref("");
const unlockReasonText = computed(() => {
  if (startupBlockReason.value === "vault-locked") return "保险库已锁定。输入保险库密码即可解锁，数据一直都在本机。";
  // An unknown reason is shown as "Core says it is blocked" rather than dressed up with a
  // sentence that claims to know why.
  return "核心启动时停下了，需要先解锁保险库才能继续。";
});
async function submitUnlock() {
  if (!unlockPassword.value || unlockBusy.value) return;
  unlockBusy.value = true;
  unlockError.value = "";
  try {
    await unlockVault(unlockPassword.value);
    unlockPassword.value = "";
  } catch (cause) {
    // Wrong credentials fail closed in Core; the vault file is untouched, so the screen
    // stays up and says so in place instead of dropping the user into a half-built app.
    unlockError.value = String(cause);
  } finally {
    unlockBusy.value = false;
  }
}
const settingsTab = ref("appearance");
const settingSections = [{ id: "appearance", label: "外观与主题" }, { id: "models", label: "模型与声音" }, { id: "privacy", label: "隐私与保险库" }, { id: "autonomy", label: "她的自主推进" }, { id: "system", label: "数据与工具" }];
function openAppearance() { navigate("settings"); settingsTab.value = "appearance"; }
// The system panel is shared by the memory view and the settings 数据与工具 tab and
// is kept mounted on purpose (v-show) so its diagnostics/backup/memory-search state
// survives a trip between the two. It used to mount at START-UP, though -- before
// either surface was ever opened -- which dragged its chunk (13 kB + 1 kB CSS) into
// the first load. Mounting on first show and keeping it afterwards preserves the
// state-preserving half and drops the start-up half.
const systemShown = computed(() => view.value === "memory" || (view.value === "settings" && settingsTab.value === "system"));
const systemMounted = ref(false);
watch(systemShown, (shown) => { if (shown) systemMounted.value = true; }, { immediate: true });
const title = computed(() => ({ chat: "和早空在一起", projects: "共同项目", copresence: "安静共处", initiatives: "主动提议", skills: "她会做的事", memory: "我们记得的事", channels: "相连的地方", settings: "偏好与设置" })[view.value]);
// QQ-style: while a reply is being produced, the line under the conversation name
// says so. One source of truth (the run id), one place it shows.
const responding = computed(() => !!activeRunId.value);
// Readings are read, not assumed (P-136). Before the first health read there is
// no answer yet -- saying 「未配置」 then is a guess, and the same guess was
// hardcoded for Omni below, where it stayed "未配置" even when Omni WAS
// configured. Both rows now say what health.providers actually reports.
const providerLabel = computed(() => {
  const active = profiles.value.find((p) => p.active)?.label;
  if (active) return active;
  const chat = health.value?.providers.chat;
  if (!chat) return "尚未读取";
  return chat.includes("disabled") ? "离线" : "未配置";
});
const omniLabel = computed(() => {
  const omni = health.value?.providers.omni;
  if (!omni) return "尚未读取";
  if (omni === "configured") return "已配置";
  if (omni === "needs_profile") return "已设 Key，未开启档位";
  if (omni.includes("disabled")) return "未配置";
  return omni;
});
const ttsLabel = computed(() => ttsState.value === "configured" ? "已启用 · 回复后自动朗读" : ttsState.value === "needs_profile" ? "已设 API Key，未开启语音档位" : "未启用");

function navigate(id: string) {
  view.value = id; if (id === "settings" && pendingApprovals.value.length) settingsTab.value = "system";
  // Coming back to the conversation: what she is busy with may have moved
  // (a step finished, a project advanced) while the user was elsewhere.
  if (id === "chat") void refreshHerFocus();
  // P-198: coming back to the conversation also refreshes the list of threads -- a new
  // one may have been started elsewhere (another window), and the select must show it.
  if (id === "chat" && authed.value) void refreshConversations();
  if (id === "settings" && authed.value) void request("model.profiles");
  if (id === "skills" && authed.value) void refreshSkills();
}
</script>

<template>
  <main class="sora-app">
    <AppNavigation :view="view" :pending-count="pendingApprovals.length" :connected="authed" @navigate="navigate" />
    <div class="app-content">
      <header class="app-header"><div class="header-title"><span class="header-brand">{{ title }}</span><span class="header-note">属于你们的日常</span></div><div class="header-actions"><button v-if="view === 'chat'" class="icon-button ghost focus-toggle" :aria-pressed="focusChat" :title="focusChat ? '显示陪伴场景' : '专心聊天'" :aria-label="focusChat ? '显示陪伴场景' : '专心聊天'" @click="focusChat = !focusChat"><component :is="focusChat ? PanelLeftOpen : PanelLeftClose" :size="18" /></button><button class="icon-button ghost" title="外观与主题" aria-label="外观与主题" @click="openAppearance"><Palette :size="18" /></button><button class="desktop-switch" title="到桌面陪伴" :disabled="!!needsWizard" @click="switchTo('float')"><Monitor :size="16" /><span>桌面陪伴</span><ArrowUpRight :size="14" /></button></div></header>
      <!-- W1: while the unlock screen is up it is the ONLY thing the user may act on, and
           the app-level banner must not be rendered at all. Measured 2026-10-19 (U1): the
           banner and the unlock screen describe the same window, and the banner called it
           a failure. `startupBlocked` is the gate, not the error. -->
      <div v-if="!startupBlocked && (error || bodyError)" class="connection-error" role="alert">{{ error || bodyError }}<button class="icon-button ghost" title="重试连接" aria-label="重试连接" @click="restart"><RotateCw :size="15" /></button></div>
<div
  v-if="webviewNotice && !webviewNoticeDismissed"
  class="webview-data-dir-notice"
  role="status"
  data-testid="webview-data-dir-notice"
>
  <span>{{ webviewNotice.sentence }}<span v-if="webviewNotice.detail" class="muted">（{{ webviewNotice.detail }}）</span></span>
  <button class="icon-button ghost" title="知道了" aria-label="知道了" @click="webviewNoticeDismissed = true">×</button>
</div>
      <div v-show="view === 'chat'" class="companion-view" :class="{ 'focus-chat': focusChat }">
        <PresenceScene v-show="!focusChat" :active="active" :visible="view === 'chat' && !focusChat" :state="presentation" :authed="authed" :responding="!!activeRunId" :voice-ready="voiceReady" :voice-muted="voiceMuted" @navigate="navigate" @appearance="openAppearance" @toggle-voice="setVoiceMuted(!voiceMuted)" />
        <section class="conversation-area" aria-label="对话">
          <div class="conversation-heading"><div><h2>聊聊吧</h2><!-- QQ-style: while she is typing, the line under the name says so (a grey
           line, not a bubble in the conversation). Idle keeps the old subtitle. -->
<span v-if="responding || awayLine" class="conversation-typing" data-testid="conversation-typing">{{ awayLine || typingLine || '早空正在输入…' }}</span><span v-else>此刻，和你</span></div><span class="connection-state" :data-state="authed ? 'authed' : 'offline'"><span class="status-dot" :class="{ online: authed }" />{{ connectionLabel }}</span></div>
          <!-- The surfaces that hang above the chat. They may not eat the
               chat's room: on a phone they pushed the composer down under the
               navigation, and a chat you cannot write in is not a chat. A
               bounded, scrollable strip keeps every one of them reachable. -->
          <input
            id="shared-things-toggle"
            class="shared-things-toggle"
            type="checkbox"
            aria-controls="shared-things"
          />
          <label class="shared-things-label" for="shared-things-toggle">你们的事（一起经历过的、一起定下的）</label>
          <div class="chat-cards" id="shared-things">
          <RecentActivityCard v-if="authed" :send="send" :authed="authed" :steps="recentSteps" />
          <CompanionLifeCard v-if="authed" :send="send" :authed="authed" :snapshot="lifeSnapshot" />
          <ReflectionReview v-if="authed" :candidates="reflectionCandidates" :promote="promoteReflection" :reject="rejectReflection" />
          <!-- P-33: what she is holding back, and what she chose to let out.
               Quiet when there is nothing: her private space is not a panel
               that waits for content. -->
          <InnerThoughtsCard v-if="authed" :thoughts="innerThoughts" :shared="sharedThoughts" :error="innerError" :share="shareThought" :hide="hideThought" :forget="forgetThought" :enabled="innerSpaceEnabled" :set-enabled="setInnerSpace" />
          <!-- The diary (audit G-09): one page per local day, written from
               what actually happened. Folded by default; the empty state is
               honest ("she has not written"), never a spinner. -->
          <DiaryCard
            v-if="authed"
            :send="send"
            :entries="diaryEntries"
            :today="diaryToday"
            :error="diaryError"
            :refresh="refreshDiary"
          />
          <!-- How she calls you, settable here (audit G-03's last piece). It is
               an entrance, not a second truth: chat corrections still win. -->
          <AddressCard v-if="authed" :send="send" :authed="authed" />
          <!-- Her own world, in one glance: the goals she wrote and the next
               step of her own project. Every word on it is hers. -->
          <HerFocusCard v-if="authed" :goals="herGoals" :next-steps="herNextSteps" :questions="herQuestions" :impulses="herImpulses" />
          <!-- The memes the person established (shared-culture §2). They are
               kept by Core; until she uses one too they are not yet "ours",
               and the card says so by saying "你记下的". -->
          <CultureMemesCard v-if="authed" :memes="cultureMemes" :retire="retireMeme" />
          <!-- The moments the person recorded as shared history (temporal-rituals
               §7). Core keeps them and she can reach them (P-68); the form here
               is how one gets recorded in the first place. -->
          <LandmarksCard v-if="authed" :landmarks="landmarks" :add="addLandmark" :remove="removeLandmark" :error="landmarkError" />
          <!-- The rituals you agreed on (temporal-rituals §8). She asks about
               them; here you can agree on one, say it happened, skip this one
               (skipping is not failing), or set it down. -->
          <RitualsCard
            v-if="authed"
            :rituals="rituals"
            :add="addRitual"
            :confirm="confirmRitual"
            :skip="skipRitual"
            :pause="pauseRitual"
            :update="updateRitual"
            :error="ritualError"
          />
          </div>
          <ChatPane :messages="messages" :authed="authed" :sending="sending" :active-run-id="activeRunId" :send-chat="sendChat" :cancel="cancel" :history="history" :recording="recording" :transcribing="transcribing" :start-talk="startTalk" :stop-talk-and-send="stopTalkAndSend"
        :omni-configured="omniConfigured" :omni-state="omniState" :omni-line="omniLine"
        :omni-error="omniError" :start-omni-call="startOmniCall"
        :interrupt-omni-call="interruptOmniCall" :end-omni-call="endOmniCall"
        :load-older="loadOlder" :history-exhausted="historyExhausted"
        :focus-id="focusMessageId" :clear-focus="clearFocusMessage"
        :start-new-conversation="startNewConversation"
        :conversation-id="conversationId" :conversations="conversations"
            :conversations-more="conversationsMore"
        :switch-conversation="switchConversation">
            <!-- Goals (11.5): her proposals and her reasons were invisible until this
                 card existed. It renders INSIDE the conversation log (see the slot
                 in ChatPane) so it cannot push the composer out of reach. -->
            <template #top>
              <GoalCard
                v-if="authed"
                :goals="goals"
                :proposals="goalProposals"
                :completed="goalsCompleted"
                :abandoned="goalsAbandoned"
                :explanation="goalExplanation"
                :explained="goalExplained"
                :busy="goalBusy"
                :error="goalError"
                :accept="acceptGoal"
                :explain="explainGoal"
                :create="createGoal"
                :complete="completeGoal"
                :pause="pauseGoal"
                :abandon="abandonGoal"
                :owner-filter="goalOwnerFilter"
                :set-owner-filter="setGoalOwnerFilter"
              />
            </template>
          </ChatPane>
          <div class="conversation-footer"><span>{{ onboarding?.nickname ? `${onboarding.nickname}与早空` : '你与早空' }}</span><span>{{ health?.providers.chat?.includes('disabled') ? '离线模式' : '本机保存' }}</span></div>
        </section>
      </div>
      <div v-show="view !== 'chat'" class="detail-scroll">
        <div class="detail-content">
          <ChannelsPanel v-if="view === 'channels'" :send="send" :authed="authed" :restart="restart" />
          <ProjectPanel v-if="view === 'projects'" :send="send" :authed="authed" :chat-configured="health?.providers.chat === 'configured'" :conversation-id="conversationId ?? ''" :agreements="agreements" :agreement-busy="agreementBusy" :agreement-error="agreementError" :add-agreement="addAgreement" :supersede-agreement="supersedeAgreement" />
          <CoPresencePanel v-if="view === 'copresence'" :send="send" :authed="authed" />
          <InitiativesPanel
            v-if="view === 'initiatives'"
            :authed="authed"
            :candidates="initiativeCandidates"
            :decided="initiativeDecided"
            :steps="recentSteps"
            :verdicts="initiativeVerdicts"
            :busy="initiativeBusy"
            :panel-error="initiativeError"
            :refresh="refreshInitiatives"
            :decide="decideInitiative"
          />
          <!-- Read on open rather than polling: skills change when a turn
               learns one, which is rare, and a stale list here would offer
               enable/delete for rows that no longer exist. -->
          <SkillsPanel
            v-if="view === 'skills'"
            :skills="skills"
            :error="skillsError"
            :set-enabled="setSkillEnabled"
            :remove="deleteSkill"
            :explain="explainSkill"
            :limits="skillLimits"
            :limit-error="skillLimitError"
            :read-competence="readSkillCompetence"
            :competences="skillCompetence"
            :competence-error="skillCompetenceError"
          />
          <template v-if="view === 'memory'"><span class="eyebrow">OUR MEMORIES</span><h1 class="detail-title">我们记得的事</h1></template>
          <template v-if="view === 'settings'">
            <span class="eyebrow">PREFERENCES</span><h1 class="detail-title">让相处更自在</h1><p class="detail-intro">外观、连接与数据，各自有个安放的地方。</p>
            <div class="settings-tabs" aria-label="设置分类"><button v-for="section in settingSections" :key="section.id" :aria-pressed="settingsTab === section.id" @click="settingsTab = section.id">{{ section.label }}<span v-if="section.id === 'system' && pendingApprovals.length" class="approval-indicator">{{ pendingApprovals.length }}</span></button></div>
            <AppearanceSettings v-if="settingsTab === 'appearance'" :send="send" :authed="authed" />
            <section v-show="settingsTab === 'models'" class="settings-section provider-section"><div class="section-heading"><h2>模型与声音</h2><button class="icon-button ghost" title="刷新服务状态" aria-label="刷新服务状态" :disabled="!authed" @click="request('model.profiles')"><RotateCw :size="16" /></button></div>
              <div class="preference-row"><span>对话</span><span class="muted">{{ providerLabel }}</span></div>
              <div v-for="profile in profiles" :key="String(profile.id)" class="preference-row"><span>{{ profile.label }}</span><span class="muted">{{ profile.active ? '当前' : profile.available ? '可用' : '未配置' }}</span></div>
              <div class="preference-row"><span>语音 / TTS</span><span class="muted">{{ ttsLabel }}</span></div>
              <div class="preference-row"><span>实时多模态 / Omni</span><span class="muted">{{ omniLabel }}</span></div>
              <p v-if="!voiceReady" class="voice-hint">语音也可直接在下方「自定义 Provider 配置」里填写，保存后自动重启生效；无需手动设环境变量。</p>
              <ProviderConfig :restart="restart" :visible="settingsTab === 'models'" />
            </section>
            <AudioSettings v-if="active && settingsTab === 'models'" />
            <VaultPanel v-if="authed && settingsTab === 'privacy'" :send="send" :authed="authed" />
            <p v-if="!authed && settingsTab === 'privacy'" class="muted">连接本机 Core 后可管理保险库。</p>
            <AutonomyPanel v-if="authed && settingsTab === 'autonomy'" :send="send" :authed="authed" />
            <p v-if="!authed && settingsTab === 'autonomy'" class="muted">连接本机 Core 后可管理她的自主推进。</p>
          </template>
          <!-- v-show needs an element root: on the multi-root SettingsPanel it
               warns at runtime and does not apply (ui.e2e treats that warning
               as a page error), so the directive lives on this wrapper. -->
          <div v-if="systemMounted" v-show="systemShown">
            <SettingsPanel :mode="view === 'memory' ? 'memory' : 'settings'" :send="send" :authed="authed" :pending-approvals="pendingApprovals" :last-tool-result="lastToolResult" :last-open-url="lastOpenUrl" :approve="approve" :reject="reject" :user-facts="userFacts" :forget-fact="forgetUserFact" :refresh-facts="refreshUserFacts" :load-around="loadAround" :jump-to-message="onJumpToMessage"
            :curiosities="curiosities" :curiosity-total="curiosityTotal"
            :curiosity-error="curiosityError" :refresh-curiosities="refreshCuriosities"
            :decide-curiosity="decideCuriosity"
            :curiosity-sweep-at="curiositySweepAt" :curiosity-sweep-added="curiositySweepAdded"
            :curiosity-decided="curiosityDecided" :curiosity-decided-total="curiosityDecidedTotal"
            :add-curiosity="addCuriosity" />
          </div>
          <section v-if="view === 'settings' && settingsTab === 'system'" class="settings-section"><div class="section-heading"><h2>本机连接</h2><button :disabled="!status" @click="restart"><RotateCw :size="15" />重新启动</button></div><p class="muted">{{ status?.ready?.version || '尚未启动' }} · {{ connectionLabel }}</p><p class="muted">{{ status?.ready?.data_dir }}</p><p v-if="status?.error" class="error">{{ status.error }}</p></section>
        </div>
      </div>
    </div>
    <OnboardingPanel v-if="needsWizard && onboarding" :onboarding="onboarding" :send="send" />
    <!-- W1: the exclusive unlock surface. Last child so it paints over the shell the way a
         modal does, and it never renders on a healthy start (the flag is absent/false
         there), so a normal launch only pays for one falsy comparison. -->
    <div v-if="startupBlocked" class="vault-unlock-screen" data-testid="vault-unlock-screen" role="dialog" aria-modal="true" aria-label="解锁保险库">
      <form class="vault-unlock-card" @submit.prevent="submitUnlock">
        <h1>早空的数据还在</h1>
        <p class="vault-unlock-lead">{{ unlockReasonText }}</p>
        <p class="vault-unlock-note">在解锁之前，对话与其他能力都会保持不可用。</p>
        <label class="vault-unlock-field">
          <span>保险库密码</span>
          <input v-model="unlockPassword" data-testid="vault-unlock-password" type="password" autocomplete="current-password" placeholder="输入保险库密码" :disabled="unlockBusy" />
        </label>
        <p v-if="unlockError" class="vault-unlock-error" role="alert">{{ unlockError }}</p>
        <button data-testid="vault-unlock-submit" type="submit" :disabled="unlockBusy || !unlockPassword"><LockOpen :size="15" />{{ unlockBusy ? "正在解锁…" : "解锁" }}</button>
      </form>
    </div>
  </main>
</template>


<style scoped>
.sora-app { height: 100dvh; min-height: 560px; display: grid; grid-template-columns: 184px minmax(0, 1fr); background: var(--page); }
.app-content { min-width: 0; min-height: 0; display: flex; flex-direction: column; }
.app-header { display: flex; justify-content: space-between; align-items: center; gap: 12px; min-height: 76px; padding: 14px 30px; border-bottom: 1px solid var(--line); background: var(--surface); }
.header-title { display: flex; align-items: baseline; gap: 16px; min-width: 0; }
.header-brand { font-size: 16px; font-weight: 600; white-space: nowrap; }
.header-note { color: var(--muted); font-size: 11px; }
.header-actions { display: flex; align-items: center; gap: 8px; }
.desktop-switch { background: var(--surface); font-size: 12px; border-radius: 9px; }
.companion-view { flex: 1; display: grid; grid-template-columns: minmax(280px, 39%) minmax(0, 1fr); min-height: 0; }
.companion-view.focus-chat { grid-template-columns: minmax(0, 1fr); }
.conversation-area { min-width: 0; min-height: 0; padding: 26px 30px 15px; display: grid; grid-template-rows: auto minmax(0, auto) minmax(220px, 1fr) auto; background: var(--surface); margin: 20px 20px 20px 0; border: 1px solid var(--line); border-radius: 20px; box-shadow: 0 8px 32px #28456c05; }
/* The cards above the chat may not take the chat's room. They keep their own
   height and scroll inside it; the chat pane takes what is left. */
.chat-cards { min-height: 0; overflow-y: auto; overscroll-behavior: contain; }
/* The disclosure that opens them on a phone. The checkbox itself is never
   seen; the label is the button. On a desktop the label is hidden and the
   cards are simply there. */
.shared-things-toggle { position: absolute; width: 1px; height: 1px; opacity: 0; pointer-events: none; }
.shared-things-label { display: none; }
/* The pane fills its row. A grid row is a definite size, so the pane's own
   children (the log and the composer) are laid out against it and the log
   shrinks instead of the composer falling out of the window. */
.conversation-area > .chat-pane { height: auto; min-height: 0; }
.focus-chat .conversation-area { max-width: 980px; width: calc(100% - 40px); margin: 20px auto; }
.conversation-heading { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex: none; padding-bottom: 17px; border-bottom: 1px solid var(--line); }
.conversation-heading h2 { font-size: 18px; font-weight: 600; margin: 0 0 7px; }
.conversation-heading div > span { font-size: 11px; color: var(--muted); }
.connection-state { display: inline-flex; gap: 6px; align-items: center; font-size: 11px; color: var(--muted); background: var(--surface-soft); padding: 6px 10px; border-radius: 20px; }
.conversation-footer { display: flex; justify-content: space-between; color: var(--muted); font-size: 10px; padding-top: 12px; flex: none; }
.detail-scroll { overflow: auto; flex: 1; min-height: 0; }
.detail-content { max-width: 900px; padding: 38px 40px 60px; margin: 0 auto; }
.detail-title { font-family: var(--font-display); font-size: 29px; font-weight: 500; margin: 10px 0 16px; }
.detail-intro { font-size: 13px; color: var(--muted); margin: 0 0 25px; }
.settings-tabs { display: flex; flex-wrap: wrap; gap: 6px; padding-bottom: 18px; border-bottom: 1px solid var(--line); }
.settings-tabs button { background: transparent; border-color: transparent; border-radius: 8px; font-size: 12px; }
.settings-tabs button[aria-pressed="true"] { color: var(--accent-strong); background: var(--accent-soft); border-color: var(--line); }
.approval-indicator { border-radius: 20px; background: var(--accent); color: white; padding: 1px 6px; }
.preference-row { display: flex; gap: 15px; justify-content: space-between; align-items: center; padding: 13px 0; font-size: 13px; border-top: 1px solid var(--line); }
.preference-row .muted { text-align: right; }
.voice-hint { margin: 4px 0 0; font-size: 12px; line-height: 1.7; }
.connection-error { padding: 7px 22px; background: #faf0f1; color: #9b515e; display: flex; justify-content: space-between; align-items: center; font-size: 12px; overflow-wrap: anywhere; }
/* P-07: a notice, not an error -- informational chrome for a deliberate trade. */
.webview-data-dir-notice { padding: 7px 22px; background: var(--accent-soft); color: var(--text); display: flex; justify-content: space-between; align-items: center; gap: 12px; font-size: 12px; line-height: 1.6; overflow-wrap: anywhere; }
.webview-data-dir-notice .muted { font-size: 11px; }
/* status.error carries the Core's OWN last output lines (see
   core_process::with_tail), so it is multi-line and contains long unbroken
   Windows paths. Without these two declarations the browser default
   white-space:normal collapses the newlines -- running the reason, the
   exception line and a path into one paragraph -- and the path overflows the
   box (measured: 594px of content in a 420px container). pre-wrap keeps the
   line structure the Core produced; anywhere is the same remedy the sibling
   .connection-error above already uses. */
.error { margin: 4px 0 0; font-size: 12px; line-height: 1.6; color: #9b515e; white-space: pre-wrap; overflow-wrap: anywhere; }
/* W1: the unlock screen covers the whole viewport rather than sitting inside the
   navigation grid -- while it is up there is nothing else to do in this window, and a
   screen that shared space with the (then useless) nav rail would read as a panel, not as
   the one thing standing between the user and their data. */
.vault-unlock-screen { position: fixed; inset: 0; z-index: 40; display: grid; place-items: center; padding: 24px; background: var(--page); }
.vault-unlock-card { width: min(420px, 100%); display: grid; gap: 10px; padding: 26px 28px; border: 1px solid var(--line); border-radius: 16px; background: var(--surface); box-shadow: 0 12px 40px #28456c12; }
.vault-unlock-card h1 { font-family: var(--font-display); font-size: 22px; font-weight: 500; margin: 0; }
.vault-unlock-lead { margin: 0; font-size: 13px; line-height: 1.7; }
.vault-unlock-note { margin: 0; font-size: 12px; line-height: 1.6; color: var(--muted); }
.vault-unlock-field { display: grid; gap: 6px; font-size: 12px; color: var(--muted); }
.vault-unlock-field input { border: 1px solid var(--line); border-radius: 8px; padding: 9px 11px; background: white; color: inherit; font: inherit; font-size: 13px; }
.vault-unlock-card button { display: inline-flex; align-items: center; justify-content: center; gap: 6px; border: 1px solid #a6c3b2; border-radius: 9px; padding: 10px 14px; background: #eaf3ed; color: #38634e; font-size: 13px; }
.vault-unlock-card button:disabled { opacity: .55; }
.vault-unlock-error { margin: 0; font-size: 12px; line-height: 1.6; color: #a2535f; overflow-wrap: anywhere; }
@media (max-width: 1080px) { .sora-app { grid-template-columns: 78px minmax(0, 1fr); } .conversation-area { padding: 22px 20px 14px; } .header-note { display: none; } }
@media (max-width: 700px) {
  .sora-app { height: auto; min-height: 100dvh; grid-template-columns: minmax(0, 1fr); padding-bottom: 78px; }
  .app-header { min-height: 64px; padding: 12px 16px; }
  .header-brand { font-size: 14px; }
  .header-actions { gap: 4px; }
  .desktop-switch { padding: 8px; }
  .desktop-switch > svg:last-child { display: none; }
  .companion-view { grid-template-columns: minmax(0, 1fr); }
  .conversation-area { height: max(420px, calc(100dvh - 360px)); min-height: 420px; margin: 0 12px 12px; padding: 20px 16px 12px; border-radius: 16px; position: relative; grid-template-rows: auto auto minmax(300px, 1fr) auto; }
  /* The chat is the point on a phone, so the surfaces above it get one tap
     away instead of taking its room. Open, they float over the chat rather
     than squeezing it -- and the composer stays where it was. */
  .shared-things-label { display: inline-flex; align-items: center; gap: 6px; margin: 0 0 8px; padding: 7px 11px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface-soft, #f7faf7); color: var(--muted); font-size: 12px; }
  .chat-cards { position: absolute; left: 12px; right: 12px; bottom: 44px; max-height: 56vh; overflow-y: auto; overscroll-behavior: contain; display: none; z-index: 6; padding: 8px; border: 1px solid var(--line); border-radius: 12px; background: var(--surface); box-shadow: 0 12px 40px #28456c1f; }
  .shared-things-toggle:checked ~ .chat-cards { display: block; }
  .focus-chat .conversation-area { width: calc(100% - 24px); height: calc(100dvh - 160px); margin: 12px; }
  .detail-content { padding: 28px 20px 38px; }
  .detail-scroll { overflow: visible; }
  .settings-tabs { gap: 2px; }
  .settings-tabs button { padding: 8px; font-size: 11px; }
}
</style>
