// 管理端记忆系统的读法：把 Core 的 unknown 应答收敛成页面能显示的形状。
//
// 这里只做「读」：字段缺失保持缺失，缺字段不补默认值，也不推算 Core 没给过的
// 数字。当前 memory.search 的应答只带 id/subject/predicate/object/display/
// confidence/source_evidence_id/created_at；strength、scope_tags 与 type 是
// 可选字段，Core 以后加进应答时这里会照读，没加时详情里显示「未返回」。

export type MemoryPolicyRule = {
  id: string;
  version: string;
  description: string;
};

export type MemoryScopeCount = {
  scope: string;
  count: number;
};

export type MemoryTypeCount = {
  type: string;
  count: number;
};

export type MemoryProviderStatus = {
  provider: string | null;
  healthy: boolean | null;
  items: number | null;
  events: number | null;
  byScope: MemoryScopeCount[];
  policy: { version: string; rules: MemoryPolicyRule[] } | null;
  // null 表示应答里没有 invariants 这个字段（当前 provider 不做不变量检查）；
  // 空数组是「检查过，没有违反」。
  invariants: string[] | null;
};

export type MemoryDistribution = {
  items: number | null;
  events: number | null;
  forgotten: number | null;
  traces: number | null;
  byType: MemoryTypeCount[];
};

export type MemoryScopeTags = {
  owner: string;
  subject: string;
  audience: string[];
  context: string;
  relation: string;
  sensitivity: string;
  inference: string;
  retention: string;
  role: string;
  device: string;
};

export type MemoryHit = {
  id: string;
  subject: string;
  predicate: string;
  object: string;
  display: string;
  confidence: number | null;
  sourceEvidenceId: string;
  createdAt: string;
  // 下面几项当前应答不返回，出现时照显示。
  narrative?: string;
  type?: string;
  strength?: number;
  scopeTags?: MemoryScopeTags;
};

export type MemorySearchResult = {
  hits: MemoryHit[];
  shown: number;
  more: boolean;
};

export type MemoryConflict = {
  id: string;
  itemId: string;
  oldValue: string;
  newValue: string;
  kind: string;
  createdAt: string;
};

export type MemoryPerson = {
  id: string;
  name: string;
  relation: string;
  scope: string;
  notes: string;
  createdAt: string;
};

export type MemorySharedEvent = {
  id: string;
  title: string;
  summary: string;
  participants: string[];
  participantsRaw: string;
  occurredAt: string;
  scope: string;
  createdAt: string;
};

export type MemoryNarrative = {
  id: string;
  theme: string;
  summary: string;
  itemIds: string[];
  itemIdsRaw: string;
  version: number | null;
  createdAt: string;
};

export type MemoryQualityMetric = {
  metric: string;
  value: number | null;
  updatedAt: string;
};

export type MemoryInsights = {
  conflicts: MemoryConflict[];
  people: MemoryPerson[];
  sharedEvents: MemorySharedEvent[];
  narratives: MemoryNarrative[];
  qualityMetrics: MemoryQualityMetric[];
};

// 一个人物名下的一条事实：Core 从同作用域、主语是这个人物名字的记忆条目里读。
export type MemoryPersonFact = {
  id: string;
  type: string;
  narrative: string;
  subject: string;
  predicate: string;
  object: string;
  confidence: number | null;
  recordedAt: string;
};

export type MemoryPersonPreference = {
  predicate: string;
  objects: string[];
};

export type MemoryPersonSharedEvent = {
  id: string;
  title: string;
  summary: string;
  participantsJson: string;
  occurredAt: string;
};

export type MemoryPersonTheme = {
  title: string;
  times: number | null;
  latest: string;
};

export type MemoryPersonProfile = {
  person: MemoryPerson;
  facts: MemoryPersonFact[];
  preferences: MemoryPersonPreference[];
  sharedEvents: MemoryPersonSharedEvent[];
  sharedThemes: MemoryPersonTheme[];
  // fact_count 是这次读到的条数；Core 每条档案按记录时间倒序最多取
  // MEMORY_PERSON_FACT_LIMIT 条，所以它不是这个人的事实总数。
  factCount: number | null;
};

