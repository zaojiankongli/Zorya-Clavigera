<script setup lang="ts">
import { onMounted, onUnmounted, ref, useTemplateRef, watch } from "vue";
import { RotateCw } from "@lucide/vue";
import type { CubismAvatarRenderer } from "../avatar/cubismRenderer";
import type { PresentationState } from "../avatar/types";
import { faceShape } from "../avatar/moodFace";
import { onLipLevel, onSpeakingChange } from "../audio/speak";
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

async function mount() {
  if (!canvas.value) return;
  renderer?.dispose();
  renderer = null;
  loading.value = true;
  error.value = "";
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
    instance = new module.CubismAvatarRenderer();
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
      if (renderer && !speaking) renderer.setLipLevel(0);
    });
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
watch(() => props.state, (state) => { if (state) renderer?.apply(state); }, { deep: true });
watch(() => props.visible, (visible) => { renderer?.setVisible(visible); });
watch(generation, mount, { flush: "post" });
onMounted(mount);
onUnmounted(() => { unmounted = true; detachLip?.(); detachSpeaking?.(); renderer?.dispose(); });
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
.avatar-feedback { position: absolute; inset: 35% 20px auto; text-align: center; font-size: 13px; color: #68766e; overflow-wrap: anywhere; }
.avatar-feedback button { margin: 12px auto; display: flex; }
</style>
