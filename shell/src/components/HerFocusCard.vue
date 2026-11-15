<script setup lang="ts">
import { computed } from "vue";
import { Compass } from "@lucide/vue";
import type { GoalRow } from "../composables/useCompanion";

// 「她现在在忙这些」：她**自己**的目标，和她**自己**项目的下一步。
//
// 里面每一句都是她写下的字（目标标题、步骤文字），不是系统替她总结的话——所以
// 这张卡只做一件事：把散在三个面板里的事实收到一处，让人一眼看到她在忙什么。
//
// 她没什么在忙的时候，这张卡**不出现**（安静是正常态）。
const props = defineProps<{
  goals: GoalRow[];
  nextSteps: { project_id: string; title: string; text: string; waiting_on?: string }[];
  questions?: { project_id: string; project_title: string; question: string }[];
  // What she has not finished: her OWN half-written drafts (P-56). The text is
  // hers; a draft that can no longer be read says so, because a blank line
  // would read as "she wrote nothing" (the P-43 lesson).
  impulses?: { thought_id: string; content: string; readable: boolean }[];
  error?: string;
}>();

const empty = computed(
  () =>
    props.goals.length === 0 &&
    props.nextSteps.length === 0 &&
    (props.questions?.length ?? 0) === 0 &&
    (props.impulses?.length ?? 0) === 0,
);
</script>

<template>
  <section v-if="!empty || error" class="focus-card" data-testid="her-focus">
    <p v-if="error" class="focus-error" data-testid="her-focus-error">{{ error }}</p>
    <p class="focus-title"><Compass :size="14" /> 她现在在忙这些</p>
    <ul class="focus-list">
      <li v-for="goal in goals" :key="goal.goal_id" class="focus-item">
        <span class="focus-label">目标</span>
        <span class="focus-text">{{ goal.title }}</span>
      </li>
      <li v-for="step in nextSteps" :key="step.project_id" class="focus-item">
        <!-- A step that is waiting on the PERSON is the one row on this card
             they can act on. Saying so is not a claim about her: it is Core's own
             waiting_on (goals-life §10: 需要用户选择时进入 waiting，不替用户决定). -->
        <span class="focus-label" :data-waiting="step.waiting_on === 'user' ? 'user' : ''">{{
          step.waiting_on === "user" ? "等你回话" : "下一步"
        }}</span>
        <span class="focus-text">{{ step.title }}：{{ step.text }}</span>
      </li>
    </ul>
    <!-- What she is still wondering about: the questions SHE wrote in her own
         reading notes. Never composed here. -->
    <ul v-if="questions && questions.length" class="focus-list focus-questions">
      <li v-for="item in questions" :key="item.project_id" class="focus-item">
        <span class="focus-label">还想知道</span>
        <span class="focus-text">{{ item.question }}</span>
      </li>
    </ul>
    <!-- What she has not finished: the drafts SHE wrote and got cut off
         (P-56). Read back from Core, never composed here. -->
    <ul v-if="impulses && impulses.length" class="focus-list focus-impulses">
      <li v-for="item in impulses" :key="item.thought_id" class="focus-item">
        <span class="focus-label">没写完</span>
        <span class="focus-text">{{ item.readable ? item.content : "那句已经不能看了" }}</span>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.focus-card { border: 1px solid var(--line-soft); border-radius: 12px; background: var(--surface-soft); margin-bottom: 12px; padding: 9px 13px; flex: none; box-shadow: var(--shadow-0); }
.focus-title { display: flex; align-items: center; gap: 6px; margin: 0 0 6px; font-size: 12px; color: var(--muted); }
.focus-list { margin: 0; padding: 0; list-style: none; display: grid; gap: 4px; }
.focus-item { display: flex; align-items: baseline; gap: 6px; font-size: 12px; line-height: 1.6; }
.focus-label { flex: none; font-size: 10px; color: var(--muted); border: 1px solid var(--line-soft); border-radius: 6px; padding: 0 5px; background: var(--surface-raised); }
/* 等你回话：琥珀色标出需要用户回应的那一行 */
.focus-label[data-waiting="user"] { color: var(--amber-strong); border-color: var(--amber-line); background: var(--amber-soft); }
.focus-text { min-width: 0; overflow-wrap: anywhere; }
.focus-questions { margin-top: 6px; padding-top: 6px; border-top: 1px dashed var(--line-strong); }
.focus-impulses { margin-top: 6px; padding-top: 6px; border-top: 1px dashed var(--line-strong); }
.focus-error { margin: 0 0 6px; font-size: 11px; color: var(--danger, #b3261e); }
</style>
