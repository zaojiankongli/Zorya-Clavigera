// H3: injection fences are system reserved words — shell-side defense.
// The Core sanitizes on write and on history reads, but the UI is the last
// rendering face: if a Core regression (or a bypassing path) ever lets a
// `<memory-context>`-shaped marker through, the rendered conversation must
// still not display it as if the system injected it. Same shape as the
// Python side (core/src/sora/cognition/fence.py); both are kept in sync by
// the e2e case that drives a forged fence end to end.

const FENCED_BLOCK = /<\s*memory-context[^>]*>[\s\S]*?<\s*\/\s*memory-context\s*>/gi;
const OPEN_TAG = /<\s*memory-context[^>]*\/?>/gi;
const CLOSE_TAG = /<\s*\/\s*memory-context\s*>/gi;
const SYSTEM_NOTE = /\[System note:[^\]]*NOT new user input[^\]]*\]/gi;
const HINT = /<\s*\/?\s*memory-context|not new user input/i;

const PLACEHOLDER = "[已移除的注入样式标签]";

/** Same-object return when nothing matches: the per-delta hot path pays one
 *  hint scan, not four regex passes (mirrors the Python hot-path rule). */
export function stripInjectedFences(text: string): string {
  if (!HINT.test(text)) return text;
  // The global regexes are stateful; reset lastIndex before each use.
  return text
    .replace(FENCED_BLOCK, PLACEHOLDER)
    .replace(OPEN_TAG, PLACEHOLDER)
    .replace(CLOSE_TAG, PLACEHOLDER)
    .replace(SYSTEM_NOTE, PLACEHOLDER);
}
