// 管理端记忆系统读法的行为检查：真实模块、纯函数，不需要 Core。
//
// 这些输入的形状照抄 Core 的 IPC 应答（memory.provider_status / autonomy.status /
// memory.search / memory.insights / memory.suppressions）。它们钉住两件事：
// 字段缺失时保持缺失（不补默认值），以及当前应答没有的字段（strength、type、
// scope_tags）出现时能被读出来。

import assert from "node:assert/strict";

import {
  MEMORY_CANDIDATE_ACTIONS,
  MEMORY_PERSON_FACT_LIMIT,
  candidateReasonLabel,
  candidateSourceLabel,
  candidateStatusLabel,
  candidateVisibilityLabel,
  claimText,
  conflictKindLabel,
  formatConfidence,
  formatMemoryTime,
  formatStrength,
  memoryTypeLabel,
  normalizeCandidates,
  normalizeDistribution,
  normalizeInsights,
  normalizePersonProfile,
  normalizeProviderStatus,
  normalizeSearchResult,
  normalizeSuppressions,
  personFactText,
  scopeLabel,
  scopeOptions,
  scopeTagSummary,
} from "../src/admin/memoryData.ts";

// ---- memory.provider_status -------------------------------------------------

// provider 为 None 时的应答（ipc/handlers/memory.py memory_provider_status 的第一支）：
// 没有 by_scope、policy、invariants 三个键。
const absent = normalizeProviderStatus({ provider: null, healthy: false, items: 0, events: 0 });
assert.equal(absent.provider, null);
assert.equal(absent.healthy, false);
assert.equal(absent.items, 0);
assert.equal(absent.events, 0);
assert.deepEqual(absent.byScope, []);
assert.equal(absent.policy, null);
assert.equal(absent.invariants, null, "缺 invariants 字段要读成 null，不能读成「检查过，没有违反」");

const independent = normalizeProviderStatus({
  provider: "IndependentMemoryProvider",
  healthy: true,
  items: 4,
  events: 7,
  by_scope: { private: 3, world: 1, self: 0 },
  policy: {
    version: "access-v1",
    rules: [
      { id: "default_deny", version: "access-v1", description: "没有明确授权的受众不返回记忆。" },
      { id: "auditable", version: "access-v1", description: "每条记忆都能追溯到所有者与来源。" },
    ],
  },
  invariants: [],
});
assert.equal(independent.provider, "IndependentMemoryProvider");
assert.equal(independent.healthy, true);
assert.equal(independent.items, 4);
assert.equal(independent.events, 7);
assert.deepEqual(
  independent.byScope.map((row) => [row.scope, row.count]),
  [["private", 3], ["self", 0], ["world", 1]].sort((left, right) => right[1] - left[1] || String(left[0]).localeCompare(String(right[0]))),
  "作用域按条数降序",
);
assert.equal(independent.policy?.version, "access-v1");
assert.equal(independent.policy?.rules.length, 2);
assert.equal(independent.policy?.rules[0].id, "default_deny");
assert.deepEqual(independent.invariants, [], "空数组是「检查过，没有违反」");

const violated = normalizeProviderStatus({
  provider: "IndependentMemoryProvider",
  healthy: true,
  items: 1,
  events: 1,
  by_scope: {},
  policy: { version: "", rules: [{ id: "", description: "dropped" }] },
  invariants: ["default_deny:x:empty_audience", 7],
});
assert.deepEqual(violated.invariants, ["default_deny:x:empty_audience"]);
assert.deepEqual(violated.policy?.rules, [], "没有 id 的规则不是一条可读规则");
assert.equal(violated.policy?.version, "");

// ---- autonomy.status 的 memory 字段 ----------------------------------------

const distribution = normalizeDistribution({
  memory: {
    provider: "IndependentMemoryProvider",
    healthy: true,
    items: 4,
    events: 6,
    by_scope: { private: 3, world: 1 },
    by_type: { fact: 3, episode: 1 },
    forgotten: 1,
    traces: 9,
  },
});
assert.deepEqual(distribution?.byType, [
  { type: "fact", count: 3 },
  { type: "episode", count: 1 },
]);
assert.equal(distribution?.forgotten, 1);
assert.equal(distribution?.traces, 9);
assert.equal(normalizeDistribution({ memory: null }), null, "provider 没接上时不是类型分布为零");

// ---- memory.search ----------------------------------------------------------

