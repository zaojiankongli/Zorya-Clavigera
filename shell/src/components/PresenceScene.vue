<script setup lang="ts">
import { computed } from "vue";
import { ArrowUpRight, Coffee, BookHeart, Palette, Volume2, VolumeX } from "@lucide/vue";
import AvatarStage from "./AvatarStage.vue";
import { useAppearance } from "../composables/useAppearance";
import type { PresentationState } from "../avatar/types";
// `active` = this window is the body surface (mount the avatar at all);
// `visible` = the scene is actually on screen (run its render loop).
// They used to be one flag, so toggling 专心聊天 or opening settings destroyed
// and rebuilt the Live2D renderer -- ~1.9 MB re-fetched, texture re-decoded,
// shaders recompiled -- for what is only a visibility change.
const props = defineProps<{ active: boolean; visible: boolean; state: PresentationState | null; authed: boolean; responding: boolean; voiceReady: boolean; voiceMuted: boolean }>();
const emit = defineEmits<{ navigate: [view: string]; appearance: []; toggleVoice: [] }>();
const { theme, scene, portrait } = useAppearance();
const illustrated = computed(() => theme.value === 'anna' && portrait.value === 'illustration');
const statusLabel = computed(() => props.responding ? '正在回应你' : props.authed ? '在你身边' : '等待连接');
</script>

<template>
  <section class="presence-area" :class="[theme, scene]" aria-label="早空">
    <div class="presence-heading"><span class="eyebrow">{{ theme === 'anna' ? 'SORA · 八奈见主题' : 'SORA / 早空' }}</span><h1>把日常，<br />慢慢说给我听。</h1><p>聊聊天，或安静地待一会儿。</p></div>
    <div class="scene-window" :class="{ illustrated, responding }">
      <template v-if="theme === 'anna'"><img class="scene-branch" :src="scene === 'iridescent' ? '/themes/anna/clover-sprig.svg' : '/themes/anna/sakura-branch.svg'" alt="" /><img class="scene-ribbon" :src="scene === 'iridescent' ? '/themes/anna/iridescent-ribbon.svg' : '/themes/anna/sakura-parasol.svg'" alt="" /></template>
      <div class="scene-wash" />
      <div class="presence-status" :class="{ responding }"><span class="status-dot" :class="{ online: authed }" />{{ statusLabel }}</div>
      <button class="scene-edit icon-button" title="更换主题与场景" aria-label="更换主题与场景" @click="emit('appearance')"><Palette :size="17" /></button>
      <img v-if="illustrated" class="anna-figure" :src="scene === 'iridescent' ? '/themes/anna/iridescent-character.png' : '/themes/anna/sakura-character.png'" alt="八奈见杏菜主题插画" />
      <div v-else class="character-space"><AvatarStage v-if="active" :state="state" :visible="visible" /></div>
      <span class="scene-caption">{{ illustrated ? '八奈见 · 主题插画' : 'Live2D · 动态形象' }}</span>
      <span v-if="theme === 'anna'" class="scene-location">{{ scene === 'iridescent' ? '虹彩日常' : '樱花小憩' }}</span>
    </div>
    <div class="presence-actions"><button @click="emit('navigate', 'copresence')"><Coffee :size="18" /><span>一起待一会儿<small>专注、休息，或安静共处</small></span><ArrowUpRight :size="15" /></button><button @click="emit('navigate', 'memory')"><BookHeart :size="18" /><span>翻翻我们的记忆<small>查看、回溯和管理记忆</small></span><ArrowUpRight :size="15" /></button></div>
    <div class="presence-footer"><span>不必每一刻，都找话题。</span><button v-if="voiceReady" class="voice-toggle" :aria-label="voiceMuted ? '开启语音' : '静音'" :aria-pressed="!voiceMuted" @click="emit('toggleVoice')"><component :is="voiceMuted ? VolumeX : Volume2" :size="14" />{{ voiceMuted ? '已静音' : '语音已就绪' }}</button><span v-else class="voice-disabled"><VolumeX :size="14" />语音未启用</span></div>
  </section>
</template>

