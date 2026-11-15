<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { CalendarClock, Cloud, CloudRain, Heart, Sun } from "@lucide/vue";
import type { SendFn } from "./SettingsPanel.vue";
import { errorSentence } from "../lib/userFacingError";

// companion-life-slice §1/§2: one quiet card for HER side of the
// relationship -- what her day looks like (phase from her own workday /
// override) and what stage we are (朋友/挚友/..., named, never a score).
// It stays display-first; the only controls are the exception buttons below:
// recording a fact (a leave, a late finish) is not an editor, and the card
// still answers "她现在在干嘛、我们是什么关系".
const props = defineProps<{ send: SendFn; authed: boolean; snapshot?: { life?: LifeStatus; stage?: string | null; needs?: NeedsView | null } | null; weather?: { band: string; label: string } | null }>();

// 三档天气（Starlit 借题）：Core 给档位，这里只选图标与文案，不推导情绪。
const weatherIcon = computed(() => {
  if (props.weather?.band === "sunny") return Sun;
  if (props.weather?.band === "rainy") return CloudRain;
  return Cloud;
});

// 手动在场（Starlit 借题）：用户显式声明自己的状态，Core 持久化并据此让
// 主动性退让。壳只读写声明，不猜测用户在不在电脑前。
// 「还不知道」与「有空」是两件事：available/busy/away 是用户显式声明并
// 持久化在 Core 的值，读取失败时假装「有空」等于替用户改声明——三档都
// 不选中，等下一次读回。
const userStatus = ref<string | null>(null);
const userStatusBusy = ref(false);
const userStatusError = ref("");
const userStatusChoices: { status: string; label: string }[] = [
  { status: "available", label: "有空" },
  { status: "busy", label: "在忙" },
  { status: "away", label: "离开" },
];

async function setUserStatus(status: string) {
  if (!props.authed || userStatusBusy.value) return;
  userStatusBusy.value = true;
  try {
    const reply = await props.send("user_presence.set", { status }, ["user_presence.state"]);
    userStatus.value = (reply.payload.status as string | undefined) ?? status;
    userStatusError.value = "";
  } catch {
    // 写失败要可见：否则用户以为「在忙」已生效，Core 仍按旧状态退让。
    userStatusError.value = "状态没有保存成功";
  } finally {
    userStatusBusy.value = false;
  }
}

type LifeStatus = {
  phase: string;
  summary: string;
  override: string | null;
  override_until?: string | null;
  workday: { start: string; end: string };
  interests: { id: string; label: string; kind: string; strength: number }[];
  today?: { kind: string; summary: string; at: string }[];
};
type Relationship = { stage?: string };
type NeedsView = {
  // Her own sentences about her state (Core's curated vocabulary). The bands
  // behind them stay in Core: a person's state is not a score, so the card
  // shows what she would say, not 「连接 偏高」.
  significant_lines?: string[];
};

const life = ref<LifeStatus | null>(null);
const stage = ref<string | null>(null);
const significantLines = ref<string[]>([]);
// P-189: the needs row showed two lines and said nothing about the rest --
// the quiet version of the same lie the remainders told. The lines are a
// bounded set (one per non-neutral need), so the count is the array itself.
const NEED_LINES_SHOWN = 2;
const showAllNeedLines = ref(false);
const needLinesShown = computed(() =>
  showAllNeedLines.value
    ? significantLines.value
    : significantLines.value.slice(0, NEED_LINES_SHOWN),
);
const moreNeedLines = computed(() =>
  Math.max(0, significantLines.value.length - NEED_LINES_SHOWN),
);

// §A3: the pushed snapshot wins when present (Core's change-detected fact);
// the pull stays as bootstrap and as the fallback when no heartbeat runs.
watch(
  () => props.snapshot,
  (snap) => {
    if (!snap) return;
    if (snap.life) life.value = snap.life;
    if (snap.stage !== undefined) stage.value = snap.stage ?? null;
    if (snap.needs) significantLines.value = snap.needs.significant_lines ?? [];
  },
  { deep: true },
);

// The day record's timestamps are stored in UTC; the card shows the local
// clock so 「她今天」 reads the same as the chat's 今天.
const clockOf = (at: string) => {
  const when = new Date(at);
  return Number.isNaN(when.getTime())
    ? ""
    : when.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
};