const search = normalizeSearchResult({
  query: "",
  more: true,
  shown: 2,
  hits: [
    {
      id: "id-1",
      subject: "我",
      predicate: "喜欢",
      object: "咖啡",
      display: "我喜欢咖啡",
      confidence: 0.8,
      source_evidence_id: "ev-1",
      created_at: "2026-11-18T10:00:00+00:00",
    },
    {
      id: "id-2",
      subject: "我",
      predicate: "住在",
      object: "杭州",
      display: "我住在杭州",
      confidence: 0.7,
      source_evidence_id: "",
      created_at: "2026-11-18T11:00:00+00:00",
      strength: 1.25,
      type: "fact",
      narrative: "我住在杭州，平时喜欢爬山。",
      scope_tags: {
        owner: "user",
        subject: "user",
        audience: ["private"],
        context: "private",
        relation: "close",
        sensitivity: "normal",
        inference: "direct",
        retention: "long",
        role: "friend",
        device: "desktop",
      },
    },
    { subject: "缺 id 的条目", predicate: "被丢弃", object: "" },
  ],
});
assert.equal(search.hits.length, 2);
assert.equal(search.hits[0].strength, undefined, "当前应答不含 strength，读成 undefined 而不是 1.0");
assert.equal(search.hits[0].type, undefined);
assert.equal(search.hits[1].strength, 1.25);
assert.equal(search.hits[1].type, "fact");
assert.deepEqual(search.hits[1].scopeTags?.audience, ["private"]);
assert.equal(search.more, true);
assert.equal(search.shown, 2);

const fallbackShown = normalizeSearchResult({ hits: [] });
assert.equal(fallbackShown.shown, 0);
assert.equal(fallbackShown.more, false);

// ---- memory.insights --------------------------------------------------------

const insights = normalizeInsights({
  insights: {
    conflicts: [
      {
        id: "c-1",
        item_id: "item-1",
        old_value: "喜欢咖啡",
        new_value: "喜欢拿铁",
        kind: "supersede",
        created_at: "2026-11-18T12:00:00+00:00",
      },
    ],
    people: [
      {
        id: "p-1",
        name: "阿策",
        relation: "close",
        scope: "private",
        notes: "喜欢咖啡",
        created_at: "2026-11-18T12:00:00+00:00",
      },
    ],
    shared_events: [
      {
        id: "s-1",
        title: "一起散步",
        summary: "傍晚在河边走了半小时。",
        participants_json: '["user","her"]',
        occurred_at: "2026-11-18T09:00:00+00:00",
        scope: "group:room-1",
        created_at: "2026-11-18T12:00:00+00:00",
      },
      {
        id: "s-2",
        title: "坏 JSON",
        summary: "",
        participants_json: "not-json",
        occurred_at: null,
        scope: "private",
        created_at: "2026-11-18T12:00:00+00:00",
      },
    ],
    narratives: [
      {
        id: "n-1",
        theme: "周末",
        summary: "两个人聊了周末安排。",
        item_ids_json: '["a","b"]',
        version: 2,
        created_at: "2026-11-18T12:00:00+00:00",
      },
    ],
    quality_metrics: [
      { metric: "items", value: 4, updated_at: "2026-11-18T12:00:00+00:00" },
      { metric: "events", value: 6, updated_at: "2026-11-18T12:00:00+00:00" },
    ],
  },
});
assert.equal(insights?.conflicts.length, 1);
assert.equal(insights?.conflicts[0].kind, "supersede");
assert.equal(insights?.people[0].name, "阿策");
assert.deepEqual(insights?.sharedEvents[0].participants, ["user", "her"]);
assert.equal(insights?.sharedEvents[0].participantsRaw, "");
assert.deepEqual(insights?.sharedEvents[1].participants, []);
assert.equal(insights?.sharedEvents[1].participantsRaw, "not-json", "解析不了的列表保留原文");
assert.deepEqual(insights?.narratives[0].itemIds, ["a", "b"]);
assert.equal(insights?.narratives[0].version, 2);
assert.deepEqual(
  insights?.qualityMetrics.map((row) => row.metric),
  ["items", "events"],
);
assert.equal(normalizeInsights({ insights: null }), null);

// ---- memory.suppressions ----------------------------------------------------

const suppressions = normalizeSuppressions({
  suppressions: [
    { id: "sup-1", topic: "前任", scope: "private" },
    { id: "sup-2", topic: "加班", scope: "group:room-1" },
    { topic: "缺 id 的被丢弃", scope: "private" },
  ],
});
assert.deepEqual(
  suppressions.map((row) => row.id),
  ["sup-1", "sup-2"],
);
assert.equal(suppressions[1].scope, "group:room-1");

// ---- memory.candidates ------------------------------------------------------

