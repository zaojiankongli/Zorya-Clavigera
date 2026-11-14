<script setup lang="ts">
import { ref, watch } from "vue";
import { Bookmark } from "@lucide/vue";
import type { ReflectionCandidate } from "../composables/useCompanion";

// C3.3: the review surface for 待确认观点. A finished step is a fact about one
// step, not a claim about who she is — so it waits here until a person agrees,
// and only then does it reach the prompt (Core keeps provisional rows out of
// the authoritative read). Quiet when empty is the correct state, not a spinner.
// C3-c adds the other judgement: 驳回 — the person declines it, it leaves the
// queue and never reaches the prompt.
const props = defineProps<{
  candidates: ReflectionCandidate[];
  promote: (reflectionId: string) => Promise<void>;
  reject: (reflectionId: string) => Promise<void>;
}>();

const expanded = ref(false);
const busyId = ref("");
const failure = ref("");

// The section unmounts when the queue empties, but this instance (and its
// expanded state) lives on: without the reset, the next arrival mounts already
// expanded — loud, the opposite of the quiet default the design states.
watch(
  () => props.candidates.length,
  (now, before) => {
    if (now === 0 && (before ?? 0) > 0) {
      expanded.value = false;
      failure.value = "";
    }
  },
);

async function actOne(
  reflectionId: string,
  act: (id: string) => Promise<void>,
  failureText: string,
) {
  busyId.value = reflectionId;
  failure.value = "";
  try {
    await act(reflectionId);
  } catch {
    failure.value = failureText;
  } finally {
    busyId.value = "";
  }
}

// What the basis IS, not just how many refs (P-141). The decision in front of
// the person is 「确认这是她的话吗」, and a count alone cannot help: "有 1 处依据"
// says nothing about whether that basis is one of her finished project artifacts
// or something the person said. Core sends typed refs ("project_artifact:<id>",
// "evidence:<id>"); this maps the KNOWN kinds to words and shows an unknown kind
// verbatim -- the surface never invents a category.
const EVIDENCE_KIND_LABELS: Record<string, string> = {
  project_artifact: "她的项目产物",
  evidence: "对话里的原话",
  assertion: "记下的事实",
  episode: "一段共同经历",
  reflection: "她先前的想法",
};

function evidenceSummary(item: ReflectionCandidate): string {
  const counts = new Map<string, number>();
  for (const ref of item.evidence) {
    const kind = String(ref).split(":")[0] || "unknown";
    counts.set(kind, (counts.get(kind) ?? 0) + 1);
  }
  if (!counts.size) return "没有可看的依据";
  const parts = [...counts.entries()].map(([kind, count]) => `${EVIDENCE_KIND_LABELS[kind] ?? kind} ${count}`);
  return `依据：${parts.join(" · ")}`;
}

const confirmOne = (id: string) =>
  actOne(id, props.promote, "确认没有成功，这条观察仍然停在待确认里。");
const declineOne = (id: string) =>
  actOne(id, props.reject, "驳回没有成功，这条观察仍然停在待确认里。");
</script>

<template>
  <section
    v-if="candidates.length || failure"
    class="reflection-review"
    data-testid="reflection-review"
  >
    <button
      class="reflection-toggle"
      data-testid="reflection-summary"
      :data-count="candidates.length"
      :aria-expanded="expanded"
      @click="expanded = !expanded"
    >
      <Bookmark :size="14" />
      <span class="reflection-summary">有 {{ candidates.length }} 条她还没确定是不是自己的话</span>
    </button>
    <div v-if="expanded" class="reflection-list">
      <p v-if="failure" class="reflection-error">{{ failure }}</p>
      <article v-for="item in candidates" :key="item.reflection_id" class="reflection-item">
        <p class="reflection-text">{{ item.text }}</p>
        <p class="reflection-source" data-testid="reflection-basis">{{ evidenceSummary(item) }} · 等你点头</p>
        <div class="reflection-actions">
          <button
            class="promote-reflection"
            data-testid="promote-reflection"
            :disabled="busyId === item.reflection_id"
            @click="confirmOne(item.reflection_id)"
          >
            {{ busyId === item.reflection_id ? "确认中" : "确认是她的" }}
          </button>
          <button
            class="reject-reflection"
            data-testid="reject-reflection"
            :disabled="busyId === item.reflection_id"
            @click="declineOne(item.reflection_id)"
          >
            {{ busyId === item.reflection_id ? "处理中" : "不是她的" }}
          </button>
        </div>
      </article>
    </div>
  </section>
</template>

<style scoped>
.reflection-review { border: 1px solid var(--line-soft); border-radius: 12px; background: var(--surface-soft); margin-bottom: 12px; flex: none; overflow: hidden; box-shadow: var(--shadow-0); }
.reflection-toggle { width: 100%; display: flex; align-items: center; gap: 8px; padding: 9px 13px; border: 0; border-radius: 0; background: transparent; color: inherit; font-size: 12px; text-align: left; }
.reflection-toggle:hover { background: var(--accent-faint); }
.reflection-summary { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.reflection-list { padding: 2px 13px 10px; display: grid; gap: 8px; }
.reflection-item { display: grid; gap: 3px; justify-items: start; }
.reflection-text { margin: 0; font-size: 12px; line-height: 1.6; overflow-wrap: anywhere; }
.reflection-source { margin: 0; font-size: 11px; color: var(--muted); }
.reflection-error { margin: 0; font-size: 11px; color: var(--danger, #a33); }
.promote-reflection { font-size: 11px; padding: 3px 9px; border: 1px solid var(--accent-line); border-radius: 8px; background: var(--surface-raised); color: var(--accent-strong); }
.promote-reflection:hover:not(:disabled) { background: var(--accent-soft); }
.promote-reflection:disabled { color: var(--muted); }
.reflection-actions { display: flex; gap: 6px; }
.reject-reflection { font-size: 11px; padding: 3px 9px; border: 1px solid var(--line-soft); border-radius: 8px; background: var(--surface-raised); color: var(--muted); }
.reject-reflection:hover:not(:disabled) { background: var(--surface-soft); }
.reject-reflection:disabled { color: var(--muted); opacity: 0.6; }
</style>