const phaseLabel = (phase: string) =>
  ({
    working: "工作时段",
    overtime: "还在收尾",
    resting: "休息中",
    off_duty: "周末",
    vacation: "休假",
    sick_leave: "病假",
    personal_leave: "事假",
    busy: "在忙",
    workday: "照常上班",
  })[phase] ?? phase;

// A leave, a late finish, a day worked through the weekend: the card records
// the fact so her phase follows it. She may also record a rest-day work
// herself (the schedule producer does it from her own unfinished work), which
// shows up here as the phase -- the card itself never writes on her behalf.
const exceptionChoices: { kind: string; label: string; days?: number }[] = [
  { kind: "vacation", label: "今天休假", days: 1 },
  { kind: "sick_leave", label: "病假", days: 1 },
  { kind: "personal_leave", label: "事假", days: 1 },
  { kind: "busy", label: "在忙" },
  { kind: "workday", label: "照常上班", days: 1 },
  { kind: "overtime", label: "加班", days: 1 },
];

const saving = ref(false);

async function setOverride(kind: string, days?: number) {
  if (!props.authed || saving.value) return;
  saving.value = true;
  try {
    const payload: Record<string, unknown> = { kind };
    if (days !== undefined) payload.days = days;
    const reply = await props.send("life.override.set", payload, ["life.state"]);
    life.value = (reply.payload.life as LifeStatus | undefined) ?? life.value;
  } catch { /* quiet card; a refused exception needs no alarm */ }
  finally { saving.value = false; }
}

async function clearOverride() {
  if (!props.authed || saving.value) return;
  saving.value = true;
  try {
    const reply = await props.send("life.override.clear", {}, ["life.state"]);
    life.value = (reply.payload.life as LifeStatus | undefined) ?? life.value;
  } catch { /* quiet card */ }
  finally { saving.value = false; }
}

// An override carries WHEN it ends (P-142), and the card used to drop it: 「今天休假」 set for two days looked identical to one that ends tonight, and 「在忙」 set without a day never expires at all. The suffix rides the existing summary line rather than adding a row -- the 390px layout pins this card to 56px (see the media query) and a new row is what pushed the composer out of the viewport once already.
const untilSuffix = computed(() => {
  if (!life.value?.override) return "";
  const raw = life.value.override_until;
  if (!raw) return " · 没有结束时间（点「清除」恢复）";
  const when = new Date(raw);
  if (Number.isNaN(when.getTime())) return "";
  return ` · 到 ${when.toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" })}`;
});

// Her regular hours (P-146): the card already received `workday` in every
// life.state payload, and `life.workday.set` existed in the protocol with no
// caller -- so a person could change her exceptions but never her schedule, and
// could not even READ the hours her phase is derived from. Editing is here, next
// to the exceptions that override it, because the two answer one question.
const editingWorkday = ref(false);
const draftStart = ref("");
const draftEnd = ref("");
const workdayError = ref("");

const workdayLine = computed(() => {
  const hours = life.value?.workday;
  return hours ? `${hours.start}–${hours.end}` : "";
});

function editWorkday() {
  draftStart.value = life.value?.workday.start ?? "09:00";
  draftEnd.value = life.value?.workday.end ?? "18:00";
  workdayError.value = "";
  editingWorkday.value = true;
}

async function saveWorkday() {
  if (!props.authed || saving.value) return;
  workdayError.value = "";
  if (!draftStart.value || !draftEnd.value) {
    workdayError.value = "上下班时间都要填。";
    return;
  }
  if (draftStart.value >= draftEnd.value) {
    // Local shape check only: Core owns the rule and refuses with its own
    // sentence, which is rendered below if it does.
    workdayError.value = "下班时间要晚于上班时间。";
    return;
  }
  saving.value = true;
  try {
    const reply = await props.send(
      "life.workday.set",
      { start: draftStart.value, end: draftEnd.value },
      ["life.state"],
    );
    life.value = (reply.payload.life as LifeStatus | undefined) ?? life.value;
    editingWorkday.value = false;
  } catch (cause) {
    workdayError.value = errorSentence(cause);
  } finally {
    saving.value = false;
  }
}