// 形状照抄 WorldLearningStore.list_candidates：14 个字段，没有 candidate_id 的条目
// 读不成一条候选。
const candidates = normalizeCandidates({
  status: "candidate",
  shown: 2,
  total: 7,
  more: true,
  offset: 0,
  candidates: [
    {
      candidate_id: "cand-1",
      claim: "曼波是曼波鱼",
      evidence: "视频里说曼波鱼就是翻车鱼。",
      source_kind: "private_share",
      source_ref: "https://www.bilibili.com/video/BV1xx411c7mD",
      conversation_id: "conv-1",
      speaker_id: "user",
      speaker_name: "阿策",
      visibility: "private",
      confidence: 0.62,
      status: "candidate",
      reason: "shared_video",
      created_at: "2026-11-19T03:00:00+00:00",
      reviewed_at: null,
    },
    {
      candidate_id: "cand-2",
      claim: "群友喜欢钓鱼",
      evidence: "",
      source_kind: "group",
      source_ref: "",
      conversation_id: "group:room-1",
      speaker_id: "",
      speaker_name: "",
      visibility: "public",
      confidence: 1.4,
      status: "candidate",
      reason: "",
      created_at: "",
      reviewed_at: "",
    },
    { claim: "缺 candidate_id 的被丢弃", status: "candidate" },
  ],
});
assert.equal(candidates.candidates.length, 2, "没有 candidate_id 的条目读不成一条候选");
assert.equal(candidates.shown, 2);
assert.equal(candidates.total, 7);
assert.equal(candidates.more, true);
assert.equal(candidates.candidates[0].candidateId, "cand-1");
assert.equal(candidates.candidates[0].sourceKind, "private_share");
assert.equal(candidates.candidates[0].confidence, 0.62);
assert.equal(candidates.candidates[0].reviewedAt, "", "null 的 reviewed_at 读成空串");
assert.equal(candidates.candidates[1].evidence, "");
assert.equal(candidates.candidates[1].speakerName, "");

// 应答里没有 shown 时用实际条数；candidates 缺失时是空列表而不是抛错。
const emptyCandidates = normalizeCandidates({});
assert.deepEqual(emptyCandidates.candidates, []);
assert.equal(emptyCandidates.shown, 0);

// ---- memory.person ----------------------------------------------------------

// 形状照抄 IndependentMemoryStore.person_profile：payload.person 下是人物条目、
// 同作用域里主语等于他名字的事实与这次读到的条数。没有人物条目的应答读成 null。
const personProfile = normalizePersonProfile({
  person: {
    person: {
      id: "p-1",
      name: "小林",
      relation: "close",
      scope: "private",
      notes: "阿策和小林关系很好。",
      created_at: "2026-11-18T12:00:00+00:00",
    },
    facts: [
      {
        id: "fact-1",
        type: "fact",
        narrative: "小林喜欢钓鱼。",
        subject: "小林",
        predicate: "喜欢",
        object: "钓鱼",
        confidence: 0.7,
        recorded_at: "2026-11-18T13:00:00+00:00",
      },
      {
        id: "fact-2",
        type: "relationship",
        narrative: "",
        subject: "小林",
        predicate: "认识",
        object: "阿策",
        confidence: null,
        recorded_at: "",
      },
      { subject: "缺 id 的事实被丢弃", type: "fact", narrative: "不会显示" },
    ],
    fact_count: 2,
    preferences: [{ predicate: "likes", objects: ["钓鱼", "露营"] }],
    shared_themes: [{ title: "群里和小林聊天", times: 3, latest: "2026-11-18T14:00:00+00:00" }],
    shared_events: [
      {
        id: "evt-1",
        title: "群里和小林聊天",
        summary: "小林说周末去钓鱼。",
        participants_json: '["小林", "早空"]',
        occurred_at: "2026-11-18T14:00:00+00:00",
      },
    ],
  },
});
assert.equal(personProfile?.person.id, "p-1");
assert.equal(personProfile?.person.name, "小林");
assert.equal(personProfile?.person.relation, "close");
assert.equal(personProfile?.facts.length, 2, "没有 id 的事实读不成一行");
assert.equal(personProfile?.factCount, 2);
assert.deepEqual(personProfile?.preferences, [
  { predicate: "likes", objects: ["钓鱼", "露营"] },
]);
assert.equal(personProfile?.sharedEvents.length, 1);
assert.equal(personProfile?.sharedThemes.length, 1);
assert.equal(personProfile?.sharedThemes[0].times, 3);
assert.equal(personProfile?.sharedEvents[0].title, "群里和小林聊天");
assert.equal(personProfile?.facts[0].recordedAt, "2026-11-18T13:00:00+00:00");
assert.equal(personProfile?.facts[1].confidence, null);
assert.equal(personFactText(personProfile.facts[0]), "小林喜欢钓鱼。");
assert.equal(
  personFactText(personProfile.facts[1]),
  "小林 · 认识 · 阿策",
  "没有叙述时退回陈述三段",
);

