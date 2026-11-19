<script setup lang="ts">
import {
  MEMORY_PERSON_FACT_LIMIT,
  conflictKindLabel,
  formatConfidence,
  formatMemoryTime,
  formatMetricValue,
  memoryTypeLabel,
  personFactText,
  qualityMetricLabel,
  scopeLabel,
  type MemoryInsights,
  type MemoryPersonProfile,
} from "./memoryData";

// 记忆洞见：冲突、人物、共同事件、叙事与质量指标，全部来自 memory.insights 的
// 真实应答。空列表是「这类还没有记录」，与读取失败分开显示。
// 人物行可以点开档案：memory.person 读这个人的条目与他在同作用域里说过的事实。
const props = defineProps<{
  authed: boolean;
  insights: MemoryInsights | null;
  loading: boolean;
  error: string;
  refresh: () => Promise<void> | void;
  personProfile: MemoryPersonProfile | null;
  personLoading: boolean;
  personError: string;
  selectedPersonId: string;
  openPerson: (personId: string) => Promise<void>;
  closePerson: () => void;
}>();

function participantsText(row: { participants: string[]; participantsRaw: string }): string {
  if (row.participants.length) return row.participants.join("、");
  if (row.participantsRaw !== "") return row.participantsRaw;
  return "未记录参与者";
}

function itemIdsText(row: { itemIds: string[]; itemIdsRaw: string }): string {
  if (row.itemIds.length) return "引用 " + row.itemIds.length + " 条记忆";
  if (row.itemIdsRaw !== "") return row.itemIdsRaw;
  return "未记录引用";
}

// 同一个人再点一次收起档案；换人是一次新的读取，数据层负责让旧档案先消失。
function togglePerson(personId: string): void {
  if (props.selectedPersonId === personId) {
    props.closePerson();
    return;
  }
  void props.openPerson(personId);
}

// fact_count 是这次读到的条数；Core 每条档案最多取 MEMORY_PERSON_FACT_LIMIT 条，
// 页面不把它说成这个人的事实总数。
function preferenceLabel(predicate: string): string {
  if (predicate === "likes") return "喜欢";
  if (predicate === "dislikes") return "不喜欢";
  return predicate;
}

function factCountText(profile: MemoryPersonProfile): string {
  return (
    "这次读到 " +
    profile.facts.length +
    " 条事实（Core 每条档案最多返回 " +
    MEMORY_PERSON_FACT_LIMIT +
    " 条，条数不是这个人的事实总数）。"
  );
}
</script>

