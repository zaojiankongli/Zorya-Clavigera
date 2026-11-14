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
import { computed, ref } from "vue";
import type { GoalExplanation, GoalRow } from "../composables/useCompanion";

const props = defineProps<{
  goals: GoalRow[];
  proposals: GoalRow[];
  completed: GoalRow[];
  // Goals that were given up on, with the reason. They left the working list
  // but they did not vanish: a fact with a name attached is still a fact.
  abandoned: GoalRow[];
  explanation: GoalExplanation | null;
  explained: boolean;
  busy: boolean;
  error: string;
  accept: (goalId: string) => void;
  explain: (goalId?: string) => void;
  create: (title: string, kind: string) => void;
  complete: (goalId: string) => void;
  pause: (goalId: string) => void;
  abandon: (goalId: string, reason: string) => void;
  ownerFilter: "all" | "user" | "companion" | "shared";
  setOwnerFilter: (owner: "all" | "user" | "companion" | "shared") => void;
}>();

// Core's real vocabulary is the §3 ladder (value / development / project / activity).
// The first version of this card invented task/habit, which Core never writes, so a
// growth-direction goal would have been labelled with a word the store does not know.
const KIND_TEXT: Record<string, string> = {
  value: "长期方向",
  development: "成长方向",
  project: "一起做成的事",
  activity: "眼下这件事",
};

// The same ladder, as the choices a person can pick when setting a goal.
const KIND_CHOICES: { value: string; label: string }[] = [
  { value: "project", label: "一起做成的事" },
  { value: "activity", label: "眼下这件事" },
  { value: "development", label: "成长方向" },
  { value: "value", label: "长期方向" },
];

function kindText(kind?: string): string {
  return (kind && KIND_TEXT[kind]) || "目标";
}

function ownerText(owner?: string): string {
  if (owner === "user") return "你的";
  if (owner === "companion") return "她的";
  if (owner === "shared") return "共同的";
  return "";
}

// §3's separation, made visible: the three owners are three lists, not one
// to-do list with a name in front of it.
const OWNER_SEGMENTS: { value: "all" | "user" | "companion" | "shared"; label: string }[] = [
  { value: "all", label: "全部" },
  { value: "user", label: "你的" },
  { value: "companion", label: "她的" },
  { value: "shared", label: "共同的" },
];

// Giving up on a goal asks for a reason FIRST: Core refuses an abandoned goal
// without one (§4: a failure and an abandonment both carry a reason, so a goal
// may not be pretended -- and the shell must not pretend the reason is optional).
const abandoningGoalId = ref<string | null>(null);
const abandonReason = ref("");
// P-180: the 最近做完 line used to be every finished title joined by 、 -- unbounded,
// and with no dates, so recent was unreadable. Show the three newest with their day
// and say how many more there are (the same discipline as the other truncated lists).
const COMPLETED_SHOWN = 3;
const completedShown = computed(() => (props.completed ?? []).slice(0, COMPLETED_SHOWN));
const completedMore = computed(() =>
  Math.max(0, (props.completed?.length ?? 0) - COMPLETED_SHOWN),
);
const completedTitle = computed(() => (props.completed ?? []).map((g) => g.title).join("、"));
// P-199: which finished goal has its record open. One at a time: this is a look-back, not
// a second list.
const doneOpen = ref<string | null>(null);
function toggleDone(id: string) {
  doneOpen.value = doneOpen.value === id ? null : id;
}

// P-181: the same treatment for the ones given up on. That list was also
// unbounded and undated, so 已放弃 read as a wall of titles with no sense of
// when -- and a reason nobody can date is a reason nobody can check.
const abandonedShown = computed(() => (props.abandoned ?? []).slice(0, COMPLETED_SHOWN));
const abandonedMore = computed(() =>
  Math.max(0, (props.abandoned?.length ?? 0) - COMPLETED_SHOWN),
);
const abandonedTitle = computed(() =>
  (props.abandoned ?? []).map((g) => g.title).join("、"),
);

