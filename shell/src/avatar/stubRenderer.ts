import type { AvatarRenderer, PresentationState } from "./types";

import { faceShape } from "./moodFace";

// 占位渲染器按面形上色（G8）。四个新形状各有自己的颜色，否则 canvas 上它们
// 与 smile/frown 完全一样——那正是「新情绪没有视觉区分」这一条本身。
const COLOR: Record<string, string> = {
  neutral: "#f2d0b0",
  smile: "#f7c6a0",
  frown: "#d8c4b8",
  surprised: "#f0c8b4",
  thinking: "#e8d4c0",
  grin: "#ffbf8a",
  laugh: "#f9b489",
  puzzled: "#d9cfe0",
  bashful: "#f0c4c8",
};

/**
 * M0 placeholder renderer: proves AI semantic params change the stage.
 * Replace with Cubism or custom mesh runtime without changing Core protocol.
 */
export class StubAvatarRenderer implements AvatarRenderer {
  readonly id = "stub";
  private canvas: HTMLCanvasElement | null = null;
  private ctx: CanvasRenderingContext2D | null = null;
  private state: PresentationState = {
    emotion: "neutral",
    expression: "neutral",
    motion: "idle",
    gaze: { x: 0, y: 0 },
    lip_sync: { active: false, level: 0 },
    listen: { active: false },
  };
  private lipLevel = 0;
  private raf = 0;
  private t0 = 0;

  // The port is async (the real renderer fetches model bytes); this stub has
  // nothing to await, and returning a resolved promise keeps the two
  // interchangeable at the call site.
  mount(canvas: HTMLCanvasElement): Promise<void> {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.t0 = performance.now();
    const loop = () => {
      this.draw();
      this.raf = requestAnimationFrame(loop);
    };
    this.raf = requestAnimationFrame(loop);
    return Promise.resolve();
  }

  apply(state: PresentationState): void {
    this.state = { ...state };
  }

  setLipLevel(level: number): void {
    this.lipLevel = Math.max(0, Math.min(1, level));
  }

  dispose(): void {
    cancelAnimationFrame(this.raf);
    this.canvas = null;
    this.ctx = null;
  }

  private draw(): void {
    const ctx = this.ctx;
    const canvas = this.canvas;
    if (!ctx || !canvas) return;
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);

    const t = (performance.now() - this.t0) / 1000;
    const s = this.state;
    // P-324: one answer for "what is her face doing", used by every branch below.
    const face = faceShape(s);
    let bob = 0;
    let tilt = 0;
    if (s.motion === "nod") bob = Math.sin(t * 8) * 6;
    if (s.motion === "shake") tilt = Math.sin(t * 10) * 0.08;
    if (s.motion === "wave") bob = Math.sin(t * 4) * 3;

    const cx = w / 2;
    const cy = h / 2 + 8 + bob;
    const r = Math.min(w, h) * 0.28;

    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(tilt);

    // face
    ctx.fillStyle = COLOR[face] ?? COLOR.neutral;
    ctx.beginPath();
    ctx.ellipse(0, 0, r * 0.9, r, 0, 0, Math.PI * 2);
    ctx.fill();

    // hair hint
    ctx.fillStyle = "#5a4636";
    ctx.beginPath();
    ctx.ellipse(0, -r * 0.55, r * 0.95, r * 0.55, 0, Math.PI, 0);
    ctx.fill();

    // eyes
    const eyeY = -r * 0.1;
    const eyeDX = r * 0.32;
    const gazeX = s.gaze.x * 4;
    const gazeY = s.gaze.y * 3;
    // P-324: these are all the shared rule now (avatar/moodFace.ts). It used to be
    // four separate reads of `expression`/`emotion` in this function.
    let eyeOpen = 1;
    if (face === "blink") eyeOpen = 0.15;
    else if (face === "surprised") eyeOpen = 1.3;

