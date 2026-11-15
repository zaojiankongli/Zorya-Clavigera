<script setup lang="ts">
import { computed, nextTick, ref, useId, useTemplateRef, watch , shallowRef } from "vue";
import { ArrowUp, Mic, RotateCcw, Square, User } from "@lucide/vue";
import { useAppearance } from "../composables/useAppearance";
import type { ChatMessage } from "../composables/useCompanion";
const props = defineProps<{
  messages: ChatMessage[]; authed: boolean; sending: boolean; activeRunId: string | null;
  sendChat: (text: string) => Promise<boolean>; cancel: () => unknown; history: () => unknown;
  // P-193: 「看更早的」. Shown only while Core may still have rows behind the oldest
  // one the panel holds; the flag comes from what Core actually returned.
  loadOlder?: () => Promise<void>;
  historyExhausted?: boolean;
  // P-196: the message to scroll to and mark (a search hit the person jumped to).
  focusId?: string | null;
  clearFocus?: () => void;
  // P-197: begin a new conversation.
  startNewConversation?: () => Promise<void>;
  // P-198: go back to an existing one.
  conversationId?: string | null;
  conversations?: { id: string; title: string; updated_at: string }[];
  switchConversation?: (id: string) => Promise<void>;
  // P-233: whether the picker is showing every thread or only the newest slice.
  conversationsMore?: boolean;
  compact?: boolean;
  recording?: boolean; transcribing?: boolean;
  startTalk?: (providedStream?: MediaStream) => Promise<boolean>; stopTalkAndSend?: () => Promise<boolean>;
  // R2b：免按键。停口就自动发送；开关状态存在壳本地，麦克风长开由用户显式打开。
  handsFree?: boolean; setHandsFree?: (on: boolean) => Promise<void>;
  // Her own status words when there is no run to show them in (P-133): the
  // float window has no heading, so 「她在忙 / 等下回你」 would otherwise be
  // invisible there. Empty/undefined means "say nothing".
  statusLine?: string;
  // P-162: the realtime call. 「有入口」≠「能用」: with no voice model configured the
  // button is disabled and says what is missing, instead of opening a session Core
  // will refuse. The refusal sentence would come from Core anyway; showing the
  // missing piece BEFORE the click is the layer that can say it best.
  omniConfigured?: boolean;
  omniState?: "idle" | "starting" | "active" | "closing";
  omniLine?: string;
  omniError?: string;
  startOmniCall?: () => Promise<void>;
  interruptOmniCall?: () => Promise<void>;
  endOmniCall?: () => Promise<void>;
  // 对象仓读口（asset.get）：气泡上有语音/图片引用时，这条按钮把它取回来播放。
  // 没有它，历史里的一条语音只有引用、永远打不开。
  readAsset?: (objectKey: string) => Promise<{ data: string; mediaType: string }>;
  // 语音播放所有权（R2）：两扇窗各有一份 ChatPane，各点一次就会各播一份。
  // 与自动朗读同一道门：只有当前 primary 窗口出声。
  isVoiceOwner?: boolean;
  // R2b：转写档位没配置时，录音与免按键都不能点。undefined 表示调用方没有声明
  // 这件事（浮窗），保持原有行为。
  asrReady?: boolean;
}>();
// The goal card renders through this slot (see App.vue): it has to live INSIDE
// the log, or it steals the column's height and pushes the composer out of
// reach. Declared here so the contract is visible at the component that owns
// the markup, instead of being discoverable only by reading the caller.
defineSlots<{ top?: () => unknown }>();
const { theme } = useAppearance();
const text = ref("");
const input = useTemplateRef<HTMLTextAreaElement>("input");
const composerHintId = useId();
const starters = ["聊聊今天发生的小事", "帮我梳理一下思路", "一起安排接下来的计划"];
async function chooseStarter(starter: string) {
  // Even whitespace can be an intentional draft; never replace existing input.
  if (!text.value.length) text.value = starter;
  await nextTick();
  input.value?.focus();
}
const log = useTemplateRef<HTMLElement>("log");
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
// The starters stay until YOU have spoken. She may open the conversation
// herself (the persona ruler's 主动消息库 ✓ -- she greets you on the first
// launch ✓), and the openers are exactly what a FIRST conversation needs: with
// the greeting on screen the empty state is gone, and without the starters the
// first screen would be hers and nothing else.
const hasUserSpoken = computed(() =>
  props.messages.some((m) => m.role === "user"),
);
// QQ-style times: a real chat says WHEN. The stamp is Core's created_at for
// history rows and the arrival time for a message that just reached the window
// (within a second of Core creating it).
// The reason is visible under the bubble; the other three candidate elements
// ride the tooltip (P-125): one small sentence is worth showing, four labelled
// fields under every bubble would turn a chat into a panel.
function whyTitle(message: ChatMessage): string {
  const parts = [`她先开口：${message.initiative_reason ?? ""}`];
  if (message.initiative_wanted_outcome) {
    parts.push(`她想的是：${message.initiative_wanted_outcome}`);
  }
  // The readable form when Core has it (P-127). The raw id is deliberately NOT
  // the fallback: `相关事件：4f3a...` is a row key, not something a person can
  // read, and printing it would only look like an answer. A message written
  // before the text existed simply has no related-event line.
  if (message.initiative_relates_to_text) {
    parts.push(`相关事件：${message.initiative_relates_to_text}`);
  }
  const expires = expiryLabel(message.initiative_expires_at);
  if (expires) {
    parts.push(`这句话的有效期到：${expires}`);
  }
  return parts.join("\n");
}

