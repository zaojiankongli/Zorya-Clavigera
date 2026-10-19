<script setup lang="ts">
import { computed, nextTick, ref, useId, watch } from "vue";
import { ArrowUp, Mic, RotateCcw, Square } from "@lucide/vue";
import { useAppearance } from "../composables/useAppearance";
import type { ChatMessage } from "../composables/useCompanion";
const props = defineProps<{
  messages: ChatMessage[]; authed: boolean; sending: boolean; activeRunId: string | null;
  sendChat: (text: string) => Promise<boolean>; cancel: () => unknown; history: () => unknown;
  compact?: boolean;
  recording?: boolean; transcribing?: boolean;
  startTalk?: () => Promise<boolean>; stopTalkAndSend?: () => Promise<boolean>;
}>();
const { theme } = useAppearance();
const text = ref("");
const input = ref<HTMLTextAreaElement | null>(null);
const composerHintId = useId();
const starters = ["聊聊今天发生的小事", "帮我梳理一下思路", "一起安排接下来的计划"];
async function chooseStarter(starter: string) {
  // Even whitespace can be an intentional draft; never replace existing input.
  if (!text.value.length) text.value = starter;
  await nextTick();
  input.value?.focus();
}
const log = ref<HTMLElement | null>(null);
const follow = ref(true);
// QQ-style bubble (2026-10-19, the user's own request: 「学习qq那种的」).
// QQ does not put a loading placeholder bubble in the conversation: the message
// appears when it is finished, and the only hint while waiting is a small line
// next to the input box. So an assistant row that is still streaming is NOT
// rendered at all -- its text keeps accumulating in the store and shows up in one
// piece when the run ends.
const visibleMessages = computed(() =>
  props.messages.filter((m) => !(m.role === "assistant" && m.status === "streaming")),
);
// The waiting hint. Derived from the messages themselves (an assistant row that is
// still streaming exists but is not rendered), so no new prop and no second source
// of truth.
const responding = computed(() =>
  props.messages.some((m) => m.role === "assistant" && m.status === "streaming"),
);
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
// The old key rebuilt the FULL text of every message on every streaming token --
// a 50-message conversation copies ~100 kB of string per delta just to decide
// whether to re-pin the scroll. Only the tail can move while a reply streams, so
// the key names the tail (plus the length, which is what a history reload or a
// deleted message changes). A change confined to a non-tail message with an
// unchanged length does not move the bottom of the log, which is the one case
// this deliberately does not react to.
const logKey = computed(() => {
  const last = props.messages[props.messages.length - 1];
  return `${props.messages.length}|${last?.id ?? ""}|${last?.content ?? ""}|${last?.status ?? ""}`;
});
watch(logKey, async () => {
  await nextTick();
  if (follow.value && log.value) log.value.scrollTop = log.value.scrollHeight;
}, { immediate: true });
// Click to start recording; click again to stop, transcribe, and send.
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
      <div v-if="!visibleMessages.length" class="chat-empty">
        <template v-if="!compact">
          <img v-if="theme === 'anna'" class="empty-badge" src="/themes/anna/sakura-parasol.svg" alt="" width="64" height="64" />
          <span v-else class="empty-monogram" aria-hidden="true">早</span>
          <span class="tiny-label">SORA · 早空</span>
          <h2>和早空，从一句话开始</h2>
          <p>分享一件小事，或慢慢整理你的想法。</p>
          <div class="chat-starters" role="group" aria-label="建议开场，点击填入输入框，不会发送">
            <button v-for="starter in starters" :key="starter" type="button" class="starter-button" @click="chooseStarter(starter)">{{ starter }}</button>
          </div>
          <span class="starter-hint">点选仅填入输入框，已有草稿会保留</span>
        </template>
        <p v-else class="compact-greeting">想和早空说些什么？</p>
      </div>
      <article v-for="message in visibleMessages" :key="message.id" class="chat-row" :class="message.role">
        <span class="chat-role">{{ message.role === 'user' ? '你' : '早空' }}</span>
        <!-- No body without content: an empty bubble IS the "loading bubble" the
             user asked to get rid of, and for a failed run the sentence below is
             the whole message. -->
        <div v-if="message.content" class="chat-body">{{ message.content }}</div>
        <!-- Measured 2026-10-19: Core persists a failed run's assistant row EMPTY, so
             an empty bubble plus a small「未完成」read as "the app ignored me". A run
             error now carries a sentence (RUN_ERROR_TEXT in lib/coreErrorText.ts). -->
        <p v-if="message.errorText" class="chat-error" data-testid="chat-run-error" role="status">{{ message.errorText }}</p>
        <!-- 状态只属于她自己那侧：你发出去的消息就像正常聊天一样，等她回就是等她回。 -->
        <!-- When a run failed we already render the reason above; 「未完成」on top of it
             would be a second, vaguer sentence for the same event. -->
        <span v-if="message.role === 'assistant' && message.status !== 'complete' && !message.errorText" class="chat-st">{{ message.status === 'cancelled' ? '已停止' : '未完成' }}</span>
      </article>
    </div>
    <form class="composer" @submit.prevent="submit">
      <textarea ref="input" v-model="text" :aria-describedby="composerHintId" class="composer-input" aria-label="发送给早空" placeholder="想和早空说些什么？" rows="2" maxlength="12000" @keydown="keydown" />
      <div class="composer-actions">
        <button class="icon-button ghost" type="button" title="刷新对话" aria-label="刷新对话" :disabled="!authed" @click="history"><RotateCcw :size="17" /></button>
        <button
          v-if="startTalk"
          type="button"
          class="icon-button talk-button"
          :class="{ recording }"
          data-testid="talk-button"
          :title="recording ? '结束录音，点击发送' : '点击开始录音'"
          :aria-pressed="Boolean(recording)"
          :aria-label="recording ? '结束录音并发送' : '开始录音'"
          :disabled="!authed || sending || transcribing"
          @click="toggleTalk"
        ><Mic :size="17" /><span v-if="recording" class="talk-dot" /></button>
        <span v-if="transcribing" class="composer-status">正在识别…</span>
        <span v-else-if="!authed" class="composer-status">等待连接</span>
        <!-- The QQ-style waiting hint: no bubble in the conversation, just this. -->
        <span v-else-if="responding" class="composer-status" data-testid="typing-hint">早空正在输入…</span>
        <button v-if="activeRunId" class="icon-button stop" type="button" title="停止回应" aria-label="停止回应" @click="cancel"><Square :size="16" /></button>
        <button v-else type="submit" class="icon-button primary send-button" title="发送" aria-label="发送" :disabled="!authed || sending || !text.trim()"><ArrowUp :size="20" /></button>
      </div>
      <p :id="composerHintId" class="composer-hint"><img v-if="theme === 'anna' && !compact" class="composer-signature" src="/themes/anna/iridescent-bow.svg" alt="" width="16" height="16" /><kbd>Enter</kbd> 发送<span aria-hidden="true"> · </span><kbd>Shift + Enter</kbd> 换行</p>
    </form>
  </div>
