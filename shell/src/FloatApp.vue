<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { Grip, MessageCircle, Maximize2, Pin, PinOff, MousePointer2, Minus } from "@lucide/vue";
import AvatarStage from "./components/AvatarStage.vue";
import ChatPane from "./components/ChatPane.vue";
import { useCompanion, initiativeKindLabel } from "./composables/useCompanion";
import { useBodySurface } from "./composables/useBodySurface";
import { stopSpeaking } from "./audio/speak";

const { state, active, switchTo, clickThrough, pin, error: bodyError } = useBodySurface("float");
const { presentation, messages, authed, sending, activeRunId, sendChat, cancel, history, error, needsWizard,
  allowedInitiatives, typingLine, awayLine, readAsset } = useCompanion("float", { isVoiceOwner: () => active.value });
// 所有权交接的另一半（与 App.vue 同规）：失去所有权即停本地播放。
watch(active, (isActive) => {
  if (!isActive) stopSpeaking();
});
// P-133: the float window has no heading line, so her own status words
// ("wait, I am in the middle of something" / a slow pause) were invisible here
// -- the one surface where the person most needs to know she heard them.
const statusLine = computed(() => awayLine.value || typingLine.value || "");
const expanded = ref(false);
async function drag(event: PointerEvent) {
  if (event.button !== 0) return;
  try { await getCurrentWindow().startDragging(); } catch { /* Browser preview has no native drag. */ }
}
// B5: the push surface for her proactive candidates. Newest allowed candidate
// only; the decision happens in the main window's initiatives panel, so the
// bubble's one action is "open the main window". It yields while the user is
// talking (expanded pane, a reply streaming) — the design's 让出 is structural:
// while activeRunId is set the bubble is not in the DOM at all.
const bubble = computed(() => allowedInitiatives.value[0] ?? null);
const bubbleVisible = computed(() =>
  authed.value && !!bubble.value && !needsWizard.value && !expanded.value && !sending.value && !activeRunId.value);
</script>

<template>
  <main v-if="active" class="float-root">
    <div class="float-toolbar" aria-label="桌面控制">
      <button class="icon-button ghost drag-handle" title="移动早空" aria-label="移动早空" @pointerdown="drag"><Grip :size="17" /></button>
      <span class="float-name"><span class="status-dot" :class="{ online: authed }" />早空</span>
      <button class="icon-button ghost" :aria-pressed="expanded" title="聊一会儿" aria-label="聊一会儿" @click="expanded = !expanded"><MessageCircle :size="17" /></button>
      <button class="icon-button ghost" :title="state.always_on_top ? '取消置顶' : '置顶'" :aria-label="state.always_on_top ? '取消置顶' : '置顶'" :aria-pressed="state.always_on_top" @click="pin(!state.always_on_top)"><component :is="state.always_on_top ? Pin : PinOff" :size="16" /></button>
      <button class="icon-button ghost" title="鼠标穿透（托盘可恢复）" aria-label="鼠标穿透" @click="clickThrough(true)"><MousePointer2 :size="16" /></button>
      <button class="icon-button ghost" title="打开主窗" aria-label="打开主窗" @click="switchTo('main')"><Maximize2 :size="16" /></button>
      <button class="icon-button ghost" title="隐藏早空" aria-label="隐藏早空" @click="switchTo('hidden')"><Minus :size="17" /></button>
    </div>
    <div class="float-model"><AvatarStage :state="presentation" /></div>
    <button
      v-if="bubbleVisible && bubble"
      class="initiative-bubble"
      data-testid="initiative-bubble"
      :title="bubble.reason"
      @click="switchTo('main')"
    >
      <span class="bubble-kind">{{ initiativeKindLabel(bubble.kind) }}</span>
      <span class="bubble-reason">{{ bubble.reason }}</span>
    </button>
    <section v-if="expanded" class="float-conversation" aria-label="桌面对话"><ChatPane :messages="messages" :authed="authed && !needsWizard" :sending="sending" :active-run-id="activeRunId" :send-chat="sendChat" :cancel="cancel" :history="history" :status-line="statusLine" :read-asset="readAsset" :is-voice-owner="active" compact /></section>
    <button v-else-if="needsWizard" class="float-notice" @click="switchTo('main')">初次见面，去主窗吧</button>
    <p v-else-if="messages.length" class="speech-line" @click="expanded = true">{{ messages[messages.length - 1].content }}</p>
    <p v-if="error || bodyError" class="float-error" role="alert">{{ error || bodyError }}</p>
  </main>
</template>

<style scoped>
.float-root { position: relative; width: 100%; height: 100%; padding: 6px; }
.float-toolbar { position: relative; z-index: 5; display: flex; align-items: center; width: 100%; min-height: 38px; background: var(--overlay); border: 1px solid var(--line-soft); border-radius: 10px; box-shadow: var(--shadow-1); backdrop-filter: blur(10px); padding: 0 2px; }
.float-toolbar .icon-button { width: 30px; height: 32px; min-height: 32px; flex-shrink: 1; }
.float-name { display: inline-flex; align-items: center; gap: 5px; flex: 1; min-width: 36px; font-family: var(--font-display); font-size: 11px; letter-spacing: .5px; color: var(--ink); white-space: nowrap; }
.drag-handle { cursor: move; touch-action: none; }
.float-model { position: absolute; inset: 45px 0 20px; }
.float-conversation { position: absolute; z-index: 4; bottom: 10px; left: 10px; right: 10px; height: min(260px, 49%); background: var(--overlay); border: 1px solid var(--line-soft); border-radius: 12px; padding: 12px; box-shadow: var(--shadow-2); backdrop-filter: blur(10px); }
.initiative-bubble { position: absolute; z-index: 4; bottom: 92px; left: 12px; right: 12px; display: grid; gap: 2px; justify-items: start; text-align: left; background: var(--overlay); border: 1px solid var(--accent-line); border-radius: 12px; padding: 9px 12px; box-shadow: var(--shadow-2); backdrop-filter: blur(10px); cursor: pointer; animation: rise-in var(--dur-med) var(--ease-out) both; }
.bubble-kind { color: var(--accent-strong); font-size: 10px; text-transform: uppercase; letter-spacing: .08em; }
.bubble-reason { font-size: 12px; line-height: 1.6; overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow-wrap: anywhere; }
.speech-line { position: absolute; bottom: 12px; left: 18px; right: 18px; max-height: 65px; overflow: auto; margin: 0; padding: 10px 12px; font-size: 12px; line-height: 1.7; background: var(--overlay); border: 1px solid var(--line-soft); border-radius: 10px; box-shadow: var(--shadow-1); backdrop-filter: blur(10px); cursor: pointer; overflow-wrap: anywhere; }
.float-error { position: absolute; z-index: 6; top: 50px; left: 12px; right: 12px; padding: 10px; background: var(--danger-soft); border: 1px solid var(--danger-line); border-radius: 8px; color: var(--danger); font-size: 12px; overflow-wrap: anywhere; }
.float-notice { position: absolute; bottom: 18px; left: 20px; right: 20px; background: var(--surface-raised); border: 1px solid var(--line-soft); box-shadow: var(--shadow-1); }
</style>
