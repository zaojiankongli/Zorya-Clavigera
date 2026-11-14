// 管理端的读数直接来自 Core 应答，字段类型不固定；这里把 unknown 收敛成可读文本。
// Core 用 None 表示「这一项没接入」，页面统一写成「未接入」，与「开着但计数为零」区分开。
export function errorText(cause: unknown): string {
  if (cause instanceof Error) return cause.message;
  if (typeof cause === "string") return cause;
  if (typeof cause === "number" || typeof cause === "boolean") return String(cause);
  return "未能读取（错误信息不是可显示的文本）";
}

export function formatScalar(value: unknown): string {
  if (value === null || value === undefined) return "未接入";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) return String(value.length) + " 项";
  if (typeof value === "object") return "已接入";
  return "—";
}

export type StatusRow = { key: string; text: string };

export function statusEntries(value: unknown): StatusRow[] {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return [];
  return Object.entries(value as Record<string, unknown>).map(([key, entry]) => ({
    key,
    text: formatScalar(entry),
  }));
}