</template>
<style scoped>
.chat-pane { display: flex; flex-direction: column; gap: 12px; min-width: 0; min-height: 0; height: 100%; color: var(--ink); }
.chat-log { flex: 1; min-height: 0; overflow: auto; padding: 24px 8px 8px; overscroll-behavior: contain; scrollbar-gutter: stable; }
.chat-empty { display: flex; flex-direction: column; align-items: center; padding: 32px 12px 24px; text-align: center; }
.empty-badge, .empty-monogram { flex: none; width: 64px; height: 64px; margin-bottom: 16px; border: 1px solid var(--line); border-radius: 20px; background: var(--surface-soft); color: var(--accent); }
.empty-badge { object-fit: contain; padding: 8px; }
.empty-monogram { display: grid; place-items: center; font-size: 24px; }
.tiny-label { color: var(--accent); font-size: 10px; font-weight: 600; letter-spacing: .16em; }
.chat-empty h2 { margin: 12px 0 8px; font-size: clamp(18px, 2.5vw, 23px); font-weight: 600; line-height: 1.5; }
.chat-empty p { margin: 0; color: var(--muted); font-size: 13px; line-height: 1.8; }
.chat-starters { display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; margin-top: 24px; max-width: 100%; }
.starter-button { max-width: 100%; min-height: 36px; padding: 8px 12px; border: 1px solid var(--line); border-radius: 12px; background: var(--surface); color: var(--ink); font-size: 12px; line-height: 1.6; white-space: normal; overflow-wrap: anywhere; transition: border-color .15s ease, background-color .15s ease; }
.starter-button:hover { border-color: var(--accent); background: var(--accent-soft); }
.starter-hint { margin-top: 12px; color: var(--muted); font-size: 11px; line-height: 1.6; }
.chat-row { margin: 0 0 22px; max-width: 90%; width: fit-content; min-width: 64px; }
.chat-role { display: block; margin: 0 4px 7px; color: var(--muted); font-size: 11px; }
.chat-body { padding: 12px 16px; border: 1px solid var(--line); border-radius: 4px 16px 16px; background: var(--surface); font-size: 14px; line-height: 1.85; white-space: pre-wrap; overflow-wrap: anywhere; }
.user { margin-left: auto; }
.user .chat-role { text-align: right; }
.user .chat-body { border-color: transparent; border-radius: 16px 4px 16px 16px; background: var(--accent-soft); }
.chat-st { display: block; color: var(--muted); font-size: 11px; margin: 6px 4px 0; }
.chat-error { margin: 8px 4px 0; color: #b3261e; font-size: 12px; line-height: 1.6; }
.composer { flex: none; border: 1px solid var(--line); border-radius: 16px; background: var(--surface); padding: 12px 14px 10px; transition: border-color .15s ease, box-shadow .15s ease; }
.composer:focus-within { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
.composer-input { display: block; width: 100%; resize: none; box-sizing: border-box; border: 0; outline: 0; padding: 2px 0; min-height: 56px; max-height: 150px; background: transparent; color: var(--ink); font: inherit; font-size: 14px; line-height: 1.7; }
.composer-input::placeholder { color: var(--muted); opacity: 1; }
.composer-actions { display: flex; align-items: center; padding-top: 8px; gap: 8px; }
.composer-actions .icon-button { flex: none; border-radius: 10px; }
.composer-actions .icon-button:not(.primary) { background: var(--surface-soft); border-color: transparent; color: var(--accent); }
.composer-actions .icon-button:not(.primary):hover:not(:disabled) { background: var(--accent-soft); }
.composer-actions .send-button { background: var(--accent); border-color: var(--accent); color: var(--surface); }
.composer-actions .send-button:hover:not(:disabled) { background: var(--accent-strong); border-color: var(--accent-strong); }
.starter-button:focus-visible, .composer-actions .icon-button:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; }
.send-button, .stop { margin-left: auto; }
.composer-status { min-width: 0; color: var(--muted); font-size: 11px; overflow-wrap: anywhere; }
.composer-hint { margin: 8px 0 0; color: var(--muted); font-size: 10px; line-height: 1.5; text-align: right; }
.composer-hint kbd { font: inherit; }
.composer-signature { display: inline-block; width: 16px; height: 16px; object-fit: contain; vertical-align: middle; margin-right: 6px; }
.composer-actions .talk-button.recording { color: var(--accent-strong); background: var(--accent-soft); }
.talk-button { position: relative; }
.talk-dot { position: absolute; top: 6px; right: 6px; width: 7px; height: 7px; border-radius: 50%; background: currentColor; animation: talk-pulse 1.1s ease-in-out infinite; }
@keyframes talk-pulse { 0%, 100% { opacity: 1; } 50% { opacity: .25; } }
.compact { gap: 6px; }
.compact .chat-log { padding: 10px 2px; }
.compact .chat-row { margin-bottom: 12px; max-width: 94%; }
.compact .chat-role { display: none; }
.compact .chat-body { padding: 8px 10px; font-size: 12px; line-height: 1.6; border-radius: 10px; }
.compact .composer { padding: 8px; border-radius: 12px; }
.compact .composer-input { font-size: 12px; min-height: 36px; }
.compact .composer-actions { gap: 6px; padding-top: 4px; }
.compact .chat-empty { padding: 8px; }
.compact .compact-greeting { font-size: 12px; }
.compact .composer-hint { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
@media (max-width: 700px) {
  .chat-empty { padding: 8px 4px 12px; }
  .empty-badge, .empty-monogram { display: none; }
  .chat-empty h2 { font-size: 18px; margin-top: 8px; }
  .chat-empty p { font-size: 12px; }
  .chat-starters { margin-top: 10px; gap: 6px; flex-wrap: nowrap; justify-content: flex-start; overflow-x: auto; width: 100%; padding-bottom: 4px; }
  .starter-hint { display: none; }
  .starter-button { font-size: 11px; padding: 6px 10px; flex-shrink: 0; }
  /* The log must not be squeezed below the empty state's own height at this
     width. The four cards above it (conversation heading, 近况, 她的生活, the
     footer) take ~200px of a 484px card, and the composer another 124 -- so a
     bare `flex: 1` left the log ~108px while the starter block needs ~150px,
     putting the chips below the fold behind the composer (unreachable: the log
     is not scrolled and the chips are past its scrollHeight at rest). The floor
     shrinks the composer's share instead, and the composer has room to give
     (56px min-height input, grows on demand). 176px = the empty state's
     measured height + its padding. */
  .chat-log { min-height: 176px; }
  /* ...but that floor protects exactly ONE thing: the starter chips, which
     only exist while the log is empty. Once a conversation is on screen it is
     a 176px reservation that pins the composer to the log's end instead of
     the conversation card's bottom, so any growth above the pane (the 她的日常
     card gained 「她今天」 and seven exception buttons this round) is paid for
     by pushing the send button down -- measured at 390x844: send bottom =
     724 + card height, while the bottom nav starts at 783. Scoping the floor
     to the state it protects is what stops a card from being able to move the
     composer at all; engines without :has() keep the unconditional floor
     above, which is today's behaviour. */
  @supports selector(:has(*)) {
    .chat-log:not(:has(.chat-empty)) { min-height: 0; }
  }
  /* The keyboard-shortcut hint costs a full composer row (~26px) on a screen
     where the chat log is the thing being squeezed — the 近况 card (D2.2)
     already took ~50px above it. Keyboard hints are meaningless on touch. */
  .composer-hint { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
}
@media (prefers-reduced-motion: reduce) {
  .starter-button, .composer { transition: none; }
  .talk-dot { animation: none; }
}
</style>
