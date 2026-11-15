<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { Monitor, ArrowUpRight, RotateCw, Palette, PanelLeftClose, PanelLeftOpen, LockOpen, Cast, Settings2 } from "@lucide/vue";
import { toggleOverlayWindow } from "./stream/overlayWindow";
import { describeTechnicalFailure, errorSentence } from "./lib/userFacingError";
import { openAdminPage as openAdminPageInBrowser } from "./lib/systemBrowser";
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
import { stopSpeaking } from "./audio/speak";

const { active, error: bodyError, switchTo } = useBodySurface("main");

// 推流层：单独一扇窗，只有形象与透明底，直播软件抓它。
async function openStreamOverlay() {
  try {
    await toggleOverlayWindow();
  } catch (e) {
    error.value = describeTechnicalFailure("打开推流层失败", e);
  }
}
const { status, webviewNotice, health, onboarding, presentation, moodWeather, error, messages, activeRunId, sending,
  authed, needsWizard, connectionLabel,
  startupBlocked, startupBlockReason, unlockVault,
  voiceMuted, voiceReady, setVoiceMuted,
  recording, transcribing, startTalk, stopTalkAndSend, handsFree, setHandsFree, asrReady,
  recentSteps,
  recentStepsError,
  conversationId,
  reflectionCandidates, promoteReflection, rejectReflection,
  innerThoughts, sharedThoughts, innerError, shareThought, hideThought,
  innerSpaceEnabled, setInnerSpace, forgetThought, cultureMemes, memesError, retireMeme,
  landmarks, addLandmark, removeLandmark, landmarkError,
  rituals, ritualError, pausedRituals, addRitual, confirmRitual, skipRitual, pauseRitual, resumeRitual, updateRitual,
  herGoals, herNextSteps, herQuestions, herImpulses, herFocusError, refreshHerFocus,
  goals, goalProposals, goalsCompleted, goalsAbandoned, goalExplanation, goalExplained, goalBusy, goalError, acceptGoal, explainGoal, createGoal, completeGoal, pauseGoal, abandonGoal, goalOwnerFilter, setGoalOwnerFilter,
  lifeSnapshot,
  typingLine,
  awayLine,
  diaryEntries, diaryToday, diaryError, refreshDiary,
  send, sendChat, cancel, history, restart, onOmniEvent,
  loadOlder, historyExhausted,
  focusMessageId, clearFocusMessage, startNewConversation,
  conversations, conversationsMore, refreshConversations, switchConversation,
  readAsset,
} = useCompanion("main", { isVoiceOwner: () => active.value });
// 所有权交接的另一半：失去所有权时停掉本地播放。只解决「谁可以开始朗读」
// 会让旧所有者正在播的那段与新所有者的下一段叠在一起。有意边界：omni 通话
// （useOmniCall）不在此列——通话是用户手动发起的双向会话，切窗不断通话；
// useOmniCall 的 playCtx 与 getUserMedia 不归 stopSpeaking 管。
watch(active, (isActive) => {
  if (!isActive) stopSpeaking();
});
// P-162: the call lives beside the chat, not inside the store: it owns browser
// audio resources, and they must die with the component that opened them.
const {
  state: omniState,
  line: omniLine,
  error: omniError,
  start: startOmniCall,
  interrupt: interruptOmniCall,
  end: endOmniCall,
  // R2: the call must commit its confirmed exchanges into the conversation the
  // person is looking at, not into a fresh one per turn.
} = useOmniCall(send, onOmniEvent, () => conversationId.value);
const omniConfigured = computed(() => health.value?.providers.omni === "configured");
// P-07: a dismissible notice, not an error -- the app works, it just lost the old
// WebView2 profile (local state) because the default location was unwritable.
const webviewNoticeDismissed = ref(false);
const view = ref("chat");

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
    unlockError.value = errorSentence(cause);
  } finally {
    unlockBusy.value = false;
  }
}
const adminPort = computed(() => status.value?.ready?.port);
// 管理端是一张网页，由本机 Core 托管，在系统浏览器里打开。打开失败要说出原因：
// 桌面端依赖 opener 插件，插件拒绝时按钮不能看起来像没反应。
const adminOpenError = ref("");
async function openAdminPage(section?: string): Promise<void> {
  const port = adminPort.value;
  if (!port) return;
  try {
    await openAdminPageInBrowser(port, section);
    adminOpenError.value = "";
  } catch (e) {
    adminOpenError.value = describeTechnicalFailure("打开管理端失败", e);
  }
}
function openAdmin(): void {
  void openAdminPage();
}
function openAppearance(): void {
  void openAdminPage("appearance");
}
const title = "和早空在一起";
// QQ-style: while a reply is being produced, the line under the conversation name
// says so. One source of truth (the run id), one place it shows.
const responding = computed(() => !!activeRunId.value);

