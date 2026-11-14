import type { PresentationState } from "./types";

/** What her face is doing, from Core's semantic presentation (P-319/P-324).
 *
 * Two renderers draw the same state: `stubRenderer` (canvas, the e2e default) and
 * `cubismRenderer` (the real Live2D model). Measured 2026-10-28: they disagreed.
 * stub answered `expression === "smile" || emotion === "happy"`, while cubism only
 * looked at `expression` -- and since nothing in production ever sends the
 * presentation `set` command, `expression` is always "neutral". So once Core started
 * deriving `emotion` from her mood (P-317), the canvas avatar smiled and the Live2D
 * model did not: the fix was invisible in the product people actually run.
 *
 * P-324 finished the job: `stubRenderer` still read `emotion` in four more places
 * (surprised -> wide eyes and raised brows, sad -> frown brows, thinking -> the three
 * dots), so the rule lived in two places. Everything that answers "what is her face
 * doing" now comes from here.
 *
 * Precedence: `expression` is the explicit channel and wins; `emotion` is what she
 * actually feels and is what moves the face by default. A face can only do one of
 * these at a time, which is why this returns one shape instead of several booleans
 * (the old code could answer both smile and frown when the two channels disagreed).
 */
export type FaceShape =
  | "smile"
  | "frown"
  | "surprised"
  | "blink"
  | "thinking"
  // R6 的四个新情绪各自有形状（G8）：共用 smile/frown 时观众看到的是同一张脸。
  | "grin"
  | "laugh"
  | "puzzled"
  | "bashful"
  | "neutral";

export function faceShape(state: PresentationState | null): FaceShape {
  // The explicit channel first.
  switch (state?.expression) {
    case "smile":
      return "smile";
    case "frown":
      return "frown";
    case "wide_eyes":
      return "surprised";
    case "blink":
      return "blink";
    default:
      break;
  }
  // Then what she actually feels.
  switch (state?.emotion) {
    case "happy":
      return "smile";
    case "sad":
      return "frown";
    case "surprised":
      return "surprised";
    case "thinking":
      return "thinking";
    // 四个新情绪不再共用旧形状：兴奋是张嘴的笑，好笑是闭眼笑，困惑是歪着的眉，
    // 窘迫是低头避开视线。
    case "excited":
      return "grin";
    case "amused":
      return "laugh";
    case "confused":
      return "puzzled";
    case "embarrassed":
      return "bashful";
    default:
      return "neutral";
  }
}
