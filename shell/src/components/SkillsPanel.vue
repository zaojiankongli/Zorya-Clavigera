<script setup lang="ts">
import { computed, ref } from "vue";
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

// Which row is currently asking "are you sure?".
//
// One id, not a set: only one deletion can be in flight from this panel, and a
// second row's pending state would be meaningless if it survived the first
// confirmation. Starting a confirm on another row replaces it.
const confirming = ref<string | null>(null);

function askDelete(id: string) {
  confirming.value = id;
}

function cancelDelete() {
  confirming.value = null;
}

async function confirmDelete(id: string) {
  // Clear first: if `remove` throws, the row must not stay in a state where the
  // warn button looks clickable but the list has already been re-read.
  confirming.value = null;
  return props.remove(id);
}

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

// Which limits currently apply to this skill, straight from Core.
//
// Rendered as Core's identifiers, not translated into this file's own words: the
// set is closed and owned by the ledger, and a second vocabulary in the surface
// is exactly how the two come to disagree. An EMPTY list is a measurement ("no
// limit applies"), not an absence, so the two cases must read differently --
// otherwise "she is fully capable" and "nothing was checked" look identical.
const limitsLabel = (c: SkillCompetence) =>
  c.known_limits.length
    ? `当前限制：${c.known_limits.join("、")}`
    : "当前没有限制";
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
          <button
            v-if="confirming !== skillId(c)"
            class="skills-button danger"
            data-action="delete"
            @click="askDelete(skillId(c))"
          >
            删除
          </button>
          <!--
            Two-step delete. `skill.delete` is not a hide: Core removes the
            SKILL.md, the capability row, every trial and the competence profile
            (ipc/handlers/inner.py `skill_delete` + skills.py
            `retire_skill_capability`). There is no undo, and the evidence is
            what makes a skill claimable again -- so one click must not be
            enough. The confirm button names what is lost rather than saying
            "确定吗", and the first button is replaced rather than added so a
            double-click on the same spot cannot delete.
          -->
          <template v-else>
            <button
              class="skills-button danger"
              data-action="delete-confirm"
              @click="confirmDelete(skillId(c))"
            >
              确认删除？
            </button>
            <button class="skills-button" data-action="delete-cancel" @click="cancelDelete()">
              取消
            </button>
          </template>
        </div>

        <p v-if="confirming === skillId(c)" class="skills-delete-warning">
          删掉之后，她练过的记录和把握也会一起消失，不能撤销。
        </p>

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
          :data-limits="competences[skillId(c)]!.known_limits.length"
        >
          <p class="skills-record-line">{{ trialSummary(competences[skillId(c)]!) }}</p>
          <p class="skills-record-line">{{ verifiedLabel(competences[skillId(c)]!) }}</p>
          <p
            class="skills-record-line"
            :class="{ 'skills-record-clear': !competences[skillId(c)]!.known_limits.length }"
          >{{ limitsLabel(competences[skillId(c)]!) }}</p>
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
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 16px 18px;
  margin-bottom: 12px;
}
.skills-head h3 { margin: 0 0 2px; font-size: 15px; }
.skills-sub { margin: 0; font-size: 12px; color: var(--muted); }
.skills-empty, .skills-error { margin: 10px 0 0; font-size: 13px; color: var(--muted); }
.skills-error { color: var(--danger); }
.skills-list { list-style: none; margin: 12px 0 0; padding: 0; display: grid; gap: 10px; }
.skills-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: 10px;
}
.skills-main { display: flex; align-items: center; gap: 8px; flex: 1 1 160px; }
.skills-name { font-size: 14px; font-weight: 600; }
.skills-state { font-size: 12px; padding: 1px 8px; border-radius: 999px; }
.skills-state.ready { background: var(--success-soft); color: var(--success); }
.skills-state.learning { background: var(--warning-soft); color: var(--warning); }
.skills-state.off { background: var(--surface-soft); color: var(--muted); }
.skills-meta { display: flex; gap: 12px; font-size: 12px; color: var(--muted); }
.skills-actions { display: flex; gap: 6px; }
.skills-button {
  font-size: 12px;
  padding: 4px 10px;
  border: 1px solid var(--border);
  background: transparent;
  border-radius: 8px;
  cursor: pointer;
}
.skills-button:hover { background: var(--accent-faint); }
.skills-button.danger { color: var(--danger); }
/* Full-width second line inside the row, so the reason reads as part of the
   skill rather than as a floating message about the whole panel. */
.skills-why {
  flex: 1 1 100%;
  margin: 0;
  padding-top: 6px;
  border-top: 1px dashed var(--border);
  font-size: 12px;
  color: var(--muted);
}
/* The record block: counts, not a verdict. Kept visually distinct from
   `.skills-why` (dashed top border) because one is Core's sentence and the other
   is raw evidence -- they must not read as the same kind of statement. */
.skills-record {
  flex: 1 1 100%;
  padding-top: 6px;
  border-top: 1px solid var(--border);
  font-size: 12px;
  color: var(--muted);
}
.skills-record-line { margin: 0; }
/* "No limit applies" is good news and must LOOK different from a list of limits.
   Same colour as a healthy row, so the two readings cannot be confused by a
   glance at an unstyled line. */
.skills-record-clear { color: var(--success); }
/* The unmeasurable fields. Deliberately not styled as a warning: it is a
   limitation of this build, not a problem with this skill. */
.skills-record-gap {
  margin: 2px 0 0;
  font-size: 11px;
  color: var(--muted);
}
/* The consequence of confirming a delete. Coloured like the danger button so the
   sentence and the button read as one action, and placed under the row rather
   than in a modal so the skill it applies to stays visible. */
.skills-delete-warning {
  flex: 1 1 100%;
  margin: 0;
  padding-top: 6px;
  border-top: 1px dashed var(--danger-line);
  font-size: 12px;
  color: var(--danger);
}
</style>
