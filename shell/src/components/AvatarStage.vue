<script setup lang="ts">
import { onMounted, onUnmounted, ref, useTemplateRef, watch } from "vue";
import { RotateCw } from "@lucide/vue";
import type { CubismAvatarRenderer } from "../avatar/cubismRenderer";
import { ProjectionViolationError } from "../avatar/speechOwnership";
import type { SoullinkSpeechAdapter } from "../avatar/soullinkAdapter";
import type { SoullinkIdleAdapter } from "../avatar/soullinkIdleAdapter";
import type { Emotion, PresentationState } from "../avatar/types";
import { faceShape } from "../avatar/moodFace";
import { findLive2DModel, modelProfileUrl } from "../avatar/soullinkProfile";
import { useAppearance } from "../composables/useAppearance";
import { getPlaybackProgress, isSpeaking, onLipLevel, onSpeakingChange } from "../audio/speak";
import { describeTechnicalFailure } from "../lib/userFacingError";

// `visible` is the presence scene's visibility, not the window's: the shell hides
// the scene with v-show, so this component stays mounted (and the WebGL context,
// the parsed model and the uploaded texture stay alive) while the user is in
// settings or in 专心聊天. False only pauses the render loop.
const props = withDefaults(
  defineProps<{ state: PresentationState | null; visible?: boolean }>(),
  { visible: true },
);
const canvas = useTemplateRef<HTMLCanvasElement>("canvas");
// 当前模型来自外观偏好（live2d-models.json 的 id）；换模型走 remount。
const appearance = useAppearance();
const loading = ref(true);
const error = ref("");
const generation = ref(0);
let renderer: CubismAvatarRenderer | null = null;
let unmounted = false;
// E8: the playback layer owns the lip facts (the audio lives here, not in
// Core). The renderer merges them with Core's semantic lip_sync via max(),
// so a semantic "she is speaking" patch is never overridden by playback
// silence and playback never waits for a semantic patch.
let detachLip: (() => void) | null = null;
let detachSpeaking: (() => void) | null = null;
// P2：engine 说话投影。计划按音频段规划，采样用真实播放时钟；
// 停止说话即取消帧循环并归还参数，安静时不持续占用任何参数。
let speechAdapter: SoullinkSpeechAdapter | null = null;
let speechRaf = 0;
let speechSession: { generation: number; segmentId: number; emotion: Emotion; durationMs: number } | null = null;
// P3：engine idle/情绪投影。安静时帧循环采样 idle 动作与情绪底色；
// 说话时退让（projection 归还，speech projection 优先），停止说话恢复。
let idleAdapter: SoullinkIdleAdapter | null = null;
let idleRaf = 0;
let idleLast = 0;
// 非违约类单帧异常的熔断计数：连续 3 帧失败按违约处理（停循环 + 可见错误）。
let speechFrameFailures = 0;
let idleFrameFailures = 0;

function speechTick() {
  speechRaf = 0;
  const stage = renderer;
  const adapter = speechAdapter;
  if (unmounted || !stage || !adapter || !props.visible) return;
  // 投影链路一帧都不许静默终止：循环体里的 adapter.begin/sample、
  // stage.setSpeechProjection 都可能抛（engine 通道不在白名单、不支持的
  // blend mode）。续期放在 finally——单帧失败只丢这一帧，循环活下去，
  // 静默归零的 speechRaf 会让说话投影从此消失。连续失败（非违约类）达到
  // 熔断阈值时按违约处理：60fps 每帧刷 console 的接线错误必须可见。
  try {
    const progress = getPlaybackProgress();
    if (speechSession && speechSession.generation !== progress.generation) {
      speechSession = null;
      adapter.end();
      stage.setSpeechProjection(null);
    }
    const emotion = props.state?.emotion ?? "neutral";
    if (progress.duration > 0
      && (!speechSession || speechSession.segmentId !== progress.segmentId || speechSession.emotion !== emotion)) {
      const durationMs = progress.duration * 1000;
      // duration 非有限值（段切换/ended 期间的 current 抖动）不许进 engine：
      // NaN 一旦进 begin/sample，采样结果不可预测。
      if (Number.isFinite(durationMs) && durationMs > 0) {
        adapter.begin(emotion, durationMs);
        speechSession = { generation: progress.generation, segmentId: progress.segmentId, emotion, durationMs };
      }
    }
    if (speechSession) {
      // 段间空隙（ended 但队列未清空）按段尾采样：动作归零，表情重音保持到下一段。
      const elapsedMs = progress.ended
        ? speechSession.durationMs
        : Math.min(progress.currentTime * 1000, speechSession.durationMs);
      stage.setSpeechProjection(adapter.sample(elapsedMs));
    }
    speechFrameFailures = 0;
  } catch (e) {
    // 投影违约（写所有权参数、目标参数不在模型上）是 fail-fast 契约的一部分：
    // 上行到可见错误并停止循环。非违约类的单帧异常续期，连续三次熔断——
    // 每帧失败的接线错误不能变成 60fps 刷屏加静默消失。
    speechFrameFailures += 1;
    if (isProjectionViolation(e) || speechFrameFailures >= 3) {
      stopSpeechProjection();
      error.value = describeTechnicalFailure("形象投影失败", e);
      return;
    }
    console.error("speech projection frame failed", e);
  } finally {
    // 续期前核对渲染器仍是本帧的实例：mount 重入会 dispose 旧 renderer
    // 并换新实例，旧闭包续期会把投影写进已接管的 canvas。
    if (!unmounted && !error.value && renderer === stage) speechRaf = requestAnimationFrame(speechTick);
  }
}