/** An ISO expiry as local readable text; "" when it is absent or unparseable. */
function expiryLabel(iso?: string | null): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const now = new Date();
  const sameDay = date.toDateString() === now.toDateString();
  const time = date.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
  if (sameDay) return `今天 ${time}`;
  return date.toLocaleDateString("zh-CN", { month: "numeric", day: "numeric" }) + ` ${time}`;
}

function timeLabel(iso?: string): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
}
// 话语台账（0041）：只标出与打字不同的到达方式。text 是常态，返回空串。
function modalityLabel(message: ChatMessage): string {
  if (message.modality === "voice") return "语音";
  if (message.modality === "call") return "通话";
  if (message.modality === "image") return "图片";
  return "";
}
// 这条消息引用的第一段可以播放的资产（语音）。图片不在这里播。
function playableAsset(message: ChatMessage): { object_key?: string; media_type?: string } | null {
  const assets = message.media_assets ?? [];
  for (const asset of assets) {
    if (asset?.object_key && (asset.media_type ?? "").startsWith("audio/")) return asset;
  }
  return null;
}
const playingAsset = ref("");
// 播放与图片的失败提示都按 message.id 分维：提示渲染在每条消息自己的
// 气泡里，全局单例会让一条图/语音的失败在每条消息下面都喊一遍。
const playError = ref<Record<string, string>>({});
// 图片按需取回：一张图可能有几 MB，历史里每条都自动加载会把窗口拖垮。
// 点一次取一次，再点一次收起。进行中的请求也按 id 分维（单例会让先完成
// 的一条把另一条的按钮提前解锁）。
// shallowRef：值是几 MB 的 data URL，深度响应式代理只花内存不改行为——
// 这里的更新全部是整体替换。
const shownImage = shallowRef<Record<string, string>>({});
const imageBusy = ref<Record<string, boolean>>({});
const imageError = ref<Record<string, string>>({});
// 会话切换/历史重载后，旧消息的已展开图片（几 MB 的 data URL）没有存在
// 的理由：消息集合变化时把不再存在的键清掉，内存不随使用时长线性增长。
watch(
  () => new Set(props.messages.map((m) => m.id)),
  (ids) => {
    const drop = (record: Record<string, unknown>) => {
      const next: Record<string, unknown> = {};
      for (const [key, value] of Object.entries(record)) {
        if (ids.has(key)) next[key] = value;
      }
      return next;
    };
    shownImage.value = drop(shownImage.value) as Record<string, string>;
    imageError.value = drop(imageError.value) as Record<string, string>;
    playError.value = drop(playError.value) as Record<string, string>;
    imageBusy.value = drop(imageBusy.value) as Record<string, boolean>;
  },
);
function imageAsset(message: ChatMessage): { object_key?: string; media_type?: string } | null {
  const assets = message.media_assets ?? [];
  for (const asset of assets) {
    if (asset?.object_key && (asset.media_type ?? "").startsWith("image/")) return asset;
  }
  return null;
}
async function toggleImage(message: ChatMessage): Promise<void> {
  if (shownImage.value[message.id]) {
    const next = { ...shownImage.value };
    delete next[message.id];
    shownImage.value = next;
    return;
  }
  const asset = imageAsset(message);
  if (!asset?.object_key || !props.readAsset) return;
  if (imageBusy.value[message.id]) return;
  imageBusy.value = { ...imageBusy.value, [message.id]: true };
  const nextErrors = { ...imageError.value };
  delete nextErrors[message.id];
  imageError.value = nextErrors;
  try {
    const { data, mediaType } = await props.readAsset(asset.object_key);
    // 飞行期间会话可能已切换：只写仍然存在的消息，几 MB 的 data URL 不在
    // 旧会话里滞留到下一次消息集合变化。
    if (![...props.messages].some((m) => m.id === message.id)) return;
    // Core 在消息行没记录 media_type 时回落 octet-stream：那种 data URL
    // 浏览器渲染不出图，只会静默空白——按类型校验，非图片走失败提示。
    const effectiveType = mediaType.startsWith("image/") ? mediaType : asset.media_type;
    shownImage.value = {
      ...shownImage.value,
      [message.id]: `data:${effectiveType};base64,${data}`,
    };
  } catch {
    // 取不回来就说一句，按钮回到可点状态；不假装图片已经显示。
    imageError.value = { ...imageError.value, [message.id]: "这张图打不开了" };
  } finally {
    const nextBusy = { ...imageBusy.value };
    delete nextBusy[message.id];
    imageBusy.value = nextBusy;
    // 图片插在按钮下方：视图停在底部时它长在视口外。与 logKey 的滚动
    // 同一纪律——只有跟随模式才滚。
    await nextTick();
    if (follow.value && log.value) log.value.scrollTop = log.value.scrollHeight;
  }
}
async function playMessageAsset(message: ChatMessage): Promise<void> {
  const asset = playableAsset(message);
  if (!asset?.object_key || !props.readAsset) return;
  if (props.isVoiceOwner === false) {
    playError.value = { ...playError.value, [message.id]: "语音在另一个窗口播放" };
    return;
  }
  if (playingAsset.value) {
    // 单一播放是设计（barge-in 语义在 speak 层）：但静默无操作不可读，
    // 给一句按消息分维的提示。
    playError.value = { ...playError.value, [message.id]: "她正在读另一条" };
    return;
  }
  playingAsset.value = message.id;
  const nextErrors = { ...playError.value };
  delete nextErrors[message.id];
  playError.value = nextErrors;
  try {
    const { data, mediaType } = await props.readAsset(asset.object_key);
    const { playEncodedAudio } = await import("../audio/speak");
    // mime 归一与图片路径同规：octet-stream 回落时用消息行记录的类型，
    // 都没有才交给 speak 层的默认值。
    const effectiveType = mediaType.startsWith("audio/") ? mediaType : asset.media_type;
    try {
      await playEncodedAudio(data, effectiveType || "audio/wav", {
        // 解码/加载失败是异步的（media 元素 error，不经过上面的 catch）：
        // 不上报的话用户点播放后什么都不会发生。
        onError: () => {
          playError.value = { ...playError.value, [message.id]: "这条语音取回来了，但播放失败" };
        },
      });
    } catch {
      // 取回来了但放不出：与「取不回来」是两种失败，排查方向不同。
      playError.value = { ...playError.value, [message.id]: "这条语音取回来了，但播放失败" };
    }
  } catch {
    // 取不回来不静默：按钮回到可点状态，并给出与图文路径一致的提示。
    playError.value = { ...playError.value, [message.id]: "这条语音打不开了" };
  } finally {
    playingAsset.value = "";
  }
}
function dayKey(iso?: string): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.getFullYear() + "-" + (date.getMonth() + 1) + "-" + date.getDate();
}
function dayLabel(iso?: string): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const today = new Date();
  const startOfToday = new Date(today.getFullYear(), today.getMonth(), today.getDate()).getTime();
  const startOfThat = new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
  const days = Math.round((startOfToday - startOfThat) / 86400000);
  if (days === 0) return "今天";
  if (days === 1) return "昨天";
  return date.getMonth() + 1 + "月" + date.getDate() + "日";
}
// A date separator between messages, like a real chat: without it, "昨天那条"
// is a guess.
const displayRows = computed(() => {
  const rows: { message: (typeof props.messages)[number]; day: string }[] = [];
  let lastDay = "";
  // From visibleMessages, NOT from props.messages: the streaming rows are filtered
  // out there, and iterating the raw list would put the loading bubble back.
  for (const message of visibleMessages.value) {
    const day = dayKey(message.at);
    const label = day && day !== lastDay ? dayLabel(message.at) : "";
    if (day) lastDay = day;
    rows.push({ message, day: label });
  }
  return rows;
});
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
  await landOnFocus();
}, { immediate: true });

