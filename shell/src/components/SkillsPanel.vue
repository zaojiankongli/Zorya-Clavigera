<script setup lang="ts">
import { computed } from "vue";
import type { SkillCapability, SkillCompetence, SkillLimit } from "../composables/useCompanion";

const props = defineProps<{
  skills: SkillCapability[];
  error: string;
  setEnabled: (skillId: string, enabled: boolean) => Promise<unknown>;
  remove: (skillId: string) => Promise<unknown>;
  explain: (skillId: string) => Promise<SkillLimit | null>;
  limits: Record<string, SkillLimit | undefined>;
  limitError: string;
  readCompetence: (skillId: string) => Promise<SkillCompetence | null>;
  competences: Record<string, SkillCompetence | undefined>;
  competenceError: string;
}>();

// The ledger key is `skill:<id>`; the id is what a person recognises and what
// every command takes, so the prefix is stripped for display only.
const skillId = (c: SkillCapability) => c.name.replace(/^skill:/, "");

// Two independent Core gates, shown as two separate words. Collapsing them into
// one "on/off" would hide the state this whole slice exists to make visible:
// enabled but never practised.
function stateLabel(c: SkillCapability) {
  if (c.status !== "enabled") return "已停用";
  if (c.can_claim) return "可以帮上忙";
  if (c.confidence === null) return "还没试过";
  return "还在练习";
}

function stateClass(c: SkillCapability) {
  if (c.status !== "enabled") return "off";
  return c.can_claim ? "ready" : "learning";
}

// `null` is "never measured", not zero. Rendering it as 0% would be a claim she
// has failed, which Core deliberately does not make.
const confidenceLabel = (c: SkillCapability) =>
  c.confidence === null ? "未测过" : `${Math.round(c.confidence * 100)}%`;

const hasSkills = computed(() => props.skills.length > 0);

// The record behind a verdict: "3 successes, 1 failure, last checked …".
//
// Rendered from Core's counts, never recomputed here. A surface that derived
// "practising" from its own arithmetic would be a second verdict that can
// disagree with the one it sits next to.
//
// `unavailable_fields` is shown as a plain sentence rather than dropped: Core's
// schema cannot represent `calibration_error` or `known_limits`, and quietly
// omitting them would read as "checked, nothing to report". Saying "这三项这个版本
// 还测不了" is the honest version.
const unavailableNote = (c: SkillCompetence) =>
  c.unavailable_fields.length
    ? `这个版本还测不了：${c.unavailable_fields.join("、")}`
    : "";

const trialSummary = (c: SkillCompetence) =>
  c.trial_count === 0
    ? "一次都没试过"
    : `试过 ${c.trial_count} 次：成 ${c.success_count} / 败 ${c.failure_count} / 半 ${c.partial_success_count}`;

const verifiedLabel = (c: SkillCompetence) =>
  c.last_verified_at === null ? "还没验证过" : `上次验证 ${c.last_verified_at}`;
</script>