<style scoped>
.presence-area { min-width: 0; min-height: 0; display: flex; flex-direction: column; padding: 28px 28px 16px; }
.presence-heading { flex: none; margin-bottom: 19px; }
.eyebrow { letter-spacing: 2px; color: var(--accent-strong); }
h1 { font-family: var(--font-display); font-weight: 500; font-size: clamp(27px, 2.5vw, 37px); line-height: 1.5; letter-spacing: 2px; margin: 12px 0 9px; color: var(--ink); }
.presence-heading p { font-size: 12px; color: var(--muted); margin: 0; letter-spacing: .04em; }
/* 拱形窗：跨越鼠尾草绿、琥珀与玫瑰的多层渐变，窗内晨光缓慢漂移 */
.scene-window { position: relative; isolation: isolate; flex: 1; min-height: 210px; overflow: hidden; border-radius: 90px 90px 18px 18px; border: 1px solid var(--line); background: radial-gradient(46% 16% at 50% 97%, var(--scene-vignette), transparent 72%), radial-gradient(90% 70% at 82% 12%, var(--amber-glow), transparent 62%), radial-gradient(80% 80% at 12% 96%, var(--accent-glow), transparent 64%), linear-gradient(158deg, #f7f9f3 0%, #eef4ee 42%, #f4efe3 78%, #f1e9e6 100%); box-shadow: var(--shadow-2), inset 0 1px 0 rgba(255, 255, 255, .8); transition: border-color var(--dur-med) var(--ease-out), box-shadow var(--dur-med) var(--ease-out); }
.scene-window::before { content: ""; position: absolute; inset: -12%; z-index: -1; pointer-events: none; background: radial-gradient(52% 44% at 76% 18%, var(--aurora-b), transparent 70%), radial-gradient(46% 40% at 18% 82%, var(--aurora-a), transparent 72%); animation: ambient-drift 44s var(--ease-out) infinite alternate; }
/* 玻璃光：一道斜向薄光与窗底暗影，让窗有厚度 */
.scene-window::after { content: ""; position: absolute; inset: 0; z-index: 1; pointer-events: none; background: linear-gradient(118deg, rgba(255, 255, 255, .3) 0%, rgba(255, 255, 255, 0) 26%), radial-gradient(130% 100% at 50% 120%, var(--scene-vignette), transparent 58%); }
.anna .scene-window { background: radial-gradient(46% 16% at 50% 97%, var(--scene-vignette), transparent 72%), radial-gradient(85% 65% at 20% 16%, var(--rose-glow), transparent 62%), radial-gradient(90% 75% at 86% 88%, var(--mint-glow), transparent 66%), linear-gradient(150deg, #eef1ff 0%, #e9eefb 44%, #f2ecf8 76%, #e9f4ef 100%); }
.anna.sakura .scene-window { background: radial-gradient(46% 16% at 50% 97%, var(--scene-vignette), transparent 72%), radial-gradient(85% 70% at 78% 14%, var(--rose-glow), transparent 60%), linear-gradient(145deg, #fdf0f4 0%, #f7f1fb 55%, #eef5f0 100%); }
/* 回应中：窗光转暖，琥珀色轻轻呼吸 */
.scene-window.responding { border-color: var(--amber-line); box-shadow: var(--shadow-2), 0 0 34px var(--amber-glow), inset 0 1px 0 rgba(255, 255, 255, .8); }
.scene-window.responding::before { background: radial-gradient(56% 48% at 74% 20%, var(--amber-glow), transparent 70%), radial-gradient(46% 40% at 18% 82%, var(--aurora-a), transparent 72%); animation: light-breathe 4.5s ease-in-out infinite; }
.scene-branch { position: absolute; top: 18%; right: -20px; width: 43%; opacity: .7; z-index: -1; }
.scene-ribbon { position: absolute; bottom: 20%; left: -10%; width: 120%; opacity: .6; z-index: -1; }
.sakura .scene-ribbon { width: 60%; left: -16%; bottom: 10%; }
.scene-wash { position: absolute; z-index: -1; inset: 0; background: linear-gradient(180deg, rgba(255, 255, 255, .38), transparent 68%, var(--scene-vignette)); }
.presence-status { position: absolute; z-index: 2; top: 24px; left: 23px; display: flex; align-items: center; gap: 7px; font-size: 11px; font-weight: 500; padding: 8px 12px; background: var(--overlay); color: var(--ink); border: 1px solid rgba(255, 255, 255, .72); border-radius: 30px; box-shadow: var(--shadow-1); backdrop-filter: blur(10px); transition: background-color var(--dur-med) var(--ease-out), color var(--dur-med) var(--ease-out), border-color var(--dur-med) var(--ease-out); }
.presence-status.responding { background: var(--amber-soft); border-color: var(--amber-line); color: var(--amber-strong); }
.presence-status.responding .status-dot { background: var(--amber); animation: status-amber 1.6s ease-in-out infinite; }
@keyframes status-amber { 0%, 100% { box-shadow: 0 0 0 2px var(--amber-glow); } 50% { box-shadow: 0 0 0 5px var(--amber-glow); } }
.scene-edit { position: absolute; right: 22px; top: 22px; z-index: 2; background: var(--overlay); color: var(--ink); border-radius: 50%; border: 1px solid rgba(255, 255, 255, .72); box-shadow: var(--shadow-1); backdrop-filter: blur(10px); }
.scene-edit:hover { color: var(--accent-strong); transform: scale(1.06); }
.anna-figure { position: absolute; height: 91%; max-width: 86%; object-fit: contain; bottom: 0; left: 50%; transform: translateX(-50%); filter: drop-shadow(0 14px 22px var(--scene-vignette)); }
.character-space { width: 100%; height: 100%; position: absolute; inset: 0; }
.scene-caption, .scene-location { position: absolute; bottom: 13px; font-size: 10px; letter-spacing: .06em; color: var(--muted); background: var(--overlay); padding: 4px 8px; border-radius: 8px; border: 1px solid rgba(255, 255, 255, .6); backdrop-filter: blur(8px); }
.scene-caption { left: 16px; }
.scene-location { right: 16px; }
.presence-actions { display: grid; grid-template-columns: 1fr; gap: 8px; margin-top: 16px; flex: none; }
.presence-actions button { justify-content: flex-start; gap: 12px; padding: 12px 14px; background: var(--surface-raised); border: 1px solid var(--line-soft); border-radius: 12px; box-shadow: var(--shadow-0); text-align: left; }
.presence-actions button:not(:disabled):hover { border-color: var(--accent-line); box-shadow: var(--shadow-1); transform: translateY(-1px); }
.presence-actions button > svg:first-child { color: var(--accent); }
.presence-actions button > svg:last-child { margin-left: auto; color: var(--muted); transition: transform var(--dur-fast) var(--ease-out), color var(--dur-fast) var(--ease-out); }
.presence-actions button:hover > svg:last-child { transform: translate(2px, -2px); color: var(--accent-strong); }
.presence-actions span { font-size: 12px; }
.presence-actions small { display: block; font-size: 10px; font-weight: 400; color: var(--muted); margin-top: 5px; }
.presence-footer { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-top: 14px; color: var(--muted); font-size: 10px; letter-spacing: .04em; }
.voice-toggle, .voice-disabled { display: inline-flex; gap: 5px; align-items: center; }
.voice-toggle { font-size: 10px; border: 1px solid var(--line-soft); background: var(--surface-raised); padding: 4px 10px; min-height: 24px; border-radius: 999px; color: var(--accent-strong); }
.voice-disabled { color: var(--muted); }
@media (max-width: 1024px) { .voice-toggle { min-height: 44px; padding: 10px 14px; } }
@media (max-height: 760px) and (min-width: 701px) { .presence-heading h1 { font-size: 26px; line-height: 1.35; margin-top: 8px; } .presence-area { padding-top: 18px; } .presence-actions small, .presence-heading p { display: none; } .presence-actions { gap: 6px; margin-top: 10px; } .presence-actions button { padding: 9px 12px; } .presence-heading { margin-bottom: 12px; } }
@media (max-width: 1080px) { .presence-area { padding-left: 20px; padding-right: 20px; } .presence-footer > span:first-child { display: none; } }
@media (max-width: 700px) {
  .presence-area { display: grid; grid-template-columns: 1fr 100px; gap: 10px; padding: 14px 18px; }
  .presence-heading { align-self: center; margin: 0; }
  .presence-heading h1 { font-size: 24px; margin: 10px 0; letter-spacing: 1px; }
  .presence-heading p { font-size: 10px; }
  .eyebrow { font-size: 9px; letter-spacing: 1px; }
  .scene-window { height: 128px; min-height: 0; border-radius: 50px 50px 12px 12px; }
  .scene-caption { left: 8px; bottom: 8px; font-size: 8px; }
  .scene-location, .scene-edit, .presence-status { display: none; }
  .presence-actions { grid-column: 1 / -1; grid-template-columns: 1fr 1fr; margin: 0; gap: 8px; }
  .presence-actions button { gap: 7px; padding: 10px; }
  .presence-actions span { font-size: 11px; }
  .presence-actions small, .presence-actions button > svg:last-child, .presence-footer { display: none; }
}
</style>
