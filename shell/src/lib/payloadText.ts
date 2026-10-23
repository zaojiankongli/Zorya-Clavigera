/**
 * A payload field as display text.
 *
 * Core sends `Record<string, unknown>` payloads, so a field the shell renders can
 * arrive as anything. `String(value)` on an object prints "[object Object]" -- a
 * line of the interface showing a debug artefact -- so a non-primitive reads as
 * "no text" instead. Numbers and booleans are legitimate text; objects are not.
 */
export function payloadText(value: unknown): string {
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return "";
}
