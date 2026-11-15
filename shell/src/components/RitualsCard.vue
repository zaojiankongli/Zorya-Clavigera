<script setup lang="ts">
import { ref } from "vue";
import { RefreshCw } from "@lucide/vue";
import type { TemporalRitual } from "../composables/useCompanion";

// 「你们定过的仪式」：something repeatable that both of you agreed on
// (temporal-rituals §8).
//
// The card is always here: the form is how a ritual gets agreed on, and a
// card that only appears once there is something is a card you can never
// fill.
//
// Skipping is not failing (§8): 「这次跳过」 closes this one and the ritual
// carries on. 「先不做了」 sets it down -- and then she stops asking about it.
const props = defineProps<{
  rituals: TemporalRitual[];
  // 搁置的那些（Core 单独读出来的一份）：它们不在 rituals 里，因为一件被放下的
  // 仪式不该继续驱动她问什么；但没有这一份，「先不做了」就没有回程。
  paused?: { ritual_id: string; title: string; schedule_hint: string }[];
  busy?: boolean;
  error?: string;
  add: (
    title: string,
    scheduleHint?: string,
    firstAt?: string,
  ) => void | Promise<boolean>;
  confirm: (ritualId: string) => void | Promise<boolean>;
  skip: (ritualId: string) => void | Promise<boolean>;
  pause: (ritualId: string) => void | Promise<boolean>;
  resume: (ritualId: string) => void | Promise<boolean>;
  update: (
    ritualId: string,
    changes: { title?: string; scheduleHint?: string; nextAt?: string },
  ) => void | Promise<boolean>;
}>();

const draft = ref("");
const hint = ref("daily");
const at = ref("09:00");
const editing = ref<string | null>(null);
const editTitle = ref("");
const editHint = ref("daily");
const editAt = ref("");

// The moment a ritual comes round, in this machine's local time. If the
// hour has already passed today, it is tomorrow -- a ritual you agreed to
// at nine in the evening for "nine in the morning" starts tomorrow, not in
// the past.
function nextMoment(time: string): string {
  const parts = time.split(":").map((n) => Number(n));
  const moment = new Date();
  moment.setHours(parts[0] || 0, parts[1] || 0, 0, 0);
  if (moment.getTime() <= Date.now()) moment.setDate(moment.getDate() + 1);
  return moment.toISOString();
}

async function submit() {
  const text = draft.value.trim();
  if (!text) return;
  const ok = await props.add(text, hint.value, at.value ? nextMoment(at.value) : undefined);
  // Only clear it when the row really landed -- a failed write must not look
  // like a lost sentence.
  if (ok) draft.value = "";
}

function startEdit(item: TemporalRitual) {
  editing.value = item.ritual_id;
  editTitle.value = item.title;
  editHint.value = item.schedule_hint || "daily";
  // Prefill with the hour it actually comes round, so the form starts from
  // the truth rather than from an empty box.
  editAt.value = localTime(item.scheduled_for);
}

async function saveEdit() {
  const id = editing.value;
  if (!id) return;
  const title = editTitle.value.trim();
  if (!title) return;
  const changes: { title?: string; scheduleHint?: string; nextAt?: string } = {
    title,
    scheduleHint: editHint.value,
  };
  if (editAt.value) changes.nextAt = nextMoment(editAt.value);
  const ok = await props.update(id, changes);
  if (ok) editing.value = null;
}

function when(iso: string | null) {
  return (iso || "").slice(0, 10);
}

// When it comes round, in this machine's local time. "Every day at nine" is a
// nine o'clock promise: if the card only showed a date, nobody could check
// that the promise is still being kept.
function localTime(iso: string | null) {
  if (!iso) return "";
  const moment = new Date(iso);
  if (Number.isNaN(moment.getTime())) return "";
  return (
    String(moment.getHours()).padStart(2, "0") + ":" + String(moment.getMinutes()).padStart(2, "0")
  );
}

function whenText(iso: string | null) {
  const day = when(iso);
  const clock = localTime(iso);
  if (!day) return "";
  return clock ? day + " " + clock : day;
}

// How often it comes round. Without it "每天早安" and "每周复盘" look the
// same on the card: two different promises, one line each.
function cadence(hint: string | null) {
  const value = (hint || "").trim().toLowerCase();
  if (value.startsWith("weekly") || value === "week" || value === "每周") return "每周";
  if (value === "daily" || !value) return "每天";
  // A cadence we do not know is shown as itself. Saying "每天" about
  // something that is not every day would be a lie on the card.
  return hint || "每天";
}
</script>