    ctx.fillStyle = "#2a221c";
    for (const sign of [-1, 1]) {
      ctx.save();
      ctx.translate(sign * eyeDX + gazeX, eyeY + gazeY);
      ctx.scale(1, eyeOpen);
      ctx.beginPath();
      ctx.arc(0, 0, r * 0.1, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }

    // brows
    ctx.strokeStyle = "#3d2e24";
    ctx.lineWidth = 3;
    ctx.beginPath();
    // G8: 眉毛也按形状分开。困惑是一边抬一边压（不对称才是困惑的样子），
    // 窘迫是两边一起压低。
    const browLift = face === "surprised" || face === "puzzled" || face === "grin" ? -6 : 0;
    const browFrown = face === "frown" ? 4 : 0;
    const browAsym = face === "puzzled" ? 5 : 0;
    const browDown = face === "bashful" ? 5 : 0;
    ctx.moveTo(-eyeDX - 12, eyeY - 18 + browLift + browFrown + browAsym + browDown);
    ctx.lineTo(-eyeDX + 12, eyeY - 20 + browLift + browDown);
    ctx.moveTo(eyeDX - 12, eyeY - 20 + browLift + browDown);
    ctx.lineTo(eyeDX + 12, eyeY - 18 + browLift + browFrown + browDown);
    ctx.stroke();

    // mouth — E8 merge rule: playback level (this.lipLevel, driven by the
    // audio envelope) and Core's semantic lip_sync merge with max, gated by
    // the semantic source's own active flag. Silence stays silent only when
    // both sources are silent.
    const semantic = s.lip_sync.active ? s.lip_sync.level : 0;
    const lip = Math.max(this.lipLevel, semantic);
    // P-319/P-324: `face` is computed once at the top of draw() from the shared rule,
    // so the mouth, eyes, brows and dots can never disagree about what she feels.
    // G8: 四个新形状不再共用 smile/frown 的嘴形。嘴角弧度与张口程度各自不同，
    // 否则 canvas 上「兴奋」与「高兴」画出来一模一样。
    const smile = face === "smile" || face === "grin" || face === "laugh" ? 1 : 0;
    const frown = face === "frown" || face === "puzzled" ? 1 : 0;
    const wide = face === "grin" || face === "laugh" ? 1 : 0;
    ctx.strokeStyle = "#6b3a2e";
    ctx.lineWidth = 3;
    ctx.beginPath();
    const my = r * 0.35;
    if (wide && lip <= 0.05) {
      // 兴奋与好笑：张着的嘴（不说话时也张着）。
      ctx.fillStyle = "#6b3a2e";
      ctx.ellipse(0, my, r * 0.2, r * 0.16, 0, 0, Math.PI * 2);
      ctx.fill();
    } else if (lip > 0.05) {
      ctx.fillStyle = "#6b3a2e";
      ctx.ellipse(0, my, r * 0.18, r * 0.12 * (0.3 + lip), 0, 0, Math.PI * 2);
      ctx.fill();
    } else if (smile) {
      ctx.arc(0, my - 8, r * 0.22, 0.15 * Math.PI, 0.85 * Math.PI);
      ctx.stroke();
    } else if (face === "bashful") {
      // 窘迫：一条很短很紧的嘴，配合下方压低的眉毛。
      ctx.moveTo(-r * 0.07, my + 2);
      ctx.lineTo(r * 0.07, my + 2);
      ctx.stroke();
    } else if (frown) {
      ctx.arc(0, my + 16, r * 0.2, 1.15 * Math.PI, 1.85 * Math.PI);
      ctx.stroke();
    } else {
      ctx.moveTo(-r * 0.12, my);
      ctx.lineTo(r * 0.12, my);
      ctx.stroke();
    }

    ctx.restore();

    // listen ring
    if (s.listen.active) {
      ctx.strokeStyle = "rgba(138,90,43,0.45)";
      ctx.lineWidth = 4;
      ctx.beginPath();
      ctx.arc(cx, cy, r * 1.15 + Math.sin(t * 3) * 3, 0, Math.PI * 2);
      ctx.stroke();
    }

    // thinking dots
    if (face === "thinking") {
      ctx.fillStyle = "#8a5a2b";
      for (let i = 0; i < 3; i++) {
        const a = t * 2 + i * 0.7;
        ctx.beginPath();
        ctx.arc(cx + r * 0.9 + i * 10, cy - r * 0.9 + Math.sin(a) * 3, 3, 0, Math.PI * 2);
        ctx.fill();
      }
    }
  }
}
