/**
 * Chinese text for Core's IPC error codes (see docs/compose/spec/core-error-text-*.md).
 *
 * WHY THIS EXISTS
 * ---------------
 * Core has 203 `make_error(...)` call sites; measured 2026-10-18, 167 of their messages
 * are English-only and only 2 are Chinese. Those messages are DIAGNOSES -- a test
 * (`test_the_refusal_names_the_state_it_found`) pins that Core forwards the reason
 * verbatim, and it should keep doing so.
 *
 * What was wrong is the OTHER end: the shell put that diagnosis where a user reads it.
 * `useCompanion` rejected with `payload.message` and panels render the caught error, so
 * a Chinese user could be shown "goals not initialized" as the primary sentence -- and
 * measured, 9 panels both print an error binding and assign one from an IPC catch.
 *
 * So the fix is here, at the boundary, rather than in 167 Core strings: the CODE picks a
 * Chinese sentence, and the diagnosis is kept alongside it as labelled detail (the same
 * shape the vault panel uses for a failed conversion).
 *
 * `tests/test_core_error_text_covers_codes.py` cross-checks this table against the codes
 * Core actually emits, so adding a new `make_error("...")` without text fails the suite.
 */

/** Every code Core emits via a literal `make_error("code", ...)`, with its Chinese sentence. */
export const CORE_ERROR_TEXT: Record<string, string> = {
  agreement_error: "约定操作失败",
  bad_request: "请求格式不合法",
  confirmation_required: "需要先确认才能继续",
  consent_required: "需要先取得同意",
  conversation_error: "对话处理失败",
  copresence_error: "共处状态更新失败",
  entity_error: "这条记忆条目的操作失败",
  goal_error: "目标操作失败",
  identity_error: "身份信息操作失败",
  index_error: "索引操作失败",
  initiative_error: "主动提议操作失败",
  internal_error: "核心内部出错",
  invalid_request: "请求内容不合法",
  life_error: "日常状态操作失败",
  lineage_error: "实例身份操作失败",
  migration_error: "迁移包操作失败",
  not_found: "没有找到对应的内容",
  onboarding_error: "引导流程出错",
  presentation_error: "表现层更新失败",
  project_error: "项目操作失败",
  reflection_error: "回顾操作失败",
  shared_activity_error: "共同活动操作失败",
  sim_error: "模拟运行出错",
  step_error: "步骤操作失败",
  unauthorized: "本机连接的凭据不合法",
  unavailable: "该能力当前不可用",
  unknown_command: "无法识别的指令",
  unsupported_protocol: "协议版本不受支持",
  vault_error: "保险库操作失败",
  voice_error: "语音操作失败",
};

/** Shown when the code is one this build does not know, or arrives without a message. */
export const CORE_ERROR_FALLBACK = "操作失败";

/**
 * A readable sentence for a Core error, with the diagnosis kept as detail.
 *
 * The diagnosis is never dropped: for many errors it is the whole explanation
 * (`goal_error` in a terminal state, for one), and the boot log is not where a user
 * will look. It is labelled rather than presented as the sentence, so the primary text
 * stays readable for someone who does not read English.
 */
export function describeCoreError(code: unknown, message: unknown): string {
  const key = typeof code === "string" ? code : "";
  const sentence = CORE_ERROR_TEXT[key] ?? CORE_ERROR_FALLBACK;
  const diagnosis = typeof message === "string" ? message.trim() : "";
  if (!diagnosis) return sentence;
  // The diagnosis can be long (a path, an exception); it is diagnostic material.
  return `${sentence}（技术原因：${diagnosis}）`;
}

/** True when the code has a Chinese description -- used by the coverage test. */
export function hasCoreErrorText(code: string): boolean {
  return Object.prototype.hasOwnProperty.call(CORE_ERROR_TEXT, code);
}