// P-196: a message the person jumped to is scrolled to and marked, once. Two things
// can arrive in either order -- the focus id and the rows that contain it (the view
// switch and the window load are separate steps), so the landing is attempted from
// both watchers. The mark is cleared ONLY once the row was actually found: clearing
// on a miss left the highlight nowhere and the jump silently did nothing.
async function landOnFocus(): Promise<void> {
  const id = props.focusId;
  if (!id) return;
  await nextTick();
  const row = log.value?.querySelector(`[data-message-id="${id}"]`);
  if (!row) return;
  row.scrollIntoView({ block: "center" });
  // Measured on the journey: clearing the mark immediately after scrolling removed the
  // class before the browser ever painted it, so the jump looked like a no-op. It is a
  // highlight to be SEEN, so it stays for a few seconds.
  window.setTimeout(() => props.clearFocus?.(), 4000);
}

watch(() => props.focusId, landOnFocus, { immediate: true });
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
        </template>
        <p v-else class="compact-greeting">想和早空说些什么？</p>
      </div>
      <!-- The starters are NOT part of the empty state: they stay until the
           person has spoken (see hasUserSpoken ✓). She may open the
           conversation herself ✓, and the openers are what a first
           conversation needs ✓. -->
      <div
        v-if="!compact && !hasUserSpoken"
        class="chat-starters"
        role="group"
        aria-label="建议开场，点击填入输入框，不会发送"
      >
        <button v-for="starter in starters" :key="starter" type="button" class="starter-button" @click="chooseStarter(starter)">{{ starter }}</button>
      </div>
      <span v-if="!compact && !hasUserSpoken" class="starter-hint">点选仅填入输入框，已有草稿会保留</span>
      <!-- QQ-style (2026-07-20, the user's own reference): no name label above
           every bubble. In a real chat you know who spoke from the side and the
           colour; a「你」/「早空」line above each row makes it a table, not a chat. -->
      <!-- The goal card is rendered INSIDE the log, not above it. Measured
           2026-07-20: as a sibling of the pane it stole the column's fixed height
           and pushed the composer out of reach -- the send button ended up under
           the footer on one journey and below the fold on the mobile one. Inside
           the log it scrolls with the conversation and cannot take the send
           button away. -->
      <slot name="top" />
      <template v-for="row in displayRows" :key="row.message.id">
        <!-- A date separator, like a real chat: without it, "昨天那条" is a guess. -->
        <p v-if="row.day" class="chat-day" data-testid="chat-day">{{ row.day }}</p>
      <article
        class="chat-row"
        :class="[row.message.role, { focused: focusId === row.message.id }]"
        :data-message-id="row.message.id"
      >
        <!-- QQ-style avatar. Measured 2026-07-20: once the name label above every
             bubble was gone, the SIDE and the COLOUR were the only cues for who
             spoke -- and a real chat anchors each message on a face. Her side gets
             the monogram (the default face is Live2D, so there is no still image
             of it to show), yours gets a neutral person mark. -->
        <span class="chat-avatar" :class="row.message.role" aria-hidden="true" data-testid="chat-avatar">
          <template v-if="row.message.role === 'assistant'">早</template>
          <User v-else :size="14" />
        </span>
        <div class="chat-column">
        <!-- No body without content: an empty bubble IS the "loading bubble" the
             user asked to get rid of, and for a failed run the sentence below is
             the whole message. -->
        <div v-if="row.message.content" class="chat-body">{{ row.message.content }}</div>
        <!-- Her proactive lines carry the reason she spoke (audit G-11). Only
             those rows have it: a reply's reason is the message it answers, and
             rendering "为什么" on every bubble would be noise. -->
        <p
          v-if="row.message.initiative_reason"
          class="chat-why"
          data-testid="chat-initiative-reason"
          :title="whyTitle(row.message)"
        >她先开口：{{ row.message.initiative_reason }}</p>
        <!-- Measured 2026-10-19: Core persists a failed run's assistant row EMPTY, so
             an empty bubble plus a small「未完成」read as "the app ignored me". A run
             error now carries a sentence (RUN_ERROR_TEXT in lib/coreErrorText.ts). -->
        <p v-if="row.message.errorText" class="chat-error" data-testid="chat-run-error" role="status">{{ row.message.errorText }}</p>
        <!-- 状态只属于她自己那侧：你发出去的消息就像正常聊天一样，等她回就是等她回。 -->
        <!-- When a run failed we already render the reason above; 「未完成」on top of it
             would be a second, vaguer sentence for the same event. -->
        <span v-if="row.message.role === 'assistant' && row.message.status !== 'complete' && !row.message.errorText" class="chat-st">{{ row.message.status === 'cancelled' ? '已停止' : '未完成' }}</span>
        <!-- 话语台账（0041）：通话里说的话与说出来的语音回合，重载后要和打字
             区分得开。text 是常态，不画任何东西。 -->
        <span v-if="modalityLabel(row.message)" class="chat-modality" data-testid="chat-modality">{{ modalityLabel(row.message) }}</span>
        <!-- 一条语音气泡自己就能播：字节在对象仓，气泡上只有引用。 -->
        <button
          v-if="playableAsset(row.message) && readAsset"
          class="chat-asset-play"
          type="button"
          data-testid="chat-asset-play"
          :disabled="playingAsset === row.message.id"
          :aria-label="playingAsset === row.message.id ? '正在播放' : '播放这条语音'"
          @click="playMessageAsset(row.message)"
        >{{ playingAsset === row.message.id ? "播放中" : "播放" }}</button>
        <p v-if="playError[row.message.id]" class="chat-error" role="status">{{ playError[row.message.id] }}</p>
        <!-- 图片同样按需取回：引用在壳手上，字节在 Core 手上（asset.get）。 -->
        <button
          v-if="imageAsset(row.message) && readAsset"
          class="chat-asset-play"
          type="button"
          data-testid="chat-image-open"
          :disabled="imageBusy[row.message.id] === true"
          @click="toggleImage(row.message)"
        >{{ shownImage[row.message.id] ? "收起图片" : "查看图片" }}</button>
        <img
          v-if="shownImage[row.message.id]"
          class="chat-image"
          :src="shownImage[row.message.id]"
          alt="对方发来的图片"
        />
        <p v-if="imageError[row.message.id]" class="chat-error" data-testid="chat-image-error" role="status">{{ imageError[row.message.id] }}</p>
        <!-- The time, like a real chat. Small and quiet, under the bubble. -->
        <span v-if="timeLabel(row.message.at)" class="chat-time" data-testid="chat-time">{{ timeLabel(row.message.at) }}</span>
        </div>
      </article>
      </template>
    </div>
    <p v-if="statusLine" class="chat-status" data-testid="chat-status" role="status">{{ statusLine }}</p>
    <!-- P-162: voice call. Its own row above the composer so the state line
         cannot push the send button around. -->
    <div v-if="omniConfigured !== undefined" class="omni-row" data-testid="omni-row">
      <template v-if="omniState === 'active'">
        <span class="omni-state" data-testid="omni-state">通话中</span>
        <span v-if="omniLine" class="omni-line" data-testid="omni-line">{{ omniLine }}</span>
        <button type="button" class="omni-action" data-testid="omni-interrupt" @click="interruptOmniCall?.()">打断</button>
        <button type="button" class="omni-action" data-testid="omni-end" @click="endOmniCall?.()">结束</button>
      </template>
      <template v-else>
        <button
          type="button"
          class="omni-action"
          data-testid="omni-start"
          :disabled="!omniConfigured || omniState === 'starting' || omniState === 'closing'"
          @click="startOmniCall?.()"
        >开始语音通话</button>
        <span v-if="!omniConfigured" class="omni-hint" data-testid="omni-unconfigured">
          <span class="omni-hint-long">还没有配置语音模型（Omni）：在「设置 · 模型与声音」里填好之后才能通话。</span>
          <span class="omni-hint-short">未配置语音模型（Omni）</span>
        </span>
        <span v-else-if="omniState === 'starting'" class="omni-hint">正在接通…</span>
      </template>
      <span v-if="omniError" class="omni-error" role="alert" data-testid="omni-error">{{ omniError }}</span>
    </div>

    <form class="composer" @submit.prevent="submit">
      <textarea ref="input" v-model="text" :aria-describedby="composerHintId" class="composer-input" aria-label="发送给早空" placeholder="想和早空说些什么？" rows="2" maxlength="12000" @keydown="keydown" />
      <div class="composer-actions">
        <button class="icon-button ghost" type="button" title="刷新对话" aria-label="刷新对话" :disabled="!authed" @click="history"><RotateCcw :size="17" /></button>
        <select
          v-if="conversations && conversations.length > 1 && switchConversation"
          class="chat-thread"
          aria-label="以前的对话"
          data-testid="chat-thread"
          :value="conversationId ?? ''"
          :disabled="!authed"
          @change="switchConversation(($event.target as HTMLSelectElement).value)"
        >
          <option v-for="thread in conversations" :key="thread.id" :value="thread.id">
            {{ thread.title }} · {{ thread.updated_at.replace("T", " ").slice(5, 16) }}
          </option>
        </select>
        <p
          v-if="conversations && conversations.length && conversations.length > 1"
          class="muted small"
          data-testid="thread-shown"
        >
          显示 {{ conversations.length }} 个对话
          <span v-if="conversationsMore">，更早的没列出</span>
          <span v-else data-testid="thread-complete">，已经是最早的一个</span>。
        </p>
        <button
          v-if="startNewConversation"
          class="icon-button ghost"
          type="button"
          title="开一段新对话"
          aria-label="开一段新对话"
          data-testid="chat-new"
          :disabled="!authed"
          @click="startNewConversation"
        >新对话</button>
        <button
          v-if="loadOlder && !historyExhausted"
          class="icon-button ghost"
          type="button"
          title="看更早的"
          aria-label="看更早的"
          data-testid="chat-older"
          :disabled="!authed"
          @click="loadOlder"
        >更早</button>
        <button
          v-if="startTalk"
          type="button"
          class="icon-button talk-button"
          :class="{ recording }"
          data-testid="talk-button"
          :title="recording ? '结束录音，点击发送' : '点击开始录音'"
          :aria-pressed="Boolean(recording)"
          :aria-label="recording ? '结束录音并发送' : '开始录音'"
          :disabled="!authed || sending || transcribing || asrReady === false"
          @click="toggleTalk"
        ><Mic :size="17" /><span v-if="recording" class="talk-dot" /></button>
        <button
          v-if="setHandsFree"
          type="button"
          class="icon-button hands-free-button"
          :class="{ active: handsFree }"
          data-testid="hands-free-button"
          :title="handsFree ? '关闭免按键' : '开启免按键：停下来就自动发送'"
          :aria-pressed="Boolean(handsFree)"
          :disabled="!authed || sending || transcribing || asrReady === false"
          @click="setHandsFree(!handsFree)"
        >免按键</button>
        <span v-if="transcribing" class="composer-status">正在识别…</span>
        <span v-else-if="!authed" class="composer-status">等待连接</span>
        <span v-else-if="asrReady === false" class="composer-status">未配置语音识别</span>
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
.chat-empty { display: flex; flex-direction: column; align-items: center; padding: 32px 12px 24px; text-align: center; animation: fade-in var(--dur-slow) var(--ease-out) both; }
.empty-badge, .empty-monogram { flex: none; width: 64px; height: 64px; margin-bottom: 16px; border: 1px solid var(--line-soft); border-radius: 20px; background: var(--surface-raised); color: var(--accent); box-shadow: var(--shadow-0); }
.empty-badge { object-fit: contain; padding: 8px; }
.empty-monogram { display: grid; place-items: center; font-size: 24px; font-family: var(--font-display); border: 0; background: linear-gradient(145deg, var(--accent), var(--accent-strong)); color: #fff; box-shadow: 0 6px 18px var(--accent-glow); }
.tiny-label { color: var(--accent-strong); font-size: 10px; font-weight: 600; letter-spacing: .2em; }
.chat-empty h2 { margin: 12px 0 8px; font-family: var(--font-display); font-size: clamp(18px, 2.5vw, 23px); font-weight: 500; letter-spacing: 1px; line-height: 1.5; }
.chat-empty p { margin: 0; color: var(--muted); font-size: 13px; line-height: 1.8; }
.chat-starters { display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; margin-top: 24px; max-width: 100%; }
.starter-button { max-width: 100%; min-height: 36px; padding: 8px 14px; border: 1px solid var(--line-soft); border-radius: 999px; background: var(--surface-raised); color: var(--ink); font-size: 12px; line-height: 1.6; white-space: normal; overflow-wrap: anywhere; box-shadow: var(--shadow-0); transition: border-color var(--dur-fast) var(--ease-out), background-color var(--dur-fast) var(--ease-out), box-shadow var(--dur-fast) var(--ease-out), transform var(--dur-fast) var(--ease-out); }
.starter-button:hover { border-color: var(--accent-line); background: var(--accent-faint); box-shadow: var(--shadow-1); transform: translateY(-1px); }
.starter-hint { margin-top: 12px; color: var(--muted); font-size: 11px; line-height: 1.6; }
.chat-row { margin: 0 0 22px; max-width: 90%; width: fit-content; min-width: 64px; display: flex; gap: 8px; align-items: flex-start; animation: rise-in var(--dur-med) var(--ease-out) both; }
.chat-thread { font: inherit; font-size: 11px; max-width: 150px; padding: 2px 6px; border: 1px solid var(--line-soft); border-radius: 8px; background: var(--surface-raised); color: var(--muted); }
.chat-row.user { flex-direction: row-reverse; margin-left: auto; }
/* P-196: the line a search hit jumped to. */
.chat-row.focused { outline: 2px solid var(--accent); outline-offset: 4px; border-radius: 12px; }
.chat-column { display: flex; flex-direction: column; align-items: flex-start; min-width: 0; }
.chat-row.user .chat-column { align-items: flex-end; }
.chat-avatar { flex: none; width: 28px; height: 28px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; font-size: 12px; }
.chat-avatar.assistant { background: linear-gradient(145deg, var(--accent), var(--accent-strong)); color: #fff; font-family: var(--font-display); box-shadow: 0 2px 8px var(--accent-glow); }
.chat-avatar.user { background: var(--surface-soft); color: var(--muted); border: 1px solid var(--line-soft); }
.chat-body { padding: 11px 15px; border: 0; border-radius: 4px 16px 16px 16px; background: var(--surface-raised); box-shadow: inset 0 0 0 1px var(--line-soft), var(--shadow-0); font-size: 14px; line-height: 1.8; white-space: pre-wrap; overflow-wrap: anywhere; }
.user { margin-left: auto; }
.user .chat-body { border-radius: 16px 4px 16px 16px; background: var(--accent-soft); box-shadow: inset 0 0 0 1px var(--accent-line), 0 1px 3px var(--accent-glow); }
.chat-st { display: block; color: var(--muted); font-size: 11px; margin: 6px 4px 0; }
.chat-why { margin: 4px 0 0; font-size: 11px; color: var(--muted); }
.chat-time { display: block; color: var(--muted); font-size: 10px; margin: 4px 4px 0; }
.chat-modality { display: inline-block; color: var(--muted); font-size: 10px; margin: 4px 6px 0 4px; padding: 0 6px; border: 1px solid var(--line-soft); border-radius: 999px; background: var(--surface-raised); }
.chat-asset-play { font-size: 10px; margin: 4px 0 0 4px; padding: 0 8px; border: 1px solid var(--accent-line); border-radius: 999px; background: var(--surface-raised); color: var(--accent-strong); cursor: pointer; }
.chat-asset-play:hover:not(:disabled) { background: var(--accent-soft); }
.chat-asset-play:disabled { opacity: .6; cursor: default; }
.chat-image { display: block; max-width: min(320px, 100%); max-height: 280px; margin: 6px 4px 0; border: 1px solid var(--line-soft); border-radius: 12px; box-shadow: var(--shadow-0); }
.chat-day { display: flex; align-items: center; gap: 10px; margin: 18px 4px 10px; color: var(--muted); font-size: 10px; letter-spacing: .12em; }
.chat-day::before, .chat-day::after { content: ""; flex: 1; height: 1px; background: var(--line-soft); }
.chat-error { margin: 8px 4px 0; color: var(--danger); font-size: 12px; line-height: 1.6; }
/* Her status words sit above the composer, never in the log: they are not
   messages and must not join the history when the pane reloads (P-133). */
.chat-status { flex: none; margin: 0; padding: 0 4px; color: var(--muted); font-size: 11px; line-height: 1.6; overflow-wrap: anywhere; }
.omni-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 0 2px 4px; font-size: 11px; }
.omni-action { font-size: 11px; padding: 2px 10px; border: 1px solid var(--line-soft); border-radius: 999px; background: var(--surface-raised); color: inherit; }
.omni-action:hover:not(:disabled) { background: var(--accent-soft); border-color: var(--accent-line); }
.omni-action:disabled { opacity: 0.55; cursor: default; }
.omni-state { display: inline-flex; align-items: center; gap: 6px; color: var(--mint-strong); font-weight: 600; }
.omni-state::before { content: ""; width: 6px; height: 6px; border-radius: 50%; background: var(--mint); flex: none; animation: omni-breathe 1.8s ease-in-out infinite; }
@keyframes omni-breathe { 0%, 100% { box-shadow: 0 0 0 2px var(--mint-glow); } 50% { box-shadow: 0 0 0 5px var(--mint-glow); } }
.omni-line { color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%; }
.omni-hint { color: var(--muted); }
/* 窄屏用短句：这两句并排只显示一句。长句在 390px 里折成三行，把输入框挤出
   对话区（实测：面板底 724、输入框底 767，页脚被压在中间）。 */
.omni-hint-short { display: none; }
.omni-error { color: var(--danger); }
.composer { flex: none; border: 1px solid var(--line); border-radius: 16px; background: var(--surface-raised); padding: 12px 14px 10px; box-shadow: var(--shadow-1); transition: border-color var(--dur-fast) var(--ease-out), box-shadow var(--dur-fast) var(--ease-out); }
.composer:focus-within { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-glow), var(--shadow-1); }
.composer-input { display: block; width: 100%; resize: none; box-sizing: border-box; border: 0; outline: 0; padding: 2px 0; min-height: 56px; max-height: 150px; background: transparent; color: var(--ink); font: inherit; font-size: 14px; line-height: 1.7; }
.composer-input::placeholder { color: var(--muted); opacity: 1; }
.composer-actions { display: flex; align-items: center; padding-top: 8px; gap: 8px; }
.composer-actions .icon-button { flex: none; border-radius: 10px; }
.composer-actions .icon-button:not(.primary) { background: var(--surface-soft); border-color: transparent; color: var(--accent-strong); }
.composer-actions .icon-button:not(.primary):hover:not(:disabled) { background: var(--accent-soft); }
.composer-actions .send-button { background: linear-gradient(140deg, var(--accent), var(--accent-strong)); border-color: var(--accent-strong); color: #fff; box-shadow: 0 2px 10px var(--accent-glow); }
.composer-actions .send-button:hover:not(:disabled) { background: linear-gradient(140deg, var(--accent-strong), var(--accent-deep)); border-color: var(--accent-deep); box-shadow: 0 4px 16px var(--accent-glow); transform: translateY(-1px); }
.composer-actions .send-button:active:not(:disabled) { transform: scale(.94); box-shadow: 0 1px 5px var(--accent-glow); }
/* 有草稿时，发送键轻轻发亮，提示它可以按了 */
@supports selector(:has(*)) {
  .composer:has(.composer-input:not(:placeholder-shown)) .send-button:not(:disabled) { box-shadow: 0 2px 16px var(--accent-glow); }
}
/* 停止回应：玫瑰色的安静提醒 */
.composer-actions .icon-button.stop { background: var(--rose-soft); border-color: var(--rose-line); color: var(--rose-strong); }
.composer-actions .icon-button.stop:hover:not(:disabled) { background: var(--rose-soft); border-color: var(--rose); }
.composer-actions .hands-free-button.active { background: var(--accent-soft); border-color: var(--accent-line); color: var(--accent-strong); }
.starter-button:focus-visible, .composer-actions .icon-button:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; }
.send-button, .stop { margin-left: auto; }
.composer-status { min-width: 0; color: var(--muted); font-size: 11px; overflow-wrap: anywhere; }
.composer-hint { margin: 8px 0 0; color: var(--muted); font-size: 10px; line-height: 1.5; text-align: right; }
.composer-hint kbd { font: inherit; }
.composer-signature { display: inline-block; width: 16px; height: 16px; object-fit: contain; vertical-align: middle; margin-right: 6px; }
.composer-actions .talk-button.recording { color: var(--rose-strong); background: var(--rose-soft); }
.talk-button { position: relative; }
.talk-dot { position: absolute; top: 6px; right: 6px; width: 7px; height: 7px; border-radius: 50%; background: currentColor; animation: talk-pulse 1.1s ease-in-out infinite; }
@keyframes talk-pulse { 0%, 100% { opacity: 1; } 50% { opacity: .25; } }
.compact { gap: 6px; }
.compact .chat-log { padding: 10px 2px; min-height: 0; }
.compact .chat-row { margin-bottom: 12px; max-width: 94%; }
.compact .chat-body { padding: 8px 10px; font-size: 12px; line-height: 1.6; border-radius: 10px; }
.compact .composer { padding: 8px; border-radius: 12px; }
.compact .composer-input { font-size: 12px; min-height: 36px; }
.compact .composer-actions { gap: 6px; padding-top: 4px; }
.compact .chat-empty { padding: 8px; }
.compact .compact-greeting { font-size: 12px; }
.compact .composer-hint { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
@media (max-width: 700px) {
  .omni-hint-long { display: none; }
  .omni-hint-short { display: inline; }
  /* 五个像素的账：输入框在 390px 下高 228，加上语音行与日志的两个间隔正好超出
     对话区五像素（实测：面板底 724、输入框底 729，页脚被压在中间）。窄屏把间隔
     收一半，不去挤按钮的 44px 触控尺寸。 */
  .chat-pane { gap: 6px; }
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
  /* P-287: the composer's action row has no room to wrap, so at 390px every
     child was squeezed at once. Measured in the browser (the journey now pins
     these numbers): the caption 显示 N 个对话 was 29px wide and 173px TALL --
     eight lines of text in a column two characters wide -- the thread select was
     clipped to 57px (「对话」, with its own title cut off), and 「新话题」 broke
     across two lines. The page-level scrollWidth never saw it because .composer
     clips its own overflow, which is why P-272's check passed for fifteen slices.
     The fix is to let the row wrap and give the caption its own line; the
     controls keep the 44px floor that P-274 established. */
  /* A grid, not a wrapping flex, because wrapping could not be aimed. Measured
     with flex-wrap + order: the controls alone fill row 1 (44 + 44 + 146 + 44 + 44
     + five 6px gaps = 302px of the row's own 302px), so the caption is forced to a
     new line -- and the send key followed it to a THIRD line, because
     `.send-button{margin-left:auto}` takes whatever space is left and leaves none
     for the caption beside it. Composer measured 182px inside a 314px grid row whose
     other children already need 324px, which is how it ended up painted over the
     footer.
     Two rows, assigned explicitly:
       row 1 = refresh | thread select | 新对话 | 语音   (the four that must be reachable)
       row 2 = caption (spanning the controls) | send    (the caption is prose,
                                                            the send key needs a corner)
     That is 44 + 6 + 44 = 94px instead of 182, and nothing can be pushed to a
     third row because there is no third row. */
  /* 五列：刷新 | 对话选择 | 新对话 | 语音 | 免按键，发送键与说明行在第二行。
     免按键加入后四列会把第三行挤出来，输入区随之画到页脚上（390px 实测）。 */
  .composer-actions {
    display: grid;
    grid-template-columns: 44px minmax(0, 1fr) 44px 44px 44px;
    grid-auto-rows: minmax(44px, auto);
    align-items: center;
    gap: 6px;
  }
  /* min-width: 0 on EVERY child also cancelled the 44px touch floor: measured
     w:36 on all four controls right after this rule was added. Only the two
     text-shaped children need permission to shrink. */
  .composer-actions .send-button, .composer-actions .stop { margin-left: 0; }
  .composer-actions .composer-status { grid-column: 2 / span 2; }
  .chat-thread { max-width: none; width: 100%; min-width: 0; }
  /* The second row exists ONLY when the thread picker's caption does. Forcing the
     send key onto row 2 unconditionally left it stranded under a half-empty row in
     the one-conversation case — visible in anna-mobile.png after the first version
     of this fix. With no caption there are four controls and four columns, so
     auto-placement already puts the send key top-right where it belongs. */
  @supports selector(:has(*)) {
    .composer-actions:has([data-testid="thread-shown"]) .send-button,
    .composer-actions:has([data-testid="thread-shown"]) .stop {
      grid-row: 2; grid-column: 5;
    }
    .composer-actions [data-testid="thread-shown"] {
      grid-row: 2; grid-column: 1 / 5; margin: 0;
    }
    /* With no thread picker there are only three controls (refresh, 新对话, 语音) plus
       the send key, and a fixed 44px column would force 「新对话」 to wrap (measured in
       anna-mobile.png: the label broke across two lines). Let the row keep its columns
       only when the select is there; otherwise size to content. */
    /* auto + 1fr + 44 rather than auto auto auto minmax(44px,1fr) 44: measured with
       the spacer column in place the send key still ended at x=238 in a 302px row,
       because five tracks for four children let the grid's auto-placement put the
       send key in track 4 and leave track 5 empty. The spacer has to be its own
       explicit track with the send key pinned to the last one. */
    .composer-actions:not(:has([data-testid="chat-thread"])) {
      grid-template-columns: auto auto auto 1fr 44px;
    }
    .composer-actions:not(:has([data-testid="chat-thread"])) .send-button,
    .composer-actions:not(:has([data-testid="chat-thread"])) .stop {
      grid-column: 5;
    }
  }
  /* P-287, third measurement in the same place: even with the row wrapped, the pane's
     definite 314px row could not hold its children. The log has min-height: 0 but a
     24px top padding plus 8px bottom (so a 32px floor nothing could shrink), the omni
     row is 86px (a 44px touch button plus a three-line hint), and the composer was
     182px -- 324px of want in a 314px row, and the composer is the child that cannot
     shrink, so it was painted 10px over the footer. Two phone-sized numbers bring it
     back under: the log's generous desktop padding is not needed at 390px, and a
     56px-tall input box is a desktop height (the `.compact` class that was written
     for exactly this never applies at this width -- it is a prop, not a media query,
     so the phone kept every desktop metric). */
  .chat-log { padding: 8px 2px; }
  .composer-input { min-height: 36px; }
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
