/**
 * Chinese sentences for failures whose CAUSE is technical: Tauri command rejections,
 * Core payload fields, renderer exceptions, browser API exceptions.
 *
 * WHY THIS EXISTS
 * ---------------
 * `coreErrorText.ts` maps IPC **codes**; `gatewayErrorText.ts` maps the closed set of
 * `gateway.status` error **values**. A third family was left raw and only measured in
 * passing: direct `invoke(...)` rejections and payload fields that never go through the
 * IPC code boundary.
 *
 * Measured 2026-10-19 (shell/src scan):
 *   * `provider_config_set` rejects with plain English from Rust
 *     (`write provider config failed: ...`, `CryptProtectData failed`) and
 *     `ProviderConfig.vue` put it straight into the alert line;
 *   * `useBodySurface`, `useCompanion` (core_status / core_restart) do the same with
 *     Tauri rejection strings;
 *   * Core **payload** fields are English diagnoses too:
 *     `voice.transcribe` `{ok:false, error}` and migration `{error}`;
 *   * `AvatarStage` renders a raw renderer/import exception;
 *   * `getUserMedia` throws a raw DOMException.
 *
 * `ChannelsPanel` had already invented the right shape for its adopt failure
 * ("渠道设置没能生效（技术原因：…）") -- this module is that shape, once, so every
 * technical boundary reads the same way and a new one cannot quietly ship the English.
 *
 * The detail is NEVER dropped: it is the diagnosis support needs, and the boot log has
 * usually scrolled away. It is labelled and kept after a Chinese sentence, never used
 * as the sentence itself.
 */

/** Label used in front of the raw cause. Tests pin it so one branch cannot rename it. */
export const TECHNICAL_DETAIL_LABEL = "技术原因";

/** The raw cause as readable text; empty when there is nothing to show. */
export function technicalDetail(cause: unknown): string {
  if (cause === null || cause === undefined) return "";
  const raw =
    typeof cause === "string"
      ? cause
      : cause instanceof Error
        ? cause.message
        : // A thrown object has no readable message; JSON keeps its fields visible
          // instead of "[object Object]" (the value a bare String() would print).
          describeUnknownCause(cause);
  return raw.trim();
}

/** A non-Error thrown value, rendered without falling back to "[object Object]". */
function describeUnknownCause(cause: unknown): string {
  try {
    const encoded = JSON.stringify(cause);
    if (encoded && encoded !== "{}") return encoded;
  } catch {
    // A cyclic object cannot be encoded; the constructor name is still honest.
  }
  return Object.prototype.toString.call(cause);
}

/**
 * `sentence` in Chinese, with the technical cause kept as labelled detail.
 *
 * A missing/blank cause returns the sentence alone -- never "技术原因：" with nothing
 * after it.
 */
export function describeTechnicalFailure(sentence: string, cause: unknown): string {
  const detail = technicalDetail(cause);
  if (!detail) return sentence;
  return `${sentence}（${TECHNICAL_DETAIL_LABEL}：${detail}）`;
}

/** 没有任何可读内容时的那一句；与 `coreErrorText.CORE_ERROR_FALLBACK` 是同一句。 */
export const ERROR_SENTENCE_FALLBACK = "操作失败";

/**
 * The sentence to show for a cause that already IS the sentence (a rejected command
 * carrying Chinese text), with nothing readable falling back to the shared
 * "操作失败".
 *
 * Bare `String(cause)` reads "Error: 连接已断开" for an Error -- an English prefix in
 * a Chinese interface -- and "[object Object]" for a thrown object. Measured on this
 * shell: the app-level banner (`App.vue` `role="alert"`) and the panel error lines
 * were the last places printing that prefix.
 */
export function errorSentence(cause: unknown): string {
  return technicalDetail(cause) || ERROR_SENTENCE_FALLBACK;
}
