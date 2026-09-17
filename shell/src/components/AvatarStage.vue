<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from "vue";
import { StubAvatarRenderer } from "../avatar/stubRenderer";
import type { PresentationState } from "../avatar/types";

const props = defineProps<{ state: PresentationState | null }>();
const canvasRef = ref<HTMLCanvasElement | null>(null);
const renderer = new StubAvatarRenderer();

onMounted(async () => {
  if (!canvasRef.value) return;
  canvasRef.value.width = 320;
  canvasRef.value.height = 320;
  await renderer.mount(canvasRef.value);
  if (props.state) renderer.apply(props.state);
});

watch(
  () => props.state,
  (s) => {
    if (s) {
      renderer.apply(s);
      renderer.setLipLevel(s.lip_sync.level);
    }
  },
  { deep: true },
);

onUnmounted(() => renderer.dispose());
</script>

<template>
  <canvas ref="canvasRef" class="stage" width="320" height="320" />
</template>

<style scoped>
.stage {
  width: 320px;
  height: 320px;
  border-radius: 16px;
  background: linear-gradient(180deg, #efe6da, #e4d8c8);
  border: 1px solid #d5cfc7;
  display: block;
}
</style>