export const MEMORY_PERSON_FACT_LIMIT = 40;

export type MemorySuppression = {
  id: string;
  topic: string;
  scope: string;
};

export type MemoryCandidateStatus =
  | "candidate"
  | "approved"
  | "rejected"
  | "retracted"
  | "expired";

export type MemoryCandidateReviewStatus = "approved" | "rejected" | "retracted";

export type MemoryCandidate = {
  candidateId: string;
  claim: string;
  evidence: string;
  sourceKind: string;
  sourceRef: string;
  conversationId: string;
  speakerId: string;
  speakerName: string;
  visibility: string;
  confidence: number | null;
  status: string;
  reason: string;
  createdAt: string;
  reviewedAt: string;
};

export type MemoryCandidatesResult = {
  candidates: MemoryCandidate[];
  shown: number;
  total: number | null;
  more: boolean;
  offset: number;
};

export type MemoryCandidateAction = {
  status: MemoryCandidateReviewStatus;
  label: string;
  danger: boolean;
  hint: string;
};

// memory.candidates 不传 limit 时 Core 按 50 条返回，应答里也没有「还有多少」。
// 页面照这个数说明这一档最多显示几条，不假装自己知道总数。
export const MEMORY_CANDIDATE_LIMIT = 50;

export type MemoryScopeOption = {
  value: string;
  label: string;
};

// ---- 读法 ----------------------------------------------------------------

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function asText(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}