<template>
  <section class="skills-card" aria-label="她会做的事">
    <header class="skills-head">
      <div>
        <h3>她会做的事</h3>
        <p class="skills-sub">她学会之后存在本机。你可以让她停用，或者删掉。</p>
      </div>
    </header>

    <p v-if="error" class="skills-error">{{ error }}</p>

    <p v-else-if="!hasSkills" class="skills-empty">
      还没有学会什么。等她和你一起把事情做顺了，会把步骤记在这里。
    </p>

    <ul v-else class="skills-list">
      <li v-for="c in skills" :key="c.capability_id" class="skills-row">
        <div class="skills-main">
          <span class="skills-name">{{ skillId(c) }}</span>
          <span class="skills-state" :class="stateClass(c)">{{ stateLabel(c) }}</span>
        </div>
        <div class="skills-meta">
          <span>把握 {{ confidenceLabel(c) }}</span>
          <span>风险 {{ c.risk }}</span>
          <span>v{{ c.version }}</span>
        </div>
        <div class="skills-actions">
          <button
            v-if="!c.can_claim"
            class="skills-button"
            :aria-expanded="limits[skillId(c)] ? 'true' : 'false'"
            @click="explain(skillId(c))"
          >
            为什么
          </button>
          <button
            class="skills-button"
            data-action="record"
            :aria-expanded="competences[skillId(c)] ? 'true' : 'false'"
            @click="readCompetence(skillId(c))"
          >
            记录
          </button>
          <button
            class="skills-button"
            :aria-pressed="c.status === 'enabled'"
            @click="setEnabled(skillId(c), c.status !== 'enabled')"
          >
            {{ c.status === "enabled" ? "停用" : "启用" }}
          </button>
          <button class="skills-button danger" @click="remove(skillId(c))">删除</button>
        </div>

        <!-- Her own sentence about why she can't claim it. Rendered from Core's
             `detail` rather than re-derived here: the surface must not compute a
             second verdict that could disagree with the one it is explaining. -->
        <p v-if="limits[skillId(c)]" class="skills-why" :data-reason="limits[skillId(c)]!.reason">
          {{ limits[skillId(c)]!.detail }}
        </p>

        <!-- The counts behind the verdict, from Core. `data-trials` is the stable
             hook the e2e asserts on; the visible text is for the user. -->
        <div
          v-if="competences[skillId(c)]"
          class="skills-record"
          :data-trials="competences[skillId(c)]!.trial_count"
          :data-measured="competences[skillId(c)]!.measured ? 'true' : 'false'"
        >
          <p class="skills-record-line">{{ trialSummary(competences[skillId(c)]!) }}</p>
          <p class="skills-record-line">{{ verifiedLabel(competences[skillId(c)]!) }}</p>
          <p
            v-if="unavailableNote(competences[skillId(c)]!)"
            class="skills-record-gap"
          >{{ unavailableNote(competences[skillId(c)]!) }}</p>
        </div>
      </li>
    </ul>

    <p v-if="limitError" class="skills-error">{{ limitError }}</p>
    <p v-if="competenceError" class="skills-error">{{ competenceError }}</p>
  </section>
</template>

<style scoped>
.skills-card {
  background: var(--surface, #fff);
  border: 1px solid var(--border, #e6e2dc);
  border-radius: 14px;
  padding: 16px 18px;
  margin-bottom: 12px;
}
.skills-head h3 { margin: 0 0 2px; font-size: 15px; }
.skills-sub { margin: 0; font-size: 12px; color: var(--muted, #8a8580); }
.skills-empty, .skills-error { margin: 10px 0 0; font-size: 13px; color: var(--muted, #8a8580); }
.skills-error { color: #b4453c; }
.skills-list { list-style: none; margin: 12px 0 0; padding: 0; display: grid; gap: 10px; }
.skills-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  padding: 10px 12px;
  border: 1px solid var(--border, #e6e2dc);
  border-radius: 10px;
}
.skills-main { display: flex; align-items: center; gap: 8px; flex: 1 1 160px; }
.skills-name { font-size: 14px; font-weight: 600; }
.skills-state { font-size: 12px; padding: 1px 8px; border-radius: 999px; }
.skills-state.ready { background: #e6f4ea; color: #2b6b3f; }
.skills-state.learning { background: #fdf3e2; color: #8a6320; }
.skills-state.off { background: #f0eeea; color: #7c7770; }
.skills-meta { display: flex; gap: 12px; font-size: 12px; color: var(--muted, #8a8580); }
.skills-actions { display: flex; gap: 6px; }
.skills-button {
  font-size: 12px;
  padding: 4px 10px;
  border: 1px solid var(--border, #e6e2dc);
  background: transparent;
  border-radius: 8px;
  cursor: pointer;
}
.skills-button:hover { background: #f6f4f1; }
.skills-button.danger { color: #b4453c; }
/* Full-width second line inside the row, so the reason reads as part of the
   skill rather than as a floating message about the whole panel. */
.skills-why {
  flex: 1 1 100%;
  margin: 0;
  padding-top: 6px;
  border-top: 1px dashed var(--border, #e6e2dc);
  font-size: 12px;
  color: var(--muted, #8a8580);
}
/* The record block: counts, not a verdict. Kept visually distinct from
   `.skills-why` (dashed top border) because one is Core's sentence and the other
   is raw evidence -- they must not read as the same kind of statement. */
.skills-record {
  flex: 1 1 100%;
  padding-top: 6px;
  border-top: 1px solid var(--border, #e6e2dc);
  font-size: 12px;
  color: var(--muted, #8a8580);
}
.skills-record-line { margin: 0; }
/* The unmeasurable fields. Deliberately not styled as a warning: it is a
   limitation of this build, not a problem with this skill. */
.skills-record-gap {
  margin: 2px 0 0;
  font-size: 11px;
  color: #9a958e;
}
</style>
