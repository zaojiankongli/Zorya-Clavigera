import type { PresentationState } from "./types";

/** What her face is doing, from Core's semantic presentation (P-319).
 *
 * Two renderers draw the same state: `stubRenderer` (canvas, the e2e default) and
 * `cubismRenderer` (the real Live2D model). Measured 2026-10-28: they disagreed.
 * stub already answered `expression === "smile" || emotion === "happy"`, while
 * cubism only looked at `expression` -- and since nothing in production ever calls
 * nothing in production ever sends the presentation `set` command, `expression` is
 * always "neutral". So once Core started
 * deriving `emotion` from her mood (P-317), the canvas avatar smiled and the
 * Live2D model did not: the fix was invisible in the product people actually run.
 *
 * One rule, one place. A face cannot smile and frown at once, so this answers a
 * single shape instead of two independent booleans (the old code could return both
 * when `expression` and `emotion` disagreed). `expression` is the explicit channel
 * and wins; `emotion` is what she actually feels, and is what moves the face by
 * default.
 */
export type FaceShape = "smile" | "frown" | "neutral";

export function faceShape(state: PresentationState | null): FaceShape {
  if (state?.expression === "smile") return "smile";
  if (state?.expression === "frown") return "frown";
  if (state?.emotion === "happy") return "smile";
  if (state?.emotion === "sad") return "frown";
  return "neutral";
}