const bareProfile = normalizePersonProfile({ person: { person: { id: "p-2" }, facts: [] } });
assert.equal(bareProfile?.person.name, "");
assert.equal(bareProfile?.factCount, null, "应答没有 fact_count 时读成 null，不推一个数字");
assert.deepEqual(bareProfile?.facts, []);

assert.equal(normalizePersonProfile({}), null, "没有 person 字段是没读到，不是零个人物");
assert.equal(
  normalizePersonProfile({ person: { person: { name: "缺 id" }, facts: [] } }),
  null,
  "没有 id 的人物条目读不成档案",
);
assert.equal(normalizePersonProfile({ person: 7 }), null);
assert.equal(MEMORY_PERSON_FACT_LIMIT, 40, "Core 每条档案最多取 40 条事实");

// ---- 文案与选择器 -----------------------------------------------------------

assert.equal(memoryTypeLabel("fact"), "事实");
assert.equal(memoryTypeLabel("unknown_type"), "unknown_type");
assert.equal(scopeLabel("private"), "私聊");
assert.equal(scopeLabel("world"), "公开");
assert.equal(scopeLabel("group:room-1"), "群聊 · room-1");
assert.equal(conflictKindLabel("supersede"), "取代");
assert.equal(conflictKindLabel("future_kind"), "future_kind");

const options = scopeOptions(
  [
    { scope: "private", count: 2 },
    { scope: "group:room-1", count: 1 },
    { scope: "self", count: 1 },
  ],
  "private",
);
assert.deepEqual(
  options.map((option) => option.value),
  ["private", "world", "group:room-1"],
  "self 不在 memory.search 的可选作用域里",
);
const unknownActive = scopeOptions([], "group:room-9");
assert.ok(unknownActive.some((option) => option.value === "group:room-9"));

assert.equal(
  claimText({
    id: "x",
    subject: "我",
    predicate: "喜欢",
    object: "咖啡",
    display: "",
    confidence: null,
    sourceEvidenceId: "",
    createdAt: "",
  }),
  "我 · 喜欢 · 咖啡",
);
assert.equal(formatConfidence(0.8), "80%");
assert.equal(formatConfidence(null), "未记录");
assert.equal(formatStrength(undefined), "未返回");
assert.equal(formatStrength(1.25), "1.25");
assert.equal(formatMemoryTime(""), "未记录");
assert.equal(formatMemoryTime("不是时间"), "不是时间");
assert.equal(scopeTagSummary(undefined), "未返回");
assert.match(
  scopeTagSummary({
    owner: "user",
    subject: "user",
    audience: ["private"],
    context: "private",
    relation: "close",
    sensitivity: "normal",
    inference: "direct",
    retention: "long",
    role: "friend",
    device: "desktop",
  }),
  /受众 private/,
);

assert.equal(candidateStatusLabel("candidate"), "待审核");
assert.equal(candidateStatusLabel("approved"), "已通过");
assert.equal(candidateStatusLabel("rejected"), "已拒绝");
assert.equal(candidateStatusLabel("retracted"), "已撤回");
assert.equal(candidateStatusLabel("future_status"), "future_status");
assert.equal(candidateStatusLabel(""), "未标注");
assert.equal(candidateSourceLabel("private_share"), "私聊分享");
assert.equal(candidateSourceLabel("group"), "群聊");
assert.equal(candidateSourceLabel("future_source"), "future_source");
assert.equal(candidateVisibilityLabel("private"), "只给私聊");
assert.equal(candidateVisibilityLabel("public"), "公开");
assert.equal(candidateReasonLabel("shared_video"), "从分享的视频里学到");
assert.equal(candidateReasonLabel("人工复核"), "人工复核");
assert.deepEqual(
  MEMORY_CANDIDATE_ACTIONS.map((action) => action.status),
  ["approved", "rejected", "retracted"],
  "三种审核动作都要能触发",
);
assert.equal(
  MEMORY_CANDIDATE_ACTIONS.filter((action) => !action.danger).length,
  1,
  "只有通过不是破坏性动作",
);

console.log("ADMIN_MEMORY_DATA_OK");