function asNumber(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function asRecordList(value: unknown): Record<string, unknown>[] {
  if (!Array.isArray(value)) return [];
  return value.filter(isRecord);
}

function countEntries(value: unknown): { key: string; count: number }[] {
  if (!isRecord(value)) return [];
  const rows: { key: string; count: number }[] = [];
  for (const [key, entry] of Object.entries(value)) {
    const count = asNumber(entry);
    if (count === null) continue;
    rows.push({ key, count });
  }
  rows.sort((left, right) => right.count - left.count || left.key.localeCompare(right.key));
  return rows;
}

export function normalizeProviderStatus(payload: Record<string, unknown>): MemoryProviderStatus {
  const policyValue = payload.policy;
  let policy: MemoryProviderStatus["policy"] = null;
  if (isRecord(policyValue)) {
    policy = {
      version: asText(policyValue.version) ?? "",
      rules: asRecordList(policyValue.rules)
        .map((rule) => ({
          id: asText(rule.id) ?? "",
          version: asText(rule.version) ?? "",
          description: asText(rule.description) ?? "",
        }))
        .filter((rule) => rule.id !== ""),
    };
  }
  const invariantsValue = payload.invariants;
  const invariants = Array.isArray(invariantsValue)
    ? invariantsValue.filter((entry): entry is string => typeof entry === "string")
    : null;
  return {
    provider: asText(payload.provider),
    healthy: typeof payload.healthy === "boolean" ? payload.healthy : null,
    items: asNumber(payload.items),
    events: asNumber(payload.events),
    byScope: countEntries(payload.by_scope).map((row) => ({ scope: row.key, count: row.count })),
    policy,
    invariants,
  };
}

export function normalizeDistribution(payload: Record<string, unknown>): MemoryDistribution | null {
  const memory = payload.memory;
  if (!isRecord(memory)) return null;
  return {
    items: asNumber(memory.items),
    events: asNumber(memory.events),
    forgotten: asNumber(memory.forgotten),
    traces: asNumber(memory.traces),
    byType: countEntries(memory.by_type).map((row) => ({ type: row.key, count: row.count })),
  };
}

function normalizeScopeTags(value: unknown): MemoryScopeTags | null {
  if (!isRecord(value)) return null;
  const audience = Array.isArray(value.audience)
    ? value.audience.filter((entry): entry is string => typeof entry === "string")
    : [];
  return {
    owner: asText(value.owner) ?? "",
    subject: asText(value.subject) ?? "",
    audience,
    context: asText(value.context) ?? "",
    relation: asText(value.relation) ?? "",
    sensitivity: asText(value.sensitivity) ?? "",
    inference: asText(value.inference) ?? "",
    retention: asText(value.retention) ?? "",
    role: asText(value.role) ?? "",
    device: asText(value.device) ?? "",
  };
}

export function normalizeHit(value: unknown): MemoryHit | null {
  if (!isRecord(value)) return null;
  const id = asText(value.id);
  if (id === null || id === "") return null;
  const hit: MemoryHit = {
    id,
    subject: asText(value.subject) ?? "",
    predicate: asText(value.predicate) ?? "",
    object: asText(value.object) ?? "",
    display: asText(value.display) ?? "",
    confidence: asNumber(value.confidence),
    sourceEvidenceId: asText(value.source_evidence_id) ?? "",
    createdAt: asText(value.created_at) ?? "",
  };
  const narrative = asText(value.narrative);
  if (narrative !== null) hit.narrative = narrative;
  const type = asText(value.type);
  if (type !== null) hit.type = type;
  const strength = asNumber(value.strength);
  if (strength !== null) hit.strength = strength;
  const tags = normalizeScopeTags(value.scope_tags);
  if (tags !== null) hit.scopeTags = tags;
  return hit;
}

export function normalizeSearchResult(payload: Record<string, unknown>): MemorySearchResult {
  const hits = asRecordList(payload.hits)
    .map(normalizeHit)
    .filter((hit): hit is MemoryHit => hit !== null);
  const shown = asNumber(payload.shown);
  return {
    hits,
    shown: shown ?? hits.length,
    more: payload.more === true,
  };
}

function decodeList(value: unknown): { values: string[]; raw: string } {
  if (typeof value !== "string" || value.trim() === "") return { values: [], raw: "" };
  let parsed: unknown;
  try {
    parsed = JSON.parse(value) as unknown;
  } catch {
    return { values: [], raw: value };
  }
  if (!Array.isArray(parsed)) return { values: [], raw: value };
  return {
    values: parsed.filter((entry): entry is string => typeof entry === "string"),
    raw: "",
  };
}

// 人物条目的读法：没有 id 的行读不成一个人物，直接丢掉。
function normalizePerson(value: unknown): MemoryPerson | null {
  if (!isRecord(value)) return null;
  const id = asText(value.id);
  if (id === null || id === "") return null;
  return {
    id,
    name: asText(value.name) ?? "",
    relation: asText(value.relation) ?? "",
    scope: asText(value.scope) ?? "",
    notes: asText(value.notes) ?? "",
    createdAt: asText(value.created_at) ?? "",
  };
}

export function normalizeInsights(payload: Record<string, unknown>): MemoryInsights | null {
  const value = payload.insights;
  if (!isRecord(value)) return null;
  const conflicts: MemoryConflict[] = [];
  for (const row of asRecordList(value.conflicts)) {
    const id = asText(row.id);
    if (id === null || id === "") continue;
    conflicts.push({
      id,
      itemId: asText(row.item_id) ?? "",
      oldValue: asText(row.old_value) ?? "",
      newValue: asText(row.new_value) ?? "",
      kind: asText(row.kind) ?? "",
      createdAt: asText(row.created_at) ?? "",
    });
  }
  const people: MemoryPerson[] = asRecordList(value.people)
    .map(normalizePerson)
    .filter((person): person is MemoryPerson => person !== null);
  const sharedEvents: MemorySharedEvent[] = [];
  for (const row of asRecordList(value.shared_events)) {
    const id = asText(row.id);
    if (id === null || id === "") continue;
    const participants = decodeList(row.participants_json);
    sharedEvents.push({
      id,
      title: asText(row.title) ?? "",
      summary: asText(row.summary) ?? "",
      participants: participants.values,
      participantsRaw: participants.raw,
      occurredAt: asText(row.occurred_at) ?? "",
      scope: asText(row.scope) ?? "",
      createdAt: asText(row.created_at) ?? "",
    });
  }
  const narratives: MemoryNarrative[] = [];
  for (const row of asRecordList(value.narratives)) {
    const id = asText(row.id);
    if (id === null || id === "") continue;
    const itemIds = decodeList(row.item_ids_json);
    narratives.push({
      id,
      theme: asText(row.theme) ?? "",
      summary: asText(row.summary) ?? "",
      itemIds: itemIds.values,
      itemIdsRaw: itemIds.raw,
      version: asNumber(row.version),
      createdAt: asText(row.created_at) ?? "",
    });
  }
  const qualityMetrics: MemoryQualityMetric[] = [];
  for (const row of asRecordList(value.quality_metrics)) {
    const metric = asText(row.metric);
    if (metric === null || metric === "") continue;
    qualityMetrics.push({
      metric,
      value: asNumber(row.value),
      updatedAt: asText(row.updated_at) ?? "",
    });
  }
  return { conflicts, people, sharedEvents, narratives, qualityMetrics };
}

// memory.person 的应答：payload.person 下是人物条目、他名下的事实与这次读到的条数。
// 没有人物条目就返回 null —— 这是「没读到」，不是「一个人物都没有」。
export function normalizePersonProfile(
  payload: Record<string, unknown>,
): MemoryPersonProfile | null {
  const value = payload.person;
  if (!isRecord(value)) return null;
  const person = normalizePerson(value.person);
  if (person === null) return null;
  const facts: MemoryPersonFact[] = [];
  for (const row of asRecordList(value.facts)) {
    const id = asText(row.id);
    if (id === null || id === "") continue;
    facts.push({
      id,
      type: asText(row.type) ?? "",
      narrative: asText(row.narrative) ?? "",
      subject: asText(row.subject) ?? "",
      predicate: asText(row.predicate) ?? "",
      object: asText(row.object) ?? "",
      confidence: asNumber(row.confidence),
      recordedAt: asText(row.recorded_at) ?? "",
    });
  }
  const preferences: MemoryPersonPreference[] = [];
  for (const row of asRecordList(value.preferences)) {
    const predicate = asText(row.predicate);
    if (predicate === null || predicate === "") continue;
    const objects = Array.isArray(row.objects)
      ? row.objects.filter((entry): entry is string => typeof entry === "string")
      : [];
    preferences.push({ predicate, objects });
  }
  const sharedEvents: MemoryPersonSharedEvent[] = [];
  for (const row of asRecordList(value.shared_events)) {
    const id = asText(row.id);
    if (id === null || id === "") continue;
    sharedEvents.push({
      id,
      title: asText(row.title) ?? "",
      summary: asText(row.summary) ?? "",
      participantsJson: asText(row.participants_json) ?? "",
      occurredAt: asText(row.occurred_at) ?? "",
    });
  }
  const sharedThemes: MemoryPersonTheme[] = [];
  for (const row of asRecordList(value.shared_themes)) {
    const title = asText(row.title);
    if (title === null || title === "") continue;
    sharedThemes.push({
      title,
      times: asNumber(row.times),
      latest: asText(row.latest) ?? "",
    });
  }
  return {
    person,
    facts,
    preferences,
    sharedEvents,
    sharedThemes,
    factCount: asNumber(value.fact_count),
  };
}

export function normalizeSuppressions(payload: Record<string, unknown>): MemorySuppression[] {
  const rows: MemorySuppression[] = [];
  for (const row of asRecordList(payload.suppressions)) {
    const id = asText(row.id);
    if (id === null || id === "") continue;
    rows.push({
      id,
      topic: asText(row.topic) ?? "",
      scope: asText(row.scope) ?? "",
    });
  }
  return rows;
}

// memory.candidates 的应答：status 是这次读的那一档，candidates 是该档的全部候选，
// shown 是 Core 实际给出的条数。缺 candidate_id 的条目读不成一条候选，直接丢掉。
export function normalizeCandidates(payload: Record<string, unknown>): MemoryCandidatesResult {
  const candidates: MemoryCandidate[] = [];
  for (const row of asRecordList(payload.candidates)) {
    const candidateId = asText(row.candidate_id);
    if (candidateId === null || candidateId === "") continue;
    candidates.push({
      candidateId,
      claim: asText(row.claim) ?? "",
      evidence: asText(row.evidence) ?? "",
      sourceKind: asText(row.source_kind) ?? "",
      sourceRef: asText(row.source_ref) ?? "",
      conversationId: asText(row.conversation_id) ?? "",
      speakerId: asText(row.speaker_id) ?? "",
      speakerName: asText(row.speaker_name) ?? "",
      visibility: asText(row.visibility) ?? "",
      confidence: asNumber(row.confidence),
      status: asText(row.status) ?? "",
      reason: asText(row.reason) ?? "",
      createdAt: asText(row.created_at) ?? "",
      reviewedAt: asText(row.reviewed_at) ?? "",
    });
  }
  const shown = asNumber(payload.shown);
  return {
    candidates,
    shown: shown ?? candidates.length,
    total: asNumber(payload.total),
    more: payload.more === true,
    offset: asNumber(payload.offset) ?? 0,
  };
}

// ---- 文案 ----------------------------------------------------------------

const MEMORY_TYPE_LABELS: Record<string, string> = {
  fact: "事实",
  episode: "情节",
  relationship: "关系",
  self: "自我",
  plan: "计划",
  skill: "技能",
  emotion: "情绪",
  social: "社交",
};

const MEMORY_SCOPE_LABELS: Record<string, string> = {
  private: "私聊",
  world: "公开",
  self: "她自己",
};

const CONFLICT_KIND_LABELS: Record<string, string> = {
  add: "新增",
  reinforce: "强化",
  refine: "更具体",
  supersede: "取代",
  contradict: "矛盾",
  retract: "撤回",
  noop: "未采用",
};

const QUALITY_METRIC_LABELS: Record<string, string> = {
  items: "活动条目",
  events: "事件",
  forgotten: "已遗忘",
};

export function memoryTypeLabel(type: string): string {
  return MEMORY_TYPE_LABELS[type] ?? type;
}

export function scopeLabel(scope: string): string {
  const known = MEMORY_SCOPE_LABELS[scope];
  if (known !== undefined) return known;
  if (scope.startsWith("group:")) return "群聊 · " + scope.slice("group:".length);
  return scope === "" ? "未标注" : scope;
}

export function conflictKindLabel(kind: string): string {
  return CONFLICT_KIND_LABELS[kind] ?? (kind === "" ? "未标注" : kind);
}

export function qualityMetricLabel(metric: string): string {
  return QUALITY_METRIC_LABELS[metric] ?? metric;
}

const CANDIDATE_STATUS_LABELS: Record<string, string> = {
  candidate: "待审核",
  approved: "已通过",
  rejected: "已拒绝",
  retracted: "已撤回",
  expired: "已过期",
};

const CANDIDATE_SOURCE_LABELS: Record<string, string> = {
  private_share: "私聊分享",
  group: "群聊",
  public: "公开来源",
  shared_video: "分享的视频",
};

const CANDIDATE_VISIBILITY_LABELS: Record<string, string> = {
  private: "只给私聊",
  public: "公开",
};

const CANDIDATE_REASON_LABELS: Record<string, string> = {
  shared_video: "从分享的视频里学到",
  explicit_teaching: "用户明确教的",
  corroborated: "多人重复，自动通过",
  duplicate: "重复条目",
  stale: "超过期限未审核",
  conflict: "与已有知识冲突",
};

// 三种审核动作。通过会写进公开知识，拒绝与撤回只是把候选移出待审核；
// 三种都会写 reviewed_at，所以都要两步确认。
export const MEMORY_CANDIDATE_ACTIONS: MemoryCandidateAction[] = [
  {
    status: "approved",
    label: "通过",
    danger: false,
    hint: "通过之后这条陈述会写进世界知识，检索时她可能用上它。",
  },
  {
    status: "rejected",
    label: "拒绝",
    danger: true,
    hint: "拒绝之后这条候选留在库里但不再是待审核状态。",
  },
  {
    status: "retracted",
    label: "撤回",
    danger: true,
    hint: "撤回用于已经通过、事后发现不该留的知识；它同样会离开待审核列表。",
  },
];

export function candidateStatusLabel(status: string): string {
  return CANDIDATE_STATUS_LABELS[status] ?? (status === "" ? "未标注" : status);
}

export function candidateSourceLabel(sourceKind: string): string {
  return CANDIDATE_SOURCE_LABELS[sourceKind] ?? (sourceKind === "" ? "未标注" : sourceKind);
}

export function candidateVisibilityLabel(visibility: string): string {
  return CANDIDATE_VISIBILITY_LABELS[visibility] ?? (visibility === "" ? "未标注" : visibility);
}

export function candidateReasonLabel(reason: string): string {
  return CANDIDATE_REASON_LABELS[reason] ?? reason;
}

// memory.search 只接受 private、world 与 group:<room> 三种作用域；by_scope 里
// 出现的 self 不在检索入口的可选范围内，因此不列进选择器。
export function scopeOptions(byScope: MemoryScopeCount[], active: string): MemoryScopeOption[] {
  const options: MemoryScopeOption[] = [
    { value: "private", label: scopeLabel("private") },
    { value: "world", label: scopeLabel("world") },
  ];
  for (const row of byScope) {
    if (!row.scope.startsWith("group:")) continue;
    options.push({ value: row.scope, label: scopeLabel(row.scope) });
  }
  if (!options.some((option) => option.value === active)) {
    options.push({ value: active, label: scopeLabel(active) });
  }
  return options;
}

export function claimText(claim: { subject: string; predicate: string; object: string }): string {
  return [claim.subject, claim.predicate, claim.object].filter((part) => part !== "").join(" · ");
}

// 事实行优先显示叙述；Core 没给叙述时退回陈述三段，两者都没有就如实说没有。
export function personFactText(fact: MemoryPersonFact): string {
  if (fact.narrative !== "") return fact.narrative;
  const claim = claimText(fact);
  return claim === "" ? "（这条事实没有叙述）" : claim;
}

export function formatConfidence(value: number | null): string {
  if (value === null) return "未记录";
  return Math.round(value * 100) + "%";
}

export function formatStrength(value: number | undefined): string {
  if (value === undefined) return "未返回";
  return value.toFixed(2);
}

export function formatMetricValue(value: number | null): string {
  return value === null ? "未记录" : String(value);
}

export function formatMemoryTime(value: string): string {
  if (value === "") return "未记录";
  const when = new Date(value);
  if (Number.isNaN(when.getTime())) return value;
  return when.toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function scopeTagSummary(tags: MemoryScopeTags | undefined): string {
  if (tags === undefined) return "未返回";
  const parts = [
    tags.owner === "" ? "" : "所有者 " + tags.owner,
    tags.subject === "" ? "" : "主体 " + tags.subject,
    tags.audience.length === 0 ? "" : "受众 " + tags.audience.join("、"),
    tags.context === "" ? "" : "场景 " + tags.context,
    tags.relation === "" ? "" : "关系 " + tags.relation,
    tags.sensitivity === "" ? "" : "敏感度 " + tags.sensitivity,
    tags.inference === "" ? "" : "推断 " + tags.inference,
    tags.retention === "" ? "" : "保留 " + tags.retention,
    tags.role === "" ? "" : "角色 " + tags.role,
    tags.device === "" ? "" : "设备 " + tags.device,
  ].filter((part) => part !== "");
  return parts.length === 0 ? "Core 返回了空的标签" : parts.join("；");
}
