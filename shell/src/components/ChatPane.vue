<script setup lang="ts">
import { nextTick, ref, watch } from "vue";
import { ArrowUp, Mic, RotateCcw, Square } from "@lucide/vue";
import type { ChatMessage } from "../composables/useCompanion";
const props = defineProps<{
  messages: ChatMessage[]; authed: boolean; sending: boolean; activeRunId: string | null;
  sendChat: (text: string) => Promise<boolean>; cancel: () => unknown; history: () => unknown;
  compact?: boolean;
  recording?: boolean; transcribing?: boolean;
  startTalk?: () => Promise<boolean>; stopTalkAndSend?: () => Promise<boolean>;
}>();
const text = ref("");
const log = ref<HTMLElement | null>(null);
const follow = ref(true);
async function submit() {
  const value = text.value.trim();
  if (!value || props.sending || !props.authed) return;
  text.value = ""; follow.value = true;
  if (!await props.sendChat(value) && !text.value) text.value = value;
}
function keydown(event: KeyboardEvent) {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); void submit(); }
}
function onScroll() {
  if (log.value) follow.value = log.value.scrollHeight - log.value.scrollTop - log.value.clientHeight < 70;
}
watch(() => props.messages.map((m) => `${m.id}:${m.content}:${m.status}`).join("|"), async () => {
  await nextTick();
  if (follow.value && log.value) log.value.scrollTop = log.value.scrollHeight;
}, { immediate: true });
// Push-to-talk: click to start, click again to stop+transcribe+send.
const talkBusy = ref(false);
async function toggleTalk() {
  if (talkBusy.value) return;
  talkBusy.value = true;
  try {
    if (props.recording) await props.stopTalkAndSend?.();
    else await props.startTalk?.();
  } finally {
    talkBusy.value = false;
  }
}
</script>
<template>
  <div class="chat-pane" :class="{ compact }">
    <div class="chat-log" ref="log" role="log" aria-label="与早空的对话" aria-live="polite" @scroll="onScroll">
      <div v-if="!messages.length" class="chat-empty"><span class="tiny-label">早空</span><p>今天过得怎么样？</p></div>
      <article v-for="message in messages" :key="message.id" class="chat-row" :class="message.role">
        <span class="chat-role">{{ message.role === 'user' ? '你' : '早空' }}</span>
        <div class="chat-body">{{ message.content || (message.status === 'streaming' ? '…' : '') }}</div>
        <span v-if="message.status !== 'complete'" class="chat-st">{{ message.status === 'streaming' ? '正在回应' : message.status === 'cancelled' ? '已停止' : '未完成' }}</span>
      </article>
    </div>
    <form class="composer" @submit.prevent="submit">
      <textarea v-model="text" class="composer-input" aria-label="发送给早空" placeholder="想和早空说些什么？" rows="2" maxlength="12000" @keydown="keydown" />
      <div class="composer-actions">
        <button class="icon-button ghost" type="button" title="刷新对话" aria-label="刷新对话" :disabled="!authed" @click="history"><RotateCcw :size="17" /></button>
        <button
          v-if="startTalk"
          type="button"
          class="icon-button talk-button"
          :class="{ recording }"
          data-testid="talk-button"
          :title="recording ? '说完，点击发送' : '按住说话'"
          :aria-label="recording ? '结束录音并发送' : '开始录音'"
          :disabled="!authed || sending || transcribing"
          @click="toggleTalk"
        ><Mic :size="17" /><span v-if="recording" class="talk-dot" /></button>
        <span v-if="transcribing" class="composer-status">正在识别…</span>
        <span v-else-if="!authed" class="composer-status">等待连接</span>
        <button v-if="activeRunId" class="icon-button stop" type="button" title="停止回应" aria-label="停止回应" @click="cancel"><Square :size="16" /></button>
        <button v-else type="submit" class="icon-button primary send-button" title="发送" aria-label="发送" :disabled="!authed || sending || !text.trim()"><ArrowUp :size="20" /></button>
      </div>
    </form>
  </div>
</template>
<style scoped>
.chat-pane { display: flex; flex-direction: column; min-height: 0; height: 100%; }
.chat-log { flex: 1; overflow: auto; padding: 24px 4px 20px; overscroll-behavior: contain; }
.chat-empty { padding: 42px 12px; color: var(--ink); }
.chat-empty p { font-size: 21px; margin: 13px 0; }
.tiny-label { color: var(--accent); font-size: 12px; }
.chat-row { margin: 0 0 24px; max-width: 92%; width: fit-content; min-width: 64px; }
.chat-role { display: block; margin-bottom: 8px; color: var(--muted); font-size: 11px; }
.chat-body { font-size: 14px; line-height: 1.85; white-space: pre-wrap; overflow-wrap: anywhere; }
.user { margin-left: auto; }
.user .chat-role { text-align: right; }
.user .chat-body { background: #edf3ef; padding: 10px 15px; border-radius: 8px 2px 8px 8px; }
.chat-st { display: block; color: var(--muted); font-size: 11px; margin-top: 6px; }
.composer { flex: none; border: 1px solid var(--line); border-radius: 8px; background: #fff; padding: 12px; }
.composer:focus-within { border-color: #87a595; box-shadow: 0 0 0 2px #4f786414; }
textarea { display: block; width: 100%; resize: none; box-sizing: border-box; border: 0; outline: 0; padding: 0; min-height: 48px; max-height: 150px; line-height: 1.6; }
.composer-actions { display: flex; align-items: center; padding-top: 8px; gap: 8px; }
.send-button, .stop { margin-left: auto; }
.composer-status { color: var(--muted); font-size: 11px; }
.talk-button { position: relative; }
.talk-button.recording { color: var(--rose, #a2535f); }
.talk-dot { position: absolute; top: 6px; right: 6px; width: 7px; height: 7px; border-radius: 50%; background: var(--rose, #a2535f); animation: talk-pulse 1.1s ease-in-out infinite; }
@keyframes talk-pulse { 0%, 100% { opacity: 1; } 50% { opacity: .25; } }
.compact .chat-log { padding: 10px 2px; }
.compact .chat-row { margin-bottom: 12px; }
.compact .chat-role { display: none; }
.compact .chat-body { font-size: 12px; line-height: 1.6; }
.compact .composer { padding: 8px; }
.compact textarea { font-size: 12px; min-height: 36px; }
.compact .chat-empty { padding: 8px; }
.compact .chat-empty p { font-size: 14px; }
</style>
