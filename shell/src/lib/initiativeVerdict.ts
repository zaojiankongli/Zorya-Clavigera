import type { InitiativeVerdict } from "../composables/useCompanion";

/**
 * Core 对一条提议的裁定：`allowed` 与 `reason` 由 Core 给出。
 *
 * 读不到就抛。替 Core 编一条「不允许」会让面板把一次请求失败显示成
 * 「暂不出现（时机还没到）」，而那句判决 Core 从没下过。两个数据层（主窗的
 * `useCompanion` 与管理端的 `useAdminInitiatives`）共用这一份校验，读法因此只有一条。
 */
export function initiativeVerdictFrom(payload: Record<string, unknown>): InitiativeVerdict {
  const allowed = payload.allowed;
  const reason = payload.reason;
  if (typeof allowed !== "boolean" || typeof reason !== "string" || reason.length === 0) {
    throw new Error("initiative.arbitrate 的应答缺少裁定");
  }
  return { allowed, reason };
}
