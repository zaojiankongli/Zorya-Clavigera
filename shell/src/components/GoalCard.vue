<script setup lang="ts">
// Goals (11.5): the shell's window onto Core's goal lifecycle.
//
// WHY THIS EXISTS
// ---------------
// Core has had goal.propose / goal.accept / goal.explain over IPC since the
// goals slice landed, and the shell used NONE of it. Everything she proposes and
// everything she is busy with was therefore invisible: the user could not accept
// a proposal (the store refuses criterion-free ones, so a proposal the user
// cannot see is a proposal that can never be accepted) and could not ask why she
// is on something. The plan already flags this as 「壳侧无提案 UI / 壳侧无解释 UI」.
//
// The card is deliberately small and only appears when there is something to say:
// a permanent empty panel would be noise in a chat column.
//
// WHAT IS SHOWN
// -------------
// * 她的提议 (status=candidate): title, the success criterion (the thing that
//   makes it checkable), and 采纳 -- the only action the store allows, because
//   accepting without a criterion is refused by the store itself.
// * 正在推进 (status=active): title, kind/owner, and 为什么 -- §14's explanation:
//   the goal, the ancestor chain that justifies it, and the next concrete step.
// * A failure says so. A stale list next to an 采纳 button is not an honest
//   answer, so goalError is rendered instead of the old rows.
import { computed } from "vue";
import type { GoalExplanation, GoalRow } from "../composables/useCompanion";

const props = defineProps<{
  goals: GoalRow[];
  proposals: GoalRow[];
  explanation: GoalExplanation | null;
  explained: boolean;
  busy: boolean;
  error: string;
  accept: (goalId: string) => void;
  explain: (goalId?: string) => void;
}>();

const KIND_TEXT: Record<string, string> = {
  value: "方向",
  project: "共同项目",
  task: "这件事",
  habit: "习惯",
};

function kindText(kind?: string): string {
  return (kind && KIND_TEXT[kind]) || "目标";
}

function ownerText(owner?: string): string {
  if (owner === "user") return "你的";
  if (owner === "companion") return "她的";
  if (owner === "shared") return "共同的";
  return "";
}

const lineage = computed(() => props.explanation?.lineage ?? []);
const nextStep = computed(() => props.explanation?.next_step ?? null);
const explainedGoal = computed(() => props.explanation?.goal ?? null);
</script>

<template>
  <section
    class="goal-card"
    data-testid="goal-card"
    :data-active="goals.length"
    :data-proposals="proposals.length"
    aria-label="目标"
  >
    <header class="goal-head">
      <span class="goal-title">目标</span>
      <button
        v-if="goals.length"
        class="icon-button ghost goal-why"
        type="button"
        title="她现在在忙什么，为什么是这个"
        aria-label="解释当前目标"
        :disabled="busy"
        data-testid="goal-explain"
        @click="explain()"
      >为什么</button>
    </header>

    <p v-if="error" class="goal-error" role="status" data-testid="goal-error">{{ error }}</p>

    <ul v-if="proposals.length" class="goal-list" data-testid="goal-proposals">
      <li v-for="proposal in proposals" :key="proposal.goal_id" class="goal-item proposal">
        <p class="goal-item-title">她想：{{ proposal.title }}</p>
        <p v-if="proposal.success_criteria" class="goal-criterion">
          算完成的条件：{{ proposal.success_criteria }}
        </p>
        <button
          class="goal-accept"
          type="button"
          :disabled="busy"
          data-testid="goal-accept"
          @click="accept(proposal.goal_id)"
        >采纳</button>
      </li>
    </ul>

    <ul v-if="goals.length" class="goal-list" data-testid="goal-list">
      <li v-for="goal in goals" :key="goal.goal_id" class="goal-item">
        <p class="goal-item-title">
          {{ kindText(goal.kind) }}：{{ goal.title }}
          <span v-if="ownerText(goal.owner)" class="goal-owner">{{ ownerText(goal.owner) }}</span>
        </p>
        <!-- Each goal explains ITSELF. The header button explains "what she is on
             now", which is a different question: an accepted goal is ours but not
             yet the one she is working on. -->
        <button
          class="goal-why-row"
          type="button"
          :disabled="busy"
          data-testid="goal-explain-row"
          @click="explain(goal.goal_id)"
        >为什么是这件事</button>
      </li>
    </ul>

    <div v-if="explained" class="goal-explanation" data-testid="goal-explanation">
      <p v-if="explainedGoal" class="goal-item-title">她在推进：{{ explainedGoal.title }}</p>
      <p v-if="lineage.length" class="goal-lineage">
        因为：{{ lineage.map((l) => l.title).join(" → ") }}
      </p>
      <p v-if="nextStep" class="goal-next">
        下一步：{{ nextStep.title || nextStep.body || "（未写下来）" }}
      </p>
      <p v-if="!explainedGoal && !lineage.length && !nextStep" class="goal-quiet">
        她现在没有正在推进的目标。
      </p>
    </div>
  </section>
</template>

<style scoped>
.goal-card { margin: 0 0 14px; padding: 12px 14px; border: 1px solid var(--line); border-radius: 14px; background: var(--surface); }
.goal-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.goal-title { font-size: 12px; color: var(--muted); letter-spacing: 1px; }
.goal-why { font-size: 12px; }
.goal-list { list-style: none; margin: 10px 0 0; padding: 0; display: grid; gap: 8px; }
.goal-item { padding: 9px 11px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface-2, var(--surface)); }
.goal-item.proposal { border-color: var(--accent); }
.goal-item-title { margin: 0; font-size: 13px; line-height: 1.6; }
.goal-owner { margin-left: 6px; font-size: 11px; color: var(--muted); }
.goal-criterion { margin: 4px 0 0; font-size: 12px; color: var(--muted); }
.goal-accept { margin-top: 8px; font-size: 12px; padding: 4px 12px; border-radius: 999px; border: 1px solid var(--accent); background: transparent; color: var(--accent-strong); cursor: pointer; }
.goal-why-row { margin-top: 6px; font-size: 11px; padding: 3px 10px; border-radius: 999px; border: 1px solid var(--line); background: transparent; color: var(--muted); cursor: pointer; }
.goal-why-row:disabled { opacity: .5; cursor: default; }
.goal-accept:disabled { opacity: .5; cursor: default; }
.goal-error { margin: 8px 0 0; color: #b3261e; font-size: 12px; }
.goal-explanation { margin: 10px 0 0; padding-top: 9px; border-top: 1px dashed var(--line); }
.goal-lineage, .goal-next, .goal-quiet { margin: 4px 0 0; font-size: 12px; color: var(--muted); line-height: 1.6; }
</style>
