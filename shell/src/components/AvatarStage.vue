<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from "vue";
import { RotateCw } from "@lucide/vue";
import { CubismAvatarRenderer } from "../avatar/cubismRenderer";
import type { PresentationState } from "../avatar/types";

const props = defineProps<{ state: PresentationState | null }>();
const canvas = ref<HTMLCanvasElement | null>(null);
const loading = ref(true);
const error = ref("");
const generation = ref(0);
let renderer: CubismAvatarRenderer | null = null;
let unmounted = false;

async function mount() {
  if (!canvas.value) return;
  renderer?.dispose();
  const instance = new CubismAvatarRenderer();
  renderer = instance;
  loading.value = true;
  error.value = "";
  try {
    await instance.mount(canvas.value);
    if (unmounted || renderer !== instance) return;
    if (props.state) instance.apply(props.state);
  } catch (e) {
    if (!unmounted && renderer === instance) error.value = String(e);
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
watch(generation, mount, { flush: "post" });
onMounted(mount);
onUnmounted(() => { unmounted = true; renderer?.dispose(); });
</script>

<template>
  <div class="avatar-stage" :data-ready="!loading && !error">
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