function startSpeechLoop() {
  // 粘性：违约后的停止状态保持到用户重载（mount 清 error）——
  // 否则下一次 speaking/visible 边沿会让本该停下的循环再跑一帧。
  if (!speechRaf && !error.value) speechRaf = requestAnimationFrame(speechTick);
}

function stopSpeechProjection() {
  if (speechRaf) { cancelAnimationFrame(speechRaf); speechRaf = 0; }
  speechSession = null;
  speechAdapter?.end();
  renderer?.setSpeechProjection(null);
}

function idleTick(now: number) {
  idleRaf = 0;
  const stage = renderer;
  const adapter = idleAdapter;
  if (unmounted || !stage || !adapter || !props.visible) return;
  // 标签页隐藏时 rAF 暂停：回来那一帧的 now-idleLast 是几十秒。与渲染器
  // 的 draw 同一处理——隐藏期不推进时间轴，重置基准而不是把巨差 clamp 掉。
  if (document.hidden) {
    idleLast = 0;
    idleRaf = requestAnimationFrame(idleTick);
    return;
  }
  // 与 speechTick 同一续期纪律：循环体异常只丢一帧，循环在 finally 里活下去。
  try {
    // 与渲染帧循环相同的 dt 上限：后台标签页恢复时不一次性推进几分钟。
    const dt = idleLast ? Math.min((now - idleLast) / 1000, 0.1) : 0;
    idleLast = now;
    stage.setIdleProjection(adapter.sample(dt));
    idleFrameFailures = 0;
  } catch (e) {
    idleFrameFailures += 1;
    if (isProjectionViolation(e) || idleFrameFailures >= 3) {
      stopIdleLoop();
      error.value = describeTechnicalFailure("形象投影失败", e);
      return;
    }
    console.error("idle projection frame failed", e);
  } finally {
    // 与 speechTick 同一续期核对：旧实例的循环不许污染新挂载。
    if (!unmounted && !error.value && renderer === stage) idleRaf = requestAnimationFrame(idleTick);
  }
}

function startIdleLoop() {
  // 粘性同 startSpeechLoop。
  if (!idleRaf && props.visible && !error.value) {
    idleLast = 0;
    idleRaf = requestAnimationFrame(idleTick);
  }
}

function stopIdleLoop() {
  if (idleRaf) { cancelAnimationFrame(idleRaf); idleRaf = 0; }
  idleLast = 0;
  renderer?.setIdleProjection(null);
}

async function mount() {
  if (!canvas.value) return;
  stopSpeechProjection();
  stopIdleLoop();
  speechAdapter = null;
  idleAdapter = null;
  renderer?.dispose();
  renderer = null;
  loading.value = true;
  error.value = "";
  const model = findLive2DModel(appearance.live2dModel.value);
  let instance: CubismAvatarRenderer;
  try {
    // The vendored Live2D framework is ~293 kB of JS (79 kB gzip) and used to sit
    // in the chunk both windows preload on every page view -- including the float
    // window and the illustration portrait, where no Cubism model is ever mounted.
    // Importing it at mount keeps it off the critical path; ESM caches the module,
    // so a retry (generation++) does not fetch it twice.
    // The core is a global the framework reads while its module is evaluated, so
    // it has to be in place BEFORE the import below -- see avatar/cubismCore.ts.
    const core = await import("../avatar/cubismCore");
    await core.loadCubismCore();
    const module = await import("../avatar/cubismRenderer");
    instance = new module.CubismAvatarRenderer(model);
  } catch (e) {
    if (!unmounted) { error.value = describeTechnicalFailure("形象加载失败", e); loading.value = false; }
    return;
  }
  renderer = instance;
  // Set before mount so a renderer created while hidden never starts a frame loop.
  instance.setVisible(props.visible);
  try {
    await instance.mount(canvas.value);
    if (unmounted || renderer !== instance) return;
    if (props.state) instance.apply(props.state);
    detachLip?.();
    detachLip = onLipLevel((level) => { if (renderer) renderer.setLipLevel(level); });
    detachSpeaking?.();
    detachSpeaking = onSpeakingChange((speaking) => {
      if (!renderer) return;
      if (speaking) {
        idleAdapter?.setSpeaking(true);
        stopIdleLoop();
        startSpeechLoop();
        return;
      }
      renderer.setLipLevel(0);
      stopSpeechProjection();
      idleAdapter?.setSpeaking(false);
      startIdleLoop();
    });
    // profile 与模型同目录部署；加载失败走现有的形象错误路径（fast-fail）。
    // await 到局部变量、过完代际守卫再赋模块级变量：二次 mount（generation++）
    // 与上一次挂载还在 load 上等待时，迟到的旧适配器不得把新挂载的覆盖掉。
    const speechModule = await import("../avatar/soullinkAdapter");
    const loadedSpeech = await speechModule.SoullinkSpeechAdapter.load(modelProfileUrl(model));
    if (unmounted || renderer !== instance) return;
    speechAdapter = loadedSpeech;
    const idleModule = await import("../avatar/soullinkIdleAdapter");
    const loadedIdle = await idleModule.SoullinkIdleAdapter.load(modelProfileUrl(model));
    if (unmounted || renderer !== instance) return;
    idleAdapter = loadedIdle;
    idleAdapter.setEmotion(props.state?.emotion ?? "neutral");
    if (isSpeaking()) { idleAdapter.setSpeaking(true); startSpeechLoop(); }
    else startIdleLoop();
  } catch (e) {
    if (!unmounted && renderer === instance) error.value = describeTechnicalFailure("形象加载失败", e);
  } finally { if (!unmounted && renderer === instance) loading.value = false; }
}