// P-156: the card SHOWED her interests and could never add one -- life.interest.add
// existed with validation and no caller. The four kinds are Core's closed set
// (hobby / work / taste / routine); the surface uses them verbatim rather than
// inventing a fifth vocabulary.
const INTEREST_KINDS = [
  { value: "hobby", label: "爱好" },
  { value: "work", label: "工作" },
  { value: "taste", label: "口味" },
  { value: "routine", label: "习惯" },
] as const;
const addingInterest = ref(false);
const interestLabel = ref("");
const interestKind = ref<string>("hobby");
const interestError = ref("");

// P-170: the card could add an interest and never take one back -- a mistyped
// label stayed on her card forever. Deleting is one click + one confirm (the same
// two-step shape as the exception chips), because it removes something she had.
const trimmingInterests = ref(false);
const removingInterestId = ref("");

async function removeInterest(id: string) {
  if (!props.authed || saving.value) return;

  if (removingInterestId.value !== id) {
    removingInterestId.value = id;
    return;
  }
  saving.value = true;
  interestError.value = "";
  try {
    const reply = await props.send(
      "life.interest.remove",
      { id },
      ["life.state"],
    );
    life.value = (reply.payload.life as LifeStatus | undefined) ?? life.value;
    if (reply.payload.removed === false) {
      // Core says the id was not there: that is a fact, not a failure.
      interestError.value = "这一条已经不在她的兴趣里了。";
    }
    removingInterestId.value = "";
  } catch (cause) {
    interestError.value = errorSentence(cause);
  } finally {
    saving.value = false;
  }
}

async function addInterest() {
  if (!props.authed || saving.value) return;
  const label = interestLabel.value.trim();
  interestError.value = "";
  if (!label) {
    interestError.value = "给她记一个具体的词，比如「手冲咖啡」。";
    return;
  }
  saving.value = true;
  try {
    const reply = await props.send(
      "life.interest.add",
      { label, kind: interestKind.value },
      ["life.state"],
    );
    life.value = (reply.payload.life as LifeStatus | undefined) ?? life.value;
    interestLabel.value = "";
    addingInterest.value = false;
  } catch (cause) {
    // Core refuses an empty label and an unknown kind; its sentence is the one to
    // show, and the input keeps what the person typed.
    interestError.value = errorSentence(cause);
  } finally {
    saving.value = false;
  }
}

// P-157: "她的兴趣" and "她今天" are SLICES (4 and 3). A list that stops without
// saying so reads as the whole list -- the same reassuring half-truth as a stale
// reading. Each slice that is actually cutting something off says how much.
// P-188: from Core TOT total (it caps the read at 30), not from the slice this
// card holds -- same defect class as the 她今天 remainder fixed in P-187.
// P-188: from Core TOT total (it caps the read at 30), not from the slice this
// card holds -- same defect class as the 她今天 remainder fixed in P-187.
const moreInterests = computed(() =>
  Math.max(0, ((life.value as { interests_total?: number } | null)?.interests_total ?? 0) - 4),
);
// P-187: the remainder comes from Core TOT (today_total), not from the length of
// the slice this card was handed -- otherwise a ten-entry day reports "1 more".
const moreToday = computed(() =>
  Math.max(0, ((life.value as { today_total?: number } | null)?.today_total ?? 0) - 3),
);
// What the card actually holds (Core sends up to 20), so expanding shows as much
// as exists here and the count above still tells the truth about the rest.
const todayLoaded = computed(() => (life.value?.today ?? []).length);

// P-158: P-157 made the slices SAY they were slices; this makes them OPENABLE.
// A count is honest but not useful -- "还有 3 个" with no way to see them is a
// dead end. Expanded simply means "no slice": the card scrolls inside its own
// box on the narrow layout (max-height 56px + overflow), so nothing is pushed
// out of the viewport.
const showAllInterests = ref(false);
const showAllToday = ref(false);

const stageLine = (s: string | null) =>
  s === "默契" ? "我们已经很有默契" : s ? `我们是${s}` : "";

// 卡片整个消失与「还没有状态」是两件事：前者要说得出来，否则一块空白没有解释。
const loadError = ref("");