<template>
  <section class="memory-insights" data-memory-insights>
    <div class="memory-insights-head">
      <div>
        <h3>记忆洞见</h3>
        <p>冲突、人物、共同事件与叙事按时间倒序，最多各 20 条。人物可以点开档案看他说过的事。</p>
      </div>
      <div class="memory-insights-actions">
        <code class="memory-insights-source">memory.insights</code>
        <button
          type="button"
          class="ghost"
          data-memory-insights-refresh
          :disabled="!authed || loading"
          @click="refresh"
        >刷新洞见</button>
      </div>
    </div>

    <p v-if="!authed" class="muted" data-memory-insights-waiting>等待 Core 连接建立后再读取。</p>
    <p v-else-if="error" class="error" role="alert" data-memory-insights-error>{{ error }}</p>
    <p v-else-if="loading && insights === null" class="muted" data-memory-insights-loading>
      正在读取记忆洞见…
    </p>
    <p v-else-if="insights === null" class="muted">尚未读取记忆洞见。</p>
    <template v-else>
      <p v-if="loading" class="muted memory-stale">正在刷新…（以下为上一次成功读取的读数）</p>
      <div class="memory-insight-grid">
        <article class="memory-insight" data-memory-insight="conflicts">
          <h4>冲突 <span class="memory-insight-count">{{ insights.conflicts.length }}</span></h4>
          <ul v-if="insights.conflicts.length" class="memory-insight-list">
            <li v-for="row in insights.conflicts" :key="row.id" class="memory-insight-row">
              <span class="memory-kind">{{ conflictKindLabel(row.kind) }}</span>
              <p class="memory-insight-line">{{ row.oldValue === "" ? "（空）" : row.oldValue }} → {{ row.newValue === "" ? "（空）" : row.newValue }}</p>
              <span class="memory-insight-meta">{{ formatMemoryTime(row.createdAt) }} · {{ row.itemId }}</span>
            </li>
          </ul>
          <p v-else class="muted" data-memory-insight-empty="conflicts">还没有记录到冲突。</p>
        </article>

        <article class="memory-insight" data-memory-insight="people">
          <h4>人物 <span class="memory-insight-count">{{ insights.people.length }}</span></h4>
          <ul v-if="insights.people.length" class="memory-insight-list">
            <li
              v-for="row in insights.people"
              :key="row.id"
              class="memory-insight-row"
              :data-memory-person="row.id"
            >
              <p class="memory-insight-line">{{ row.name === "" ? "未记名字" : row.name }} · {{ row.relation === "" ? "关系未标注" : row.relation }}</p>
              <span class="memory-insight-meta">{{ scopeLabel(row.scope) }}<template v-if="row.notes !== ''"> · {{ row.notes }}</template></span>
              <span class="memory-insight-meta">{{ formatMemoryTime(row.createdAt) }}</span>
              <button
                type="button"
                class="ghost memory-person-open"
                :data-memory-person-open="row.id"
                :disabled="!authed || (personLoading && selectedPersonId === row.id)"
                :aria-expanded="selectedPersonId === row.id"
                @click="togglePerson(row.id)"
              >{{ selectedPersonId === row.id ? "收起档案" : "查看档案" }}</button>
            </li>
          </ul>
          <p v-else class="muted" data-memory-insight-empty="people">还没有记下的人物。</p>
        </article>

        <article class="memory-insight" data-memory-insight="shared_events">
          <h4>共同事件 <span class="memory-insight-count">{{ insights.sharedEvents.length }}</span></h4>
          <ul v-if="insights.sharedEvents.length" class="memory-insight-list">
            <li v-for="row in insights.sharedEvents" :key="row.id" class="memory-insight-row">
              <p class="memory-insight-line">{{ row.title === "" ? "未记标题" : row.title }}</p>
              <p class="memory-insight-summary">{{ row.summary === "" ? "未记摘要" : row.summary }}</p>
              <span class="memory-insight-meta">{{ participantsText(row) }} · {{ scopeLabel(row.scope) }}</span>
              <span class="memory-insight-meta">发生 {{ formatMemoryTime(row.occurredAt) }} · 记录 {{ formatMemoryTime(row.createdAt) }}</span>
            </li>
          </ul>
          <p v-else class="muted" data-memory-insight-empty="shared_events">还没有共同事件。</p>
        </article>

        <article class="memory-insight" data-memory-insight="narratives">
          <h4>叙事 <span class="memory-insight-count">{{ insights.narratives.length }}</span></h4>
          <ul v-if="insights.narratives.length" class="memory-insight-list">
            <li v-for="row in insights.narratives" :key="row.id" class="memory-insight-row">
              <p class="memory-insight-line">{{ row.theme === "" ? "未记主题" : row.theme }}</p>
              <p class="memory-insight-summary">{{ row.summary === "" ? "未记摘要" : row.summary }}</p>
              <span class="memory-insight-meta">{{ itemIdsText(row) }} · 版本 {{ row.version === null ? "未标注" : row.version }}</span>
              <span class="memory-insight-meta">{{ formatMemoryTime(row.createdAt) }}</span>
            </li>
          </ul>
          <p v-else class="muted" data-memory-insight-empty="narratives">还没有叙事。</p>
        </article>

        <article class="memory-insight" data-memory-insight="quality_metrics">
          <h4>质量指标 <span class="memory-insight-count">{{ insights.qualityMetrics.length }}</span></h4>
          <dl v-if="insights.qualityMetrics.length" class="memory-metrics">
            <div v-for="row in insights.qualityMetrics" :key="row.metric" class="memory-metric-row">
              <dt>{{ qualityMetricLabel(row.metric) }}</dt>
              <dd>{{ formatMetricValue(row.value) }}</dd>
              <span class="memory-insight-meta">{{ formatMemoryTime(row.updatedAt) }}</span>
            </div>
          </dl>
          <p v-else class="muted" data-memory-insight-empty="quality_metrics">还没有质量指标。</p>
        </article>
      </div>

      <section v-if="selectedPersonId !== ''" class="memory-person-profile" data-memory-person-profile>
        <div class="memory-person-profile-head">
          <div>
            <h4>人物档案</h4>
            <p class="memory-person-hint">这个人的条目，以及他在同作用域里说过的事实。数据来自 memory.person。</p>
          </div>
          <button type="button" class="ghost" data-memory-person-close @click="closePerson">收起档案</button>
        </div>

        <p v-if="personLoading && personProfile === null" class="muted" data-memory-person-loading>
          正在读取人物档案…
        </p>
        <p v-else-if="personError !== ''" class="error" role="alert" data-memory-person-error>{{ personError }}</p>
        <p v-else-if="personProfile === null" class="muted" data-memory-person-idle>尚未读取人物档案。</p>
        <template v-else>
          <p v-if="personLoading" class="muted memory-stale">正在刷新…（以下为上一次成功读取的读数）</p>
          <dl class="memory-person-fields">
            <div class="memory-person-field">
              <dt>姓名</dt>
              <dd data-memory-person-name>{{ personProfile.person.name === "" ? "未记名字" : personProfile.person.name }}</dd>
            </div>
            <div class="memory-person-field">
              <dt>关系</dt>
              <dd data-memory-person-relation>{{ personProfile.person.relation === "" ? "关系未标注" : personProfile.person.relation }}</dd>
            </div>
            <div class="memory-person-field">
              <dt>作用域</dt>
              <dd data-memory-person-scope>{{ scopeLabel(personProfile.person.scope) }}</dd>
            </div>
            <div class="memory-person-field">
              <dt>备注</dt>
              <dd data-memory-person-notes>{{ personProfile.person.notes === "" ? "未记录" : personProfile.person.notes }}</dd>
            </div>
            <div class="memory-person-field">
              <dt>创建</dt>
              <dd data-memory-person-created>{{ formatMemoryTime(personProfile.person.createdAt) }}</dd>
            </div>
          </dl>
          <p class="memory-person-fact-count" data-memory-person-fact-count>{{ factCountText(personProfile) }}</p>
          <p
            v-if="personProfile.sharedThemes.length"
            class="memory-person-preferences"
            data-memory-person-themes
          >
            <span v-for="theme in personProfile.sharedThemes" :key="theme.title" data-memory-person-theme>
              {{ theme.title }}<template v-if="theme.times !== null">（{{ theme.times }} 次）</template>
            </span>
          </p>
          <div v-if="personProfile.sharedEvents.length" class="memory-person-shared" data-memory-person-shared>
            <p class="memory-person-subhead">共同事件</p>
            <ul>
              <li v-for="event in personProfile.sharedEvents" :key="event.id" data-memory-person-shared-event>
                <span>{{ event.title }}</span>
                <span class="memory-person-shared-time">{{ formatMemoryTime(event.occurredAt) }}</span>
                <p v-if="event.summary !== ''">{{ event.summary }}</p>
              </li>
            </ul>
          </div>
          <p
            v-if="personProfile.preferences.length"
            class="memory-person-preferences"
            data-memory-person-preferences
          >
            <span
              v-for="pref in personProfile.preferences"
              :key="pref.predicate"
              data-memory-person-preference
            >{{ preferenceLabel(pref.predicate) }} {{ pref.objects.join("、") }}</span>
          </p>
          <ul v-if="personProfile.facts.length" class="memory-person-facts" data-memory-person-facts>
            <li
              v-for="fact in personProfile.facts"
              :key="fact.id"
              class="memory-person-fact"
              :data-memory-person-fact="fact.id"
            >
              <p class="memory-insight-line" data-memory-person-fact-text>{{ personFactText(fact) }}</p>
              <div class="memory-person-fact-meta">
                <span class="memory-kind" data-memory-person-fact-type>{{ memoryTypeLabel(fact.type) }}</span>
                <span data-memory-person-fact-confidence>置信度 {{ formatConfidence(fact.confidence) }}</span>
                <span data-memory-person-fact-recorded>记录 {{ formatMemoryTime(fact.recordedAt) }}</span>
              </div>
            </li>
          </ul>
          <p v-else class="memory-person-facts-empty" data-memory-person-facts-empty>
            这个人物名下还没有可读的事实。Core 只收同作用域、主语等于他名字的记忆。
          </p>
        </template>
      </section>
    </template>
  </section>
