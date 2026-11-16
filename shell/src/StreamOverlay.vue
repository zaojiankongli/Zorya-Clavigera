<script setup lang="ts">
// 推流叠加层：形象 + 她正在说的那一句字幕。没有对话、没有按钮、没有背景。
//
// 它单独开一个窗口跑，直播软件抓这一扇窗即可。与主窗共用同一份 presentation
// 状态（都从 Core 的 presentation.state 事件来），所以表情与口型跟主窗一致。
// 字幕从同一份消息列表来，判定在 stream/subtitle.ts 里，那里可以单独测。
// 唱歌时字幕换成逐行歌词（G4）：判定在 stream/lyric.ts，歌词行由 song.lyric
// 事件喂进来；歌曲让位给她说话时，歌词收尾，字幕回到说话的那一句。
import { computed, onBeforeUnmount, ref } from "vue";
import AvatarStage from "./components/AvatarStage.vue";
import { useCompanion } from "./composables/useCompanion";
import { currentLyric } from "./stream/lyric";
import { currentSubtitle } from "./stream/subtitle";

// 声明自己是叠加层：这扇窗不认领朗读所有权，也不参与屏幕在场测量。
const { presentation, authed, messages, songLyric } = useCompanion("overlay");

// 刷新节奏只管「说完之后多久撤」。它不驱动打字效果：字幕的正文来自消息本身，
// 每秒四次的重算足够让留白的那一秒半按时消失。
const nowMs = ref(Date.now());
const ticker = window.setInterval(() => {
  nowMs.value = Date.now();
}, 250);
onBeforeUnmount(() => window.clearInterval(ticker));

const subtitle = computed(() => {
  if (!authed.value) return "";
  const lyric = currentLyric(songLyric.value, nowMs.value);
  return lyric || currentSubtitle(messages.value, nowMs.value);
});
</script>

<template>
  <main class="stream-overlay" data-testid="stream-overlay">
    <AvatarStage :state="presentation" :visible="authed" />
    <p v-if="subtitle" class="stream-overlay-subtitle" data-testid="stream-overlay-subtitle">{{ subtitle }}</p>
    <p v-if="!authed" class="stream-overlay-hint" data-testid="stream-overlay-waiting">正在连上她…</p>
  </main>
</template>

<style scoped>
.stream-overlay {
  position: fixed;
  inset: 0;
  display: grid;
  place-items: end center;
  background: transparent;
}
.stream-overlay-hint {
  position: absolute;
  bottom: 12px;
  font-size: 12px;
  color: rgba(255, 255, 255, 0.55);
}
/* 字幕压在形象下方：直播软件抓这扇窗时它是画面的一部分，所以要描边——
   浅色背景上白字看不见，深色背景上黑边消失。 */
.stream-overlay-subtitle {
  position: absolute;
  bottom: 24px;
  left: 50%;
  transform: translateX(-50%);
  max-width: 82%;
  margin: 0;
  padding: 6px 14px;
  border-radius: 10px;
  background: rgba(16, 22, 20, 0.62);
  color: #f7fbf8;
  font-size: 17px;
  line-height: 1.5;
  text-align: center;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  text-shadow: 0 1px 2px rgba(0, 0, 0, 0.55);
}
</style>