async function load() {
  if (!props.authed) return;
  try {
    const reply = await props.send("life.status", {}, ["life.state"]);
    life.value = (reply.payload.life as LifeStatus | undefined) ?? null;
    loadError.value = "";
  } catch (cause) { loadError.value = errorSentence(cause); }
  try {
    const rel = await props.send("relationship.get", {}, ["relationship.state"]);
    stage.value = (rel.payload.relationship as Relationship | undefined)?.stage ?? null;
  } catch { stage.value = null; }
  try {
    const pres = await props.send("user_presence.get", {}, ["user_presence.state"]);
    userStatus.value = (pres.payload.status as string | undefined) ?? null;
  } catch { userStatus.value = null; }
}

watch(() => props.authed, (authed) => { if (authed) void load(); });
onMounted(() => void load());
</script>

<template>
  <section v-if="life" class="life-card" data-testid="life-card">
    <div class="life-row" data-testid="life-phase">
      <CalendarClock :size="14" />
      <span class="life-phase">{{ life.override ?? phaseLabel(life.phase) }}</span>
      <span class="life-summary">{{ life.summary }}{{ untilSuffix }}</span>
    </div>
    <div v-if="weather" class="life-row" data-testid="life-mood-weather" :data-band="weather.band">
      <component :is="weatherIcon" :size="14" />
      <span class="muted">她此刻：</span>
      <span>{{ weather.label }}</span>
    </div>
    <div class="life-row" data-testid="user-presence">
      <span class="muted">你的状态：</span>
      <button
        v-for="choice in userStatusChoices"
        :key="choice.status"
        type="button"
        class="life-chip life-action"
        :class="{ 'life-chip-active': userStatus === choice.status }"
        :data-testid="'user-presence-' + choice.status"
        :aria-pressed="userStatus === choice.status"
        :disabled="userStatusBusy"
        @click="setUserStatus(choice.status)"
      >{{ choice.label }}</button>
      <span v-if="userStatusError" role="alert" data-testid="user-presence-error">{{ userStatusError }}</span>
      <span v-else-if="userStatus === null" class="muted" data-testid="user-presence-unknown">还没读到</span>
    </div>
    <div class="life-row" data-testid="life-workday">
      <span class="muted">作息：</span>
      <span class="life-hours">{{ workdayLine }}</span>
      <button
        v-if="!editingWorkday"
        type="button"
        class="life-chip life-action"
        data-testid="life-workday-edit"
        :disabled="saving"
        @click="editWorkday()"
      >改作息</button>
      <template v-else>
        <input v-model="draftStart" type="time" class="life-time" aria-label="上班时间" data-testid="life-workday-start" />
        <span class="muted">–</span>
        <input v-model="draftEnd" type="time" class="life-time" aria-label="下班时间" data-testid="life-workday-end" />
        <button type="button" class="life-chip life-action" data-testid="life-workday-save" :disabled="saving" @click="saveWorkday()">保存</button>
        <button type="button" class="life-chip life-action" :disabled="saving" @click="editingWorkday = false">先不</button>
      </template>
    </div>
    <p v-if="workdayError" class="life-error" data-testid="life-workday-error">{{ workdayError }}</p>
    <div v-if="life.today && life.today.length" class="life-row today" data-testid="life-today">
      <span class="muted">她今天：</span>
      <span
        v-for="entry in (showAllToday ? life.today : life.today.slice(0, 3))"
        :key="entry.at + entry.summary"
        class="life-day-item"
        :title="entry.summary"
      >{{ clockOf(entry.at) }} {{ entry.summary }}</span>
      <button
        v-if="moreToday && !showAllToday"
        type="button"
        class="life-chip life-action"
        data-testid="life-today-more"
        @click="showAllToday = true"
      >还有 {{ moreToday }} 条</button>
      <button
        v-else-if="showAllToday && todayLoaded > 3"
        type="button"
        class="life-chip life-action"
        data-testid="life-today-less"
        @click="showAllToday = false"
      >收起</button>
    </div>
    <div v-if="stage" class="life-row" data-testid="life-stage">
      <Heart :size="14" />
      <span>{{ stageLine(stage) }}</span>
    </div>
    <div v-if="life.interests.length" class="life-row interests" data-testid="life-interests">
      <span class="muted">她的兴趣：</span>
      <span
        v-for="interest in (showAllInterests ? life.interests : life.interests.slice(0, 4))"
        :key="interest.id"
        class="life-chip"
      >{{ interest.label }}<button
          v-if="trimmingInterests"
          type="button"
          class="life-chip-x"
          :data-testid="'life-interest-remove-' + interest.id"
          :title="removingInterestId === interest.id ? '再点一次就删掉' : '删掉这一条'"
          :disabled="saving"
          @click="removeInterest(interest.id)"
        >{{ removingInterestId === interest.id ? "确定删？" : "×" }}</button></span>
    </div>
    <!-- P-156: its own row, NOT inside the interests row: that row only renders when
         she already has interests, so an entrance placed there would be invisible
         exactly when the person wants to add the first one. -->
    <div class="life-row interests" data-testid="life-interests-add">
      <span class="muted">她的兴趣：</span>
      <button
        v-if="moreInterests && !showAllInterests"
        type="button"
        class="life-chip life-action"
        data-testid="life-interests-more"
        @click="showAllInterests = true"
      >还有 {{ moreInterests }} 个</button>
      <button
        v-else-if="showAllInterests && (life?.interests.length ?? 0) > 4"
        type="button"
        class="life-chip life-action"
        data-testid="life-interests-less"
        @click="showAllInterests = false"
      >收起</button>
      <button
        v-if="(life?.interests.length ?? 0) > 0 && !addingInterest"
        type="button"
        class="life-chip life-action"
        data-testid="life-interest-trim"
        :disabled="saving"
        @click="trimmingInterests = !trimmingInterests"
      >{{ trimmingInterests ? "整理好了" : "整理" }}</button>
      <button
        v-if="!addingInterest"
        type="button"
        class="life-chip life-action"
        data-testid="life-interest-open"
        :disabled="saving"
        @click="addingInterest = true"
      >＋给她记一个</button>
      <template v-else>
        <input
          v-model="interestLabel"
          class="life-interest-input"
          type="text"
          maxlength="24"
          aria-label="给她记一个兴趣"
          placeholder="比如：手冲咖啡"
          data-testid="life-interest-label"
          @keyup.enter="addInterest()"
        />
        <select v-model="interestKind" class="life-interest-kind" aria-label="类别" data-testid="life-interest-kind">
          <option v-for="kind in INTEREST_KINDS" :key="kind.value" :value="kind.value">{{ kind.label }}</option>
        </select>
        <button type="button" class="life-chip life-action" data-testid="life-interest-add" :disabled="saving" @click="addInterest()">记下</button>
        <button type="button" class="life-chip life-action" :disabled="saving" @click="addingInterest = false">先不</button>
      </template>
    </div>
    <!-- Her own voice, not the dashboard's: Core already writes one sentence per
         significant signal and the card used to print the band behind it
         instead. A person's state is not a score, so the surface shows her
         sentence. -->
    <div v-if="significantLines.length" class="life-row interests" data-testid="life-needs">
      <span
        v-for="line in needLinesShown"
        :key="line"
        class="life-line"
      >{{ line }}</span>
      <button
        v-if="moreNeedLines && !showAllNeedLines"
        type="button"
        class="life-chip life-action"
        data-testid="life-needs-more"
        @click="showAllNeedLines = true"
      >还有 {{ moreNeedLines }} 条</button>
      <button
        v-else-if="showAllNeedLines && significantLines.length > NEED_LINES_SHOWN"
        type="button"
        class="life-chip life-action"
        data-testid="life-needs-less"
        @click="showAllNeedLines = false"
      >收起</button>
    </div>
    <p v-if="interestError" class="life-error" data-testid="life-interest-error">{{ interestError }}</p>
    <div class="life-row interests" data-testid="life-exceptions">
      <span class="muted">今天：</span>
      <button
        v-for="choice in exceptionChoices"
        :key="choice.kind"
        type="button"
        class="life-chip life-action"
        :disabled="saving"
        @click="setOverride(choice.kind, choice.days)"
      >{{ choice.label }}</button>
      <button
        v-if="life.override"
        type="button"
        class="life-chip life-action"
        :disabled="saving"
        @click="clearOverride()"
      >清除</button>
    </div>
  </section>
  <section v-else-if="loadError" class="life-card" data-testid="life-card-error" role="alert">
    <p class="error small">{{ loadError }}</p>
  </section>