<template>
  <section class="ritual-card" data-testid="temporal-rituals">
    <p class="ritual-title"><RefreshCw :size="14" /> 你们定过的仪式</p>
    <ul v-if="rituals.length" class="ritual-list" data-testid="temporal-ritual-list">
      <li
        v-for="item in rituals"
        :key="item.ritual_id"
        class="ritual-item"
        data-testid="temporal-ritual"
      >
        <span class="ritual-text">{{ item.title }}</span>
        <span class="ritual-when">{{ cadence(item.schedule_hint) }} · {{ whenText(item.scheduled_for) }}</span>
        <span v-if="item.due" class="ritual-flag" data-testid="temporal-ritual-due">到点了</span>
        <span v-else-if="item.missed" class="ritual-flag" data-testid="temporal-ritual-missed">上次没做</span>
        <span class="ritual-actions">
          <button
            class="ritual-action"
            type="button"
            data-testid="temporal-ritual-confirm"
            :disabled="busy"
            @click="confirm(item.ritual_id)"
          >做过了</button>
          <button
            class="ritual-action"
            type="button"
            data-testid="temporal-ritual-skip"
            :disabled="busy"
            @click="skip(item.ritual_id)"
          >这次跳过</button>
          <button
            class="ritual-action"
            type="button"
            data-testid="temporal-ritual-pause"
            :disabled="busy"
            @click="pause(item.ritual_id)"
          >先不做了</button>
          <button
            class="ritual-action"
            type="button"
            data-testid="temporal-ritual-edit"
            :disabled="busy"
            @click="startEdit(item)"
          >改</button>
        </span>
        <form
          v-if="editing === item.ritual_id"
          class="ritual-edit"
          data-testid="temporal-ritual-edit-form"
          @submit.prevent="saveEdit"
        >
          <input
            v-model="editTitle"
            class="ritual-input"
            type="text"
            data-testid="temporal-ritual-edit-title"
          />
          <select v-model="editHint" class="ritual-hint" data-testid="temporal-ritual-edit-hint">
            <option value="daily">每天</option>
            <option value="weekly">每周</option>
          </select>
          <input
            v-model="editAt"
            class="ritual-hint"
            type="time"
            data-testid="temporal-ritual-edit-time"
          />
          <button
            class="ritual-action ritual-add"
            type="submit"
            data-testid="temporal-ritual-edit-save"
          >保存</button>
        </form>
      </li>
    </ul>
    <p v-else class="ritual-empty">还没定过什么。定一件你们会一起做的事。</p>
    <ul
      v-if="paused?.length"
      class="ritual-list ritual-paused"
      data-testid="temporal-ritual-paused-list"
    >
      <li
        v-for="item in paused"
        :key="item.ritual_id"
        class="ritual-item"
        data-testid="temporal-ritual-paused"
      >
        <span class="ritual-text">{{ item.title }}</span>
        <span class="ritual-when">{{ cadence(item.schedule_hint) }} · 已搁置</span>
        <span class="ritual-actions">
          <button
            class="ritual-action"
            type="button"
            data-testid="temporal-ritual-resume"
            :disabled="busy"
            @click="resume(item.ritual_id)"
          >继续</button>
        </span>
      </li>
    </ul>
    <div class="ritual-form">
      <input
        v-model="draft"
        class="ritual-input"
        type="text"
        data-testid="temporal-ritual-input"
        placeholder="定一件你们会一起做的事"
        @keyup.enter="submit"
      />
      <select v-model="hint" class="ritual-hint" data-testid="temporal-ritual-hint">
        <option value="daily">每天</option>
        <option value="weekly">每周</option>
      </select>
      <input
        v-model="at"
        class="ritual-hint"
        type="time"
        data-testid="temporal-ritual-time"
      />
      <button
        class="ritual-action ritual-add"
        type="button"
        data-testid="temporal-ritual-add"
        :disabled="busy || !draft.trim()"
        @click="submit"
      >定下</button>
    </div>
    <p v-if="error" class="ritual-error" data-testid="temporal-ritual-error">{{ error }}</p>
  </section>
</template>

<style scoped>
.ritual-card { border: 1px solid var(--line-soft); border-radius: 12px; background: var(--surface-soft); margin-bottom: 12px; padding: 9px 13px; flex: none; box-shadow: var(--shadow-0); }
.ritual-title { display: flex; align-items: center; gap: 6px; margin: 0 0 6px; font-size: 12px; color: var(--muted); }
.ritual-list { margin: 0 0 6px; padding: 0; list-style: none; display: grid; gap: 4px; }
.ritual-item { display: flex; align-items: baseline; gap: 7px; font-size: 12px; line-height: 1.6; flex-wrap: wrap; }
.ritual-text { min-width: 0; overflow-wrap: anywhere; }
.ritual-when { flex: none; font-size: 10px; color: var(--muted); }
.ritual-flag { flex: none; font-size: 10px; color: var(--muted); border: 1px solid var(--line-soft); border-radius: 8px; padding: 0 6px; background: var(--surface-raised); }
.ritual-actions { flex: none; display: inline-flex; gap: 4px; margin-left: auto; }
.ritual-empty { margin: 0 0 6px; font-size: 11px; color: var(--muted); }
.ritual-form { display: flex; gap: 6px; flex-wrap: wrap; }
.ritual-input { flex: 1 1 60px; min-width: 0; font-size: 12px; padding: 3px 8px; border: 1px solid var(--line-soft); border-radius: 8px; background: var(--surface-raised); color: inherit; }
.ritual-hint { flex: none; font-size: 11px; padding: 2px 4px; border: 1px solid var(--line-soft); border-radius: 8px; background: var(--surface-raised); color: var(--muted); }
.ritual-action { flex: none; font-size: 11px; padding: 2px 8px; border: 1px solid var(--line-soft); border-radius: 8px; background: var(--surface-raised); color: var(--muted); }
.ritual-action:hover:not(:disabled) { background: var(--accent-soft); border-color: var(--accent-line); color: var(--accent-strong); }
.ritual-action:disabled { opacity: 0.6; cursor: default; }
.ritual-error { margin: 6px 0 0; font-size: 11px; color: var(--danger, #b3261e); }
</style>
