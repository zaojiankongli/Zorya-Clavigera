<script setup lang="ts">
import { ref } from "vue";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { Grip, MessageCircle, Maximize2, Pin, PinOff, MousePointer2, Minus } from "@lucide/vue";
import AvatarStage from "./components/AvatarStage.vue";
import ChatPane from "./components/ChatPane.vue";
import { useCompanion } from "./composables/useCompanion";
import { useBodySurface } from "./composables/useBodySurface";

const { presentation, messages, authed, sending, activeRunId, sendChat, cancel, history, error, needsWizard } = useCompanion();
const { state, active, switchTo, clickThrough, pin, error: bodyError } = useBodySurface("float");
const expanded = ref(false);
async function drag(event: PointerEvent) {
  if (event.button !== 0) return;
  try { await getCurrentWindow().startDragging(); } catch { /* Browser preview has no native drag. */ }
}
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
    <section v-if="expanded" class="float-conversation" aria-label="桌面对话"><ChatPane :messages="messages" :authed="authed && !needsWizard" :sending="sending" :active-run-id="activeRunId" :send-chat="sendChat" :cancel="cancel" :history="history" compact /></section>
    <button v-else-if="needsWizard" class="float-notice" @click="switchTo('main')">初次见面，去主窗吧</button>
    <p v-else-if="messages.length" class="speech-line" @click="expanded = true">{{ messages[messages.length - 1].content }}</p>
    <p v-if="error || bodyError" class="float-error" role="alert">{{ error || bodyError }}</p>
  </main>
</template>

<style>
html, body, #app { margin: 0; width: 100%; height: 100%; background: transparent !important; overflow: hidden; }
.float-root { position: relative; width: 100%; height: 100%; padding: 6px; }
.float-toolbar { position: relative; z-index: 5; display: flex; align-items: center; width: 100%; min-height: 38px; background: #ffffffeb; border: 1px solid #e4ebe5; border-radius: 7px; box-shadow: 0 3px 16px #233b2610; padding: 0 2px; }
.float-toolbar .icon-button { width: 30px; height: 32px; min-height: 32px; flex-shrink: 1; }
.float-name { display: inline-flex; align-items: center; gap: 5px; flex: 1; min-width: 36px; font-size: 11px; white-space: nowrap; }
.drag-handle { cursor: move; touch-action: none; }
.float-model { position: absolute; inset: 45px 0 20px; }
.float-conversation { position: absolute; z-index: 4; bottom: 10px; left: 10px; right: 10px; height: min(260px, 49%); background: #ffffffed; border: 1px solid #dfe7e1; border-radius: 8px; padding: 12px; box-shadow: 0 6px 25px #25342b18; backdrop-filter: blur(8px); }
.speech-line { position: absolute; bottom: 12px; left: 18px; right: 18px; max-height: 65px; overflow: auto; margin: 0; padding: 10px 12px; font-size: 12px; line-height: 1.7; background: #fffffff0; border: 1px solid #e4ebe5; border-radius: 7px; cursor: pointer; overflow-wrap: anywhere; }
.float-error { position: absolute; z-index: 6; top: 50px; left: 12px; right: 12px; padding: 10px; background: #fff2f4f5; border-radius: 6px; color: #aa5260; font-size: 12px; overflow-wrap: anywhere; }
.float-notice { position: absolute; bottom: 18px; left: 20px; right: 20px; background: #fff; }
</style>