</template>

<style scoped>
.life-card { border: 1px solid var(--line-soft); border-radius: 12px; background: var(--surface-soft); margin-bottom: 12px; padding: 9px 13px; display: grid; gap: 6px; font-size: 12px; flex: none; box-shadow: var(--shadow-0); }
.life-row { display: flex; align-items: center; gap: 8px; min-width: 0; }
.life-phase { flex: none; border: 1px solid var(--line-soft); border-radius: 6px; padding: 0 5px; font-size: 10px; color: var(--accent-strong); background: var(--surface-raised); }
.life-chip-x { border: 0; background: none; color: var(--danger, #a33); font: inherit; padding: 0 0 0 3px; cursor: pointer; }
.life-interest-input { font: inherit; font-size: 11px; padding: 1px 4px; width: 7.5em; border: 1px solid var(--line); border-radius: 6px; background: var(--surface, #fff); color: inherit; }
.life-interest-kind { font: inherit; font-size: 11px; border: 1px solid var(--line); border-radius: 6px; background: var(--surface, #fff); color: inherit; }
.life-hours { color: var(--muted); font-variant-numeric: tabular-nums; }
.life-time { font: inherit; font-size: 11px; padding: 1px 3px; border: 1px solid var(--line); border-radius: 6px; background: var(--surface, #fff); color: inherit; }
.life-error { margin: 0; font-size: 11px; color: var(--danger, #a33); }
.life-summary { color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.interests { flex-wrap: wrap; row-gap: 4px; }
.today { flex-wrap: wrap; row-gap: 4px; }
.life-day-item { border: 1px solid var(--line-soft); border-radius: 6px; padding: 0 6px; font-size: 10px; color: var(--muted); background: var(--surface-raised); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%; }
.life-chip { border: 1px solid var(--line-soft); border-radius: 6px; padding: 0 6px; font-size: 10px; color: var(--muted); background: var(--surface-raised); }
.life-line { color: var(--accent-strong); overflow-wrap: anywhere; }
.life-action { cursor: pointer; font-family: inherit; }
/* 选中态用独立类：life-action 是「可点」的形状（字体/指针），不是状态。 */
.life-chip-active { border-color: var(--accent-line); color: var(--accent-strong); background: var(--accent-soft); }
.life-action:disabled { opacity: 0.5; cursor: default; }
.muted { color: var(--muted); }
@media (max-width: 700px) {
  /* The conversation column at ≤700px is a fixed 484px at 390x844 and this card
     is what grew: 「她今天」 plus the seven exception buttons took it from 58px
     to 140px (the global button rule gives every chip a 36px box and 9/14
     padding, so the control row wrapped onto two 36px lines, 76px for the row
     alone). The send button sits 724 + card-height from the top, and the bottom
     nav starts at 783 -- so the 82px of growth pushed the composer past it:
     「更多」 from `.nav-rail` intercepted the send click (e2e_memory step 7) and
     appearance.e2e's "mobile send button must be above navigation without
     scrolling" failed. Nothing here is dropped: the control row is pinned to
     the window's second line (it is the card's only interactive promise and
     must never be pushed below the fold), the display-only rows follow and the
     card scrolls vertically inside its own window, so the card can never grow
     the composer out of the viewport again no matter what Core adds to
     `life.today` or interests. */
  .life-card { padding: 6px 10px; gap: 4px; max-height: 56px; overflow-y: auto; overscroll-behavior: contain; scrollbar-width: thin; margin-bottom: 4px; }
  .life-row { gap: 4px; }
  .today, .interests { row-gap: 3px; }
  .life-chip, .life-day-item { padding: 0 3px; }
  /* The global rule (36px min-height, 9px/14px padding) is sized for a normal
     button; at 10px chips it is what turned the control row into a 36px-tall
     two-line block. min-height 0 + 3px side padding is what makes the widest
     control row fit the 310px the card has at 390 -- measured, with Core's 7th
     control 清除 (rendered whenever an override is set), as 272px of chips plus
     7 x 4px gaps = 300px, so the row stays on ONE line in every state and no
     control is ever pushed below the fold or needs a sideways scroll. */
  .life-action { min-height: 0; padding: 1px 3px; }
  /* Order, not markup: phase then the day-controls stay in the window's first
     lines at every narrow width, while the context rows (她今天 / 关系阶段 /
     兴趣 / 在意) scroll below. The controls are the only focusables, so DOM
     and visual focus order stay in agreement. */
  .life-card > .life-row { order: 1; }
  .life-card > [data-testid="life-phase"], .life-card > [data-testid="life-exceptions"] { order: 0; }
}
</style>