function navigate(id: string) {
  // 共处与记忆这两块面板都在管理端：在场页的两个入口把人送到对应分区，
  // 不再落进「收敛到相伴」而变成点了没反应的按钮。
  if (id === "copresence") {
    void openAdminPage("broadcast");
    return;
  }
  if (id === "memory") {
    void openAdminPage("memory");
    return;
  }
  view.value = "chat";
  void refreshHerFocus();
  if (authed.value) void refreshConversations();
}
</script>

<template>
  <main class="sora-app">
    <AppNavigation :view="view" :connected="authed" @navigate="navigate" @open-admin="openAdmin" />
    <div class="app-content">
      <header class="app-header"><div class="header-title"><span class="header-brand">{{ title }}</span><span class="header-note">属于你们的日常</span></div><div class="header-actions"><button v-if="view === 'chat'" class="icon-button ghost focus-toggle" :aria-pressed="focusChat" :title="focusChat ? '显示陪伴场景' : '专心聊天'" :aria-label="focusChat ? '显示陪伴场景' : '专心聊天'" @click="focusChat = !focusChat"><component :is="focusChat ? PanelLeftOpen : PanelLeftClose" :size="18" /></button><button class="icon-button ghost" title="外观与主题" aria-label="外观与主题" :disabled="!adminPort" @click="openAppearance"><Palette :size="18" /></button><button class="admin-button" data-admin="open-admin" :disabled="!adminPort" :title="adminPort ? '打开管理端' : '本机 Core 尚未就绪'" aria-label="打开管理端" @click="openAdmin"><Settings2 :size="16" /><span>管理</span></button><button class="icon-button ghost" title="打开推流层（只有形象，透明底）" aria-label="打开推流层" data-testid="open-stream-overlay" @click="openStreamOverlay"><Cast :size="18" /></button><button class="desktop-switch" title="到桌面陪伴" :disabled="!!needsWizard" @click="switchTo('float')"><Monitor :size="16" /><span>桌面陪伴</span><ArrowUpRight :size="14" /></button></div></header>
      <!-- W1: while the unlock screen is up it is the ONLY thing the user may act on, and
           the app-level banner must not be rendered at all. Measured 2026-10-19 (U1): the
           banner and the unlock screen describe the same window, and the banner called it
           a failure. `startupBlocked` is the gate, not the error. -->
      <div v-if="!startupBlocked && (error || bodyError)" class="connection-error" role="alert">{{ error || bodyError }}<button class="icon-button ghost" title="重试连接" aria-label="重试连接" @click="restart"><RotateCw :size="15" /></button></div>
      <!-- Core 启动失败时 core_status 带着多行原文；换行与长路径都要保留。 -->
      <p v-if="status?.error" class="error">{{ status.error }}</p>
      <p v-if="adminOpenError" class="error">{{ adminOpenError }}</p>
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
          <RecentActivityCard
        v-if="authed"
        :send="send"
        :authed="authed"
        :steps="recentSteps"
        :steps-error="recentStepsError"
      />
          <CompanionLifeCard v-if="authed" :send="send" :authed="authed" :snapshot="lifeSnapshot" :weather="moodWeather" />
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
          <HerFocusCard v-if="authed" :error="herFocusError" :goals="herGoals" :next-steps="herNextSteps" :questions="herQuestions" :impulses="herImpulses" />
          <!-- The memes the person established (shared-culture §2). They are
               kept by Core; until she uses one too they are not yet "ours",
               and the card says so by saying "你记下的". -->
          <CultureMemesCard v-if="authed" :memes="cultureMemes" :error="memesError" :retire="retireMeme" />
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
            :paused="pausedRituals"
            :add="addRitual"
            :confirm="confirmRitual"
            :skip="skipRitual"
            :pause="pauseRitual"
            :resume="resumeRitual"
            :update="updateRitual"
            :error="ritualError"
          />
          </div>
          <ChatPane :messages="messages" :authed="authed" :sending="sending" :active-run-id="activeRunId" :send-chat="sendChat" :cancel="cancel" :history="history" :recording="recording" :transcribing="transcribing" :start-talk="startTalk" :stop-talk-and-send="stopTalkAndSend"
        :omni-configured="omniConfigured" :omni-state="omniState" :omni-line="omniLine"
        :omni-error="omniError" :start-omni-call="startOmniCall"
        :interrupt-omni-call="interruptOmniCall" :end-omni-call="endOmniCall"
        :load-older="loadOlder" :history-exhausted="historyExhausted"
        :is-voice-owner="active" :hands-free="handsFree" :set-hands-free="setHandsFree" :asr-ready="asrReady"
        :focus-id="focusMessageId" :clear-focus="clearFocusMessage"
        :start-new-conversation="startNewConversation"
        :conversation-id="conversationId" :conversations="conversations"
            :conversations-more="conversationsMore"
        :switch-conversation="switchConversation" :read-asset="readAsset">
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
.sora-app { position: relative; height: 100dvh; min-height: 560px; display: grid; grid-template-columns: 184px minmax(0, 1fr); background: var(--page); overflow: hidden; }
/* 环境光：三层缓慢漂移的晨光，只画在主窗；浮窗与推流层保持透明 */
.sora-app::before { content: ""; position: absolute; inset: 0; z-index: 0; pointer-events: none; background: radial-gradient(560px 420px at 12% -6%, var(--aurora-a), transparent 68%), radial-gradient(640px 480px at 96% 4%, var(--aurora-b), transparent 70%), radial-gradient(520px 460px at 70% 108%, var(--aurora-c), transparent 72%); animation: ambient-drift 52s var(--ease-out) infinite alternate; }
/* 颗粒：极淡的一层纸面质感，浮在内容之上 */
.sora-app::after { content: ""; position: absolute; inset: 0; z-index: 3; pointer-events: none; opacity: var(--grain-opacity); background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='160' height='160'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='2' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E"); }
.app-content { position: relative; z-index: 1; min-width: 0; min-height: 0; display: flex; flex-direction: column; }
.app-header { display: flex; justify-content: space-between; align-items: center; gap: 12px; min-height: 76px; padding: 14px 30px; border-bottom: 1px solid var(--line-soft); background: linear-gradient(180deg, var(--surface-raised), var(--surface)); }
.header-title { display: flex; align-items: baseline; gap: 16px; min-width: 0; }
.header-brand { font-family: var(--font-display); font-size: 17px; font-weight: 600; letter-spacing: 1px; white-space: nowrap; }
.header-note { color: var(--muted); font-size: 11px; letter-spacing: .06em; }
.header-actions { display: flex; align-items: center; gap: 8px; }
.desktop-switch { background: var(--surface-raised); font-size: 12px; border-radius: 9px; }
.admin-button { background: var(--surface-raised); font-size: 12px; border-radius: 9px; }
.companion-view { flex: 1; display: grid; grid-template-columns: minmax(280px, 39%) minmax(0, 1fr); min-height: 0; }
.companion-view.focus-chat { grid-template-columns: minmax(0, 1fr); }
.conversation-area { min-width: 0; min-height: 0; padding: 26px 30px 15px; display: grid; grid-template-rows: auto minmax(0, auto) minmax(220px, 1fr) auto; background: var(--surface); margin: 20px 20px 20px 0; border: 1px solid var(--line-soft); border-radius: 20px; box-shadow: var(--shadow-2); }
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
.conversation-heading { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex: none; padding-bottom: 17px; border-bottom: 1px solid var(--line-soft); }
.conversation-heading h2 { font-family: var(--font-display); font-size: 19px; font-weight: 600; letter-spacing: .5px; margin: 0 0 7px; }
.conversation-heading div > span { font-size: 11px; color: var(--muted); }
/* 她正在输入：灰线旁一颗琥珀色的呼吸点 */
.conversation-heading .conversation-typing { display: inline-flex; align-items: center; gap: 6px; color: var(--amber-strong); }
.conversation-heading .conversation-typing::before { content: ""; width: 6px; height: 6px; border-radius: 50%; background: var(--amber); flex: none; animation: typing-breathe 1.5s ease-in-out infinite; }
@keyframes typing-breathe { 0%, 100% { opacity: .45; transform: scale(.85); } 50% { opacity: 1; transform: scale(1.1); } }
.connection-state { display: inline-flex; gap: 6px; align-items: center; font-size: 11px; color: var(--muted); background: var(--surface-soft); border: 1px solid var(--line-soft); padding: 6px 12px; border-radius: 20px; }
.connection-state[data-state="authed"] { color: var(--accent-strong); }
.conversation-footer { display: flex; justify-content: space-between; color: var(--muted); font-size: 10px; letter-spacing: .04em; padding-top: 12px; flex: none; }
.error { margin: 0; padding: 8px 22px; color: var(--danger); white-space: pre-wrap; overflow-wrap: anywhere; }
.connection-error { padding: 7px 22px; background: var(--danger-soft); color: var(--danger); border-bottom: 1px solid var(--danger-line); display: flex; justify-content: space-between; align-items: center; font-size: 12px; overflow-wrap: anywhere; }
/* P-07: a notice, not an error -- informational chrome for a deliberate trade. */
.webview-data-dir-notice { padding: 7px 22px; background: var(--info-soft); color: var(--ink); border-bottom: 1px solid var(--info-line); display: flex; justify-content: space-between; align-items: center; gap: 12px; font-size: 12px; line-height: 1.6; overflow-wrap: anywhere; }
.webview-data-dir-notice .muted { font-size: 11px; }
/* W1: the unlock screen covers the whole viewport rather than sitting inside the
   navigation grid -- while it is up there is nothing else to do in this window, and a
   screen that shared space with the (then useless) nav rail would read as a panel, not as
   the one thing standing between the user and their data. */
.vault-unlock-screen { position: fixed; inset: 0; z-index: 40; display: grid; place-items: center; padding: 24px; background: radial-gradient(560px 420px at 14% -8%, var(--aurora-a), transparent 68%), radial-gradient(640px 480px at 94% 6%, var(--aurora-b), transparent 70%), var(--page); }
.vault-unlock-card { width: min(420px, 100%); display: grid; gap: 10px; padding: 26px 28px; border: 1px solid var(--line-soft); border-radius: 20px; background: var(--surface-raised); box-shadow: var(--shadow-3); animation: rise-in var(--dur-slow) var(--ease-out) both; }
.vault-unlock-card h1 { font-family: var(--font-display); font-size: 23px; font-weight: 500; letter-spacing: 1px; margin: 0; }
.vault-unlock-lead { margin: 0; font-size: 13px; line-height: 1.7; }
.vault-unlock-note { margin: 0; font-size: 12px; line-height: 1.6; color: var(--muted); }
.vault-unlock-field { display: grid; gap: 6px; font-size: 12px; color: var(--muted); }
.vault-unlock-field input { border: 1px solid var(--line); border-radius: 8px; padding: 9px 11px; background: var(--surface-raised); color: inherit; font: inherit; font-size: 13px; }
.vault-unlock-card button { display: inline-flex; align-items: center; justify-content: center; gap: 6px; border: 1px solid var(--accent-strong); border-radius: 9px; padding: 10px 14px; background: linear-gradient(140deg, var(--accent), var(--accent-strong)); color: #fff; font-size: 13px; box-shadow: 0 2px 10px var(--accent-glow); }
.vault-unlock-card button:disabled { opacity: .55; }
.vault-unlock-error { margin: 0; font-size: 12px; line-height: 1.6; color: var(--danger); overflow-wrap: anywhere; }
@media (max-width: 1080px) { .sora-app { grid-template-columns: 78px minmax(0, 1fr); } .conversation-area { padding: 22px 20px 14px; } .header-note { display: none; } }
@media (max-width: 700px) {
  .sora-app { height: auto; min-height: 100dvh; grid-template-columns: minmax(0, 1fr); padding-bottom: 78px; }
  .app-header { min-height: 64px; padding: 12px 16px; }
  .header-brand { font-size: 15px; }
  .header-actions { gap: 4px; }
  .desktop-switch { padding: 8px; }
  .desktop-switch > svg:last-child { display: none; }
  .companion-view { grid-template-columns: minmax(0, 1fr); }
  .conversation-area { height: max(420px, calc(100dvh - 360px)); min-height: 420px; margin: 0 12px 12px; padding: 20px 16px 12px; border-radius: 16px; position: relative; grid-template-rows: auto auto minmax(300px, 1fr) auto; }
  /* The chat is the point on a phone, so the surfaces above it get one tap
     away instead of taking its room. Open, they float over the chat rather
     than squeezing it -- and the composer stays where it was. */
  .shared-things-label { display: inline-flex; align-items: center; gap: 6px; margin: 0 0 8px; padding: 7px 11px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface-soft, #f7faf7); color: var(--muted); font-size: 12px; }
  .chat-cards { position: absolute; left: 12px; right: 12px; bottom: 44px; max-height: 56vh; overflow-y: auto; overscroll-behavior: contain; display: none; z-index: 6; padding: 8px; border: 1px solid var(--line-soft); border-radius: 12px; background: var(--surface-raised); box-shadow: var(--shadow-3); }
  .shared-things-toggle:checked ~ .chat-cards { display: block; }
  .focus-chat .conversation-area { width: calc(100% - 24px); height: calc(100dvh - 160px); margin: 12px; }
}
</style>
