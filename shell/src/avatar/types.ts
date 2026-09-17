/** Semantic presentation driven by companion core / AI. */
export type Emotion =
  | "neutral"
  | "happy"
  | "sad"
  | "surprised"
  | "thinking"
  | "listening";

export type Expression = "neutral" | "smile" | "blink" | "frown" | "wide_eyes";
export type Motion = "idle" | "nod" | "shake" | "wave";

export type PresentationState = {
  emotion: Emotion;
  expression: Expression;
  motion: Motion;
  gaze: { x: number; y: number };
  lip_sync: { active: boolean; level: number };
  listen: { active: boolean };
  renderer?: string;
};

/**
 * Shell-side rendering port. M0 ships StubAvatarRenderer.
 * Future: CubismAvatarRenderer or CustomMeshAvatarRenderer — same contract.
 */
export interface AvatarRenderer {
  readonly id: string;
  mount(canvas: HTMLCanvasElement): Promise<void>;
  apply(state: PresentationState): void;
  setLipLevel(level: number): void;
  dispose(): void;
}