</template>

<style scoped>
.memory-insights { display: grid; gap: 14px; padding: 18px 20px; border: 1px solid var(--line); border-radius: var(--radius-l); background: var(--surface); box-shadow: var(--shadow-1); }
.memory-insights-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; flex-wrap: wrap; }
.memory-insights-head h3 { margin: 0 0 4px; font-size: var(--text-lg); font-weight: 600; }
.memory-insights-head p { margin: 0; font-size: var(--text-sm); color: var(--muted); line-height: 1.7; }
.memory-insights-actions { display: flex; align-items: center; gap: 10px; }
.memory-insights-source { font-size: var(--text-xs); color: var(--faint); }
.memory-insight-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(280px, 100%), 1fr)); gap: 12px; }
.memory-insight { display: grid; gap: 9px; align-content: start; padding: 13px 14px; border: 1px solid var(--line-soft); border-radius: var(--radius-m); background: var(--surface-soft); min-width: 0; }
.memory-insight h4 { margin: 0; font-size: var(--text-md); font-weight: 600; color: var(--accent-strong); }
.memory-insight-count { margin-left: 4px; font-size: var(--text-xs); color: var(--muted); font-weight: 400; }
.memory-insight-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 9px; }
.memory-insight-row { display: grid; gap: 3px; padding-bottom: 8px; border-bottom: 1px solid var(--line-soft); }
.memory-insight-row:last-child { padding-bottom: 0; border-bottom: 0; }
.memory-insight-line { margin: 0; font-size: var(--text-sm); line-height: 1.6; color: var(--ink); overflow-wrap: anywhere; }
.memory-insight-summary { margin: 0; font-size: var(--text-xs); line-height: 1.7; color: var(--muted); overflow-wrap: anywhere; }
.memory-insight-meta { font-size: var(--text-2xs); color: var(--faint); overflow-wrap: anywhere; }
.memory-kind { justify-self: start; font-size: var(--text-2xs); padding: 1px 8px; border-radius: 999px; background: var(--amber-soft); color: var(--warning); border: 1px solid var(--amber-line); }
.memory-metrics { margin: 0; display: grid; gap: 7px; }
.memory-metric-row { display: grid; grid-template-columns: 1fr auto; gap: 2px 12px; align-items: baseline; font-size: var(--text-sm); }
.memory-metric-row dt { color: var(--muted); }
.memory-metric-row dd { margin: 0; color: var(--ink); font-variant-numeric: tabular-nums; }
.memory-metric-row .memory-insight-meta { grid-column: 1 / -1; }
.memory-stale { font-size: var(--text-xs); }
.muted { margin: 0; }
.memory-person-open { justify-self: start; font-size: var(--text-xs); padding: 2px 10px; }
.memory-person-profile { display: grid; gap: 10px; padding: 14px 16px; border: 1px solid var(--line-soft); border-radius: var(--radius-m); background: var(--surface-soft); min-width: 0; }
.memory-person-profile-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 14px; flex-wrap: wrap; }
.memory-person-profile-head h4 { margin: 0 0 4px; font-size: var(--text-md); font-weight: 600; color: var(--accent-strong); }
.memory-person-hint { margin: 0; font-size: var(--text-xs); color: var(--muted); line-height: 1.7; }
.memory-person-fields { margin: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(min(180px, 100%), 1fr)); gap: 8px 14px; }
.memory-person-field { display: grid; gap: 2px; min-width: 0; }
.memory-person-field dt { font-size: var(--text-2xs); color: var(--faint); }
.memory-person-field dd { margin: 0; font-size: var(--text-sm); color: var(--ink); overflow-wrap: anywhere; }
.memory-person-fact-count { margin: 0; font-size: var(--text-xs); color: var(--muted); line-height: 1.7; }
.memory-person-facts { list-style: none; margin: 0; padding: 0; display: grid; gap: 9px; }
.memory-person-fact { display: grid; gap: 3px; padding: 8px 10px; border: 1px solid var(--line-soft); border-radius: var(--radius-s); background: var(--surface); min-width: 0; }
.memory-person-fact-meta { display: flex; flex-wrap: wrap; gap: 3px 14px; font-size: var(--text-2xs); color: var(--faint); overflow-wrap: anywhere; }
.memory-person-subhead { margin: 0 0 6px; font-size: var(--text-xs); color: var(--muted); }
.memory-person-shared { margin-bottom: 12px; }
.memory-person-shared ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; font-size: var(--text-xs); }
.memory-person-shared li { display: grid; gap: 2px; }
.memory-person-shared-time { color: var(--muted); }
.memory-person-preferences { display: flex; flex-wrap: wrap; gap: 6px 14px; margin: 0 0 10px; font-size: var(--text-xs); color: var(--muted); }
.memory-person-facts-empty { margin: 0; padding: 16px 14px; border: 1px dashed var(--line-strong); border-radius: var(--radius-s); text-align: center; font-size: var(--text-sm); color: var(--muted); line-height: 1.8; }
</style>