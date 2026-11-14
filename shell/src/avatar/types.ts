/** Semantic presentation driven by companion core / AI. */
export type Emotion =
  | "neutral"
  | "happy"
  | "sad"
  | "surprised"
  | "thinking"
  | "listening"
  | "excited"
  | "amused"
  | "confused"
  | "embarrassed";

export type Expression =
  | "neutral"
  | "smile"
  | "blink"
  | "frown"
  | "wide_eyes"
  | "laugh"
  | "pout"
  | "blush";
export type Motion = "idle" | "nod" | "shake" | "wave" | "tilt" | "shrug";

export type PresentationState = {
  emotion: Emotion;
  expression: Expression;
  motion: Motion;
  gaze: { x: number; y: number };
  lip_sync: { active: boolean; level: number };
  listen: { active: boolean };
  renderer?: string;
};

/** Presentation-only port. Memory, emotion and relationship remain in Core. */
export interface AvatarRenderer {
  readonly id: string;
  mount(canvas: HTMLCanvasElement): Promise<void>;
  apply(state: PresentationState): void;
  setLipLevel(level: number): void;
  setFocus?(x: number, y: number): void;
  touch?(): void;
  dispose(): void;
}