function doneDay(goal: { updated_at?: string }): string {
  const stamp = goal.updated_at;
  if (!stamp) return "";
  // Core stamps are ISO; slicing keeps this free of a date library and cannot
  // be wrong about the local zone the way a Date() conversion could be.
  const day = stamp.slice(5, 10);
  return day ? "（" + day + "）" : "";
}


function toggleAbandon(goalId: string) {
  abandoningGoalId.value = abandoningGoalId.value === goalId ? null : goalId;
  abandonReason.value = "";
}
function submitAbandon(goalId: string) {
  const reason = abandonReason.value.trim();
  if (!reason) return;
  props.abandon(goalId, reason);
  abandoningGoalId.value = null;
  abandonReason.value = "";
}

const lineage = computed(() => props.explanation?.lineage ?? []);
const nextStep = computed(() => props.explanation?.next_step ?? null);
const explainedGoal = computed(() => props.explanation?.goal ?? null);

// The create form. A goal the USER states goes straight to active (Core's
// goal.create is the fast path and asks for no criterion); the criterion is
// only required on the candidate edge, which is where HER proposals live.
const creating = ref(false);
const draftTitle = ref("");
const draftKind = ref("project");
function toggleCreate() {
  creating.value = !creating.value;
  if (!creating.value) draftTitle.value = "";
}
function submitCreate() {
  const title = draftTitle.value.trim();
  if (!title) return;
  props.create(title, draftKind.value);
  draftTitle.value = "";
  creating.value = false;
}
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
      <div class="goal-segments" role="group" aria-label="按归属筛选目标">
        <button
          v-for="segment in OWNER_SEGMENTS"
          :key="segment.value"
          class="goal-segment"
          type="button"
          :class="{ active: ownerFilter === segment.value }"
          :aria-pressed="ownerFilter === segment.value"
          :data-testid="'goal-owner-' + segment.value"
          @click="setOwnerFilter(segment.value)"
        >{{ segment.label }}</button>
      </div>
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
    <!-- Empty state is ONE line on purpose. Measured 2026-07-20: a card that is
         always on screen pushed the composer out of reach -- the send button ended
         up under the footer on the desktop journey and below the fold on the
         mobile one. A chat column that cannot reach its own send button is a
         broken chat column. -->
    <p v-if="!goals.length && !proposals.length" class="goal-empty" data-testid="goal-empty">
      还没有目标 · 写下你想一起做成的事
    </p>

    <div class="goal-create">
      <button
        v-if="!creating"
        class="goal-add"
        type="button"
        data-testid="goal-create-open"
        @click="toggleCreate"
      >＋ 设定一个目标</button>
      <template v-else>
        <input
          v-model="draftTitle"
          class="goal-input"
          type="text"
          maxlength="120"
          placeholder="想一起做成的事…"
          aria-label="目标"
          data-testid="goal-create-title"
          @keyup.enter="submitCreate"
        />
        <select v-model="draftKind" class="goal-kind" aria-label="目标类型" data-testid="goal-create-kind">
          <option v-for="choice in KIND_CHOICES" :key="choice.value" :value="choice.value">{{ choice.label }}</option>
        </select>
        <button
          class="goal-accept"
          type="button"
          :disabled="busy || !draftTitle.trim()"
          data-testid="goal-create-submit"
          @click="submitCreate"
        >设定</button>
        <button class="goal-cancel" type="button" @click="toggleCreate">先不</button>
      </template>
    </div>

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
          <span v-if="goal.status === 'paused'" class="goal-state">已放一放</span>
        <!-- P-176: a plan with a shape. Absent numbers render nothing: "no plan" is
             not "0 of 0 steps finished", and a card must not invent arithmetic. -->
        <span
          v-if="(goal.steps_total ?? 0) > 0"
          class="goal-progress"
          data-testid="goal-progress"
        >第 {{ goal.steps_done ?? 0 }}/{{ goal.steps_total }} 步</span>
        </p>
        <!-- The criterion is what makes 「做完了」 checkable, so it has to stay
             visible AFTER 采纳 too -- on the proposal card alone it disappeared
             exactly when the person was about to decide whether the goal was
             done (P-140). -->
        <p v-if="goal.success_criteria" class="goal-criterion" data-testid="goal-criterion">
          算完成的条件：{{ goal.success_criteria }}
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
        <!-- A goal that can never be finished is a wish. Core's own rule is that a
             goal may not be "pretended complete" -- but the USER saying "this one
             is done" is a fact only they can know, and set_goal_status asks for a
             reason only when a goal FAILS or is ABANDONED. -->
        <button
          class="goal-why-row"
          type="button"
          :disabled="busy"
          data-testid="goal-complete"
          @click="complete(goal.goal_id)"
        >做完了</button>
        <button
          v-if="goal.status !== 'paused'"
          class="goal-why-row"
          type="button"
          :disabled="busy"
          data-testid="goal-pause"
          @click="pause(goal.goal_id)"
        >先放一放</button>
        <!-- Giving up on a goal. It asks for a reason because Core insists on
             one: a goal that was given up on is a fact, and a fact without a
             reason is indistinguishable from work still in progress. -->
        <button
          class="goal-why-row"
          type="button"
          :disabled="busy"
          data-testid="goal-abandon"
          @click="toggleAbandon(goal.goal_id)"
        >放弃</button>
        <template v-if="abandoningGoalId === goal.goal_id">
          <input
            v-model="abandonReason"
            class="goal-input"
            type="text"
            maxlength="120"
            placeholder="为什么放弃这件事…"
            aria-label="放弃的原因"
            data-testid="goal-abandon-reason"
            @keyup.enter="submitAbandon(goal.goal_id)"
          />
          <button
            class="goal-accept"
            type="button"
            :disabled="busy || !abandonReason.trim()"
            data-testid="goal-abandon-submit"
            @click="submitAbandon(goal.goal_id)"
          >确认放弃</button>
          <button class="goal-cancel" type="button" @click="toggleAbandon(goal.goal_id)">先不</button>
        </template>
      </li>
    </ul>

    <!-- Finished goals leave the working list, but they must not vanish: a click on
         做完了 that empties the screen reads as "the app swallowed it". -->
    <p v-if="completed.length" class="goal-done" data-testid="goal-completed">
      <span :title="completedTitle">
        最近做完：<span
          v-for="(goal, index) in completedShown"
          :key="goal.goal_id"
        >{{ index ? "、" : "" }}<button
          type="button"
          class="goal-done-link"
          data-testid="goal-done-open"
          @click="toggleDone(goal.goal_id)"
        >{{ goal.title }}</button><span class="goal-done-day">{{ doneDay(goal) }}</span></span>
        <span v-if="completedMore"> 等 {{ completedMore }} 件</span>
      </span>
      <!-- P-199: 「做完了」不该只是一行字。点开它，看它是什么时候做完的、当初算完成的条件是什么。 -->
      <span v-if="doneOpen" class="goal-done-record" data-testid="goal-done-record">
        <template v-for="goal in completed" :key="goal.goal_id">
          <span v-if="goal.goal_id === doneOpen" class="goal-done-record-row">
            <span>{{ goal.title }}</span>
            <span class="goal-done-day">做完于 {{ doneDay(goal) }}</span>
            <span v-if="goal.success_criteria" class="goal-done-day" data-testid="goal-done-criterion">
              当时的条件：{{ goal.success_criteria }}
            </span>
            <span v-else class="goal-done-day">当时没有写下完成的条件。</span>
          </span>
        </template>
      </span>
    </p>

    <!-- The same for the ones given up on -- and the reason travels with them,
         because a reason nobody can see is a reason nobody gave. -->
    <p v-if="abandoned.length" class="goal-done" data-testid="goal-abandoned">
      <span :title="abandonedTitle">
        <span
          v-for="goal in abandonedShown"
          :key="goal.goal_id"
          class="goal-abandoned-row"
        >已放弃：{{ goal.title }}<span class="goal-done-day">{{ doneDay(goal) }}</span>
          <span v-if="goal.reason"> —— {{ goal.reason }}</span></span>
        <span v-if="abandonedMore"> 等 {{ abandonedMore }} 件</span>
      </span>
    </p>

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
.goal-card { flex: none; margin: 0 0 10px; padding: 10px 12px; border: 1px solid var(--line-soft); border-radius: 14px; background: var(--surface-raised); box-shadow: var(--shadow-0); }
.goal-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.goal-title { font-size: 12px; color: var(--muted); letter-spacing: 1px; }
.goal-segments { display: flex; gap: 4px; }
.goal-segment { font-size: 11px; padding: 2px 8px; border-radius: 999px; border: 1px solid var(--line-soft); background: transparent; color: var(--muted); cursor: pointer; }
.goal-segment.active { border-color: var(--accent); color: var(--accent-strong); background: var(--accent-soft); }
.goal-why { font-size: 12px; }
.goal-list { list-style: none; margin: 10px 0 0; padding: 0; display: grid; gap: 8px; }
.goal-item { padding: 9px 11px; border: 1px solid var(--line-soft); border-radius: 10px; background: var(--surface-soft); }
.goal-item.proposal { border-color: var(--accent-line); background: var(--accent-faint); }
.goal-item-title { margin: 0; font-size: 13px; line-height: 1.6; }
.goal-owner { margin-left: 6px; font-size: 11px; color: var(--muted); }
.goal-done-day { color: var(--muted); font-size: 11px; }
.goal-done-link { font: inherit; font-size: 12px; padding: 0; border: 0; background: transparent; color: inherit; text-decoration: underline dotted; cursor: pointer; }
.goal-done-record { display: block; margin-top: 4px; }
.goal-done-record-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: baseline; }
.goal-state { margin-left: 6px; font-size: 11px; color: var(--muted); border: 1px solid var(--line-soft); border-radius: 999px; padding: 0 6px; background: var(--surface-raised); }
.goal-criterion { margin: 4px 0 0; font-size: 12px; color: var(--muted); }
.goal-accept { margin-top: 8px; font-size: 12px; padding: 4px 12px; border-radius: 999px; border: 1px solid var(--accent-line); background: var(--surface-raised); color: var(--accent-strong); cursor: pointer; }
.goal-accept:hover:not(:disabled) { background: var(--accent-soft); border-color: var(--accent); }
.goal-why-row { margin-top: 6px; font-size: 11px; padding: 3px 10px; border-radius: 999px; border: 1px solid var(--line-soft); background: transparent; color: var(--muted); cursor: pointer; }
.goal-why-row:disabled { opacity: .5; cursor: default; }
.goal-accept:disabled { opacity: .5; cursor: default; }
.goal-error { margin: 8px 0 0; color: var(--danger); font-size: 12px; }
.goal-create { margin-top: 6px; display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.goal-empty { margin: 6px 0 0; font-size: 11px; color: var(--muted); line-height: 1.4; }
.goal-done { margin: 8px 0 0; font-size: 11px; color: var(--muted); line-height: 1.5; }
.goal-add { font-size: 12px; padding: 4px 10px; border-radius: 999px; border: 1px dashed var(--line-strong); background: transparent; color: var(--muted); cursor: pointer; }
.goal-add:hover { color: var(--accent-strong); border-color: var(--accent); }
.goal-input { flex: 1 1 160px; min-width: 120px; font-size: 12px; padding: 5px 9px; border-radius: 8px; border: 1px solid var(--line-soft); background: var(--surface-raised); color: var(--ink); }
.goal-kind { font-size: 12px; padding: 5px 7px; border-radius: 8px; border: 1px solid var(--line-soft); background: var(--surface-raised); color: var(--ink); }
.goal-cancel { font-size: 12px; padding: 4px 8px; border: 0; background: transparent; color: var(--muted); cursor: pointer; }
.goal-explanation { margin: 10px 0 0; padding-top: 9px; border-top: 1px dashed var(--line-strong); }
.goal-lineage, .goal-next, .goal-quiet { margin: 4px 0 0; font-size: 12px; color: var(--muted); line-height: 1.6; }
</style>