function gaze(event: PointerEvent) {
  const rect = canvas.value?.getBoundingClientRect();
  if (rect) renderer?.setFocus((event.clientX - rect.left) / rect.width * 2 - 1,
    1 - (event.clientY - rect.top) / rect.height * 2);
}

// These go through plain functions rather than "renderer?.method()" in the template.
// Vue's template type-checking narrows the module-scope "let renderer" to never when
// it is used directly in an expression, which is what vue-tsc reported.
function clearFocus() { renderer?.setFocus(0, 0); }
function touch() { renderer?.touch(); }
// 投影违约与单帧数值异常走两条路：违约是 fail-fast 契约（渲染器入口抛出、
// 这里上行到可见错误并停循环）；数值异常只丢一帧。
function isProjectionViolation(e: unknown): boolean {
  return e instanceof ProjectionViolationError;
}
watch(() => props.state, (state) => { if (state) renderer?.apply(state); }, { deep: true });
// P3：Core 语义情绪变化事件驱动 engine 短时投影（权威仍在 Core）。
// ?? "neutral"：Core 清空 presentation（state 变 null）时情绪也要回到
// 中性——否则适配器保留上一次的非中性情绪，idleTick 还在持续采样它。
watch(() => props.state?.emotion ?? "neutral", (emotion) => { idleAdapter?.setEmotion(emotion); });
watch(() => props.visible, (visible) => {
  renderer?.setVisible(visible);
  if (visible) {
    if (isSpeaking()) {
      // 隐藏期间完成的说话在重新可见时接上：与 onSpeakingChange(true)
      // 同一接线，hidden 的那段时间投影本来就该停。
      idleAdapter?.setSpeaking(true);
      stopIdleLoop();
      startSpeechLoop();
      return;
    }
    startIdleLoop();
  } else {
    stopIdleLoop();
    // 场景用 v-show 隐藏时 document.hidden 仍是 false，说话投影循环会
    // 继续对一张不画的画布逐帧采样；隐藏即归还。
    stopSpeechProjection();
  }
});
watch(generation, mount, { flush: "post" });
// 外观里换模型：model3 与 profile 都换了，与重试走同一条路（generation++ -> mount）。
watch(() => appearance.live2dModel.value, () => { generation.value += 1; });
onMounted(mount);
onUnmounted(() => { unmounted = true; stopSpeechProjection(); stopIdleLoop(); speechAdapter = null; idleAdapter = null; detachLip?.(); detachSpeaking?.(); renderer?.dispose(); });
</script>

<template>
  <!-- P-325: `data-emotion` reports the shape the renderer is being TOLD
       (avatar/moodFace.ts), not canvas pixels. It exists so a journey can
       observe that her mood actually reached her face; pixel assertions need
       the real Live2D model and are GPU-unstable (same reason the lip checks
       in the appearance journey pin served source instead of frames). -->
  <div class="avatar-stage" :data-ready="!loading && !error" :data-emotion="faceShape(state)">
    <canvas :key="generation" ref="canvas" width="420" height="600" aria-label="早空 Live2D 形象"
      @pointermove="gaze" @pointerleave="clearFocus" @click="touch" />
    <div v-if="loading || error" class="avatar-feedback" role="status">
      <span>{{ error || "早空正在过来…" }}</span>
      <button v-if="error" title="重新加载形象" aria-label="重新加载形象" @click="generation++"><RotateCw :size="18" /></button>
    </div>
  </div>
</template>

<style scoped>
.avatar-stage { position: relative; width: 100%; height: 100%; min-height: 0; }
canvas { display: block; width: 100%; height: 100%; touch-action: pan-y; }
.avatar-feedback { position: absolute; inset: 35% 20px auto; text-align: center; font-size: 13px; letter-spacing: .04em; color: var(--muted); overflow-wrap: anywhere; animation: fade-in var(--dur-slow) var(--ease-out) both; }
.avatar-feedback button { margin: 12px auto; display: flex; }
</style>
