<script setup lang="ts">
import { onMounted, ref } from "vue";
import type { SendFn } from "../components/SettingsPanel.vue";
import { errorSentence } from "../lib/userFacingError";

// 播出节奏的三项读数（节目单、话题线、直播情节、观众识别）此前只在
// autonomy.status 的应答里，壳里没有出口：排了节目单、跑了三轮，也没有一处能看见。
// 这里把它们并成一段只读摘要，读的是同一次 autonomy.status。
const props = defineProps<{ send: SendFn; authed: boolean }>();

type Stage = {
  programme: {
    index: number;
    total: number;
    title: string;
    remaining_s: number;
  } | null;
  topic: { active: boolean; points: number } | null;
  live_story: { enabled: boolean } | null;
  viewers: { enabled: boolean } | null;
};

const stage = ref<Stage | null>(null);
const error = ref("");

async function refresh() {
  if (!props.authed) return;
  error.value = "";
  try {
    const reply = await props.send("autonomy.status", {}, ["autonomy.state"]);
    stage.value = reply.payload as unknown as Stage;
  } catch (cause) {
    error.value = errorSentence(cause);
  }
}

onMounted(refresh);
</script>

<template>
  <section class="stage-summary" data-admin-panel="BroadcastStageSummary" data-testid="broadcast-stage">
    <p v-if="error" class="error" role="alert" data-testid="broadcast-stage-error">{{ error }}</p>
    <template v-else-if="stage">
      <p class="stage-line" data-testid="stage-programme">
        <template v-if="stage.programme">节目单：第 {{ stage.programme.index }} / {{ stage.programme.total }} 段《{{ stage.programme.title }}》，这一段还剩 {{ stage.programme.remaining_s }} 秒</template>
        <template v-else>节目单：没有</template>
      </p>
      <p class="stage-line" data-testid="stage-topic">
        <template v-if="!stage.topic">话题线：不在这条节奏里</template>
        <template v-else-if="!stage.topic.active">话题线：还没起</template>
        <template v-else>话题线：进行中，{{ stage.topic.points }} 个点</template>
      </p>
      <p v-if="stage.live_story" class="stage-line" data-testid="stage-live-story">直播情节：{{ stage.live_story.enabled ? "在记" : "未开启" }}</p>
      <p v-if="stage.viewers" class="stage-line" data-testid="stage-viewers">观众识别：{{ stage.viewers.enabled ? "开" : "关" }}</p>
    </template>
  </section>
</template>

<style scoped>
.stage-summary { display: grid; gap: 4px; font-size: var(--text-sm); }
.stage-line { margin: 0; color: var(--ink); }
</style>
