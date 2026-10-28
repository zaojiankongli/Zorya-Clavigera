import { CubismFramework } from "../../vendor/cubism/dist/live2dcubismframework";
import { CubismUserModel } from "../../vendor/cubism/dist/model/cubismusermodel";
import { CubismMatrix44 } from "../../vendor/cubism/dist/math/cubismmatrix44";
import { CubismShaderManager_WebGL } from "../../vendor/cubism/dist/rendering/cubismshader_webgl";
import { ACubismMotion } from "../../vendor/cubism/dist/motion/acubismmotion";
import type { CubismMotion } from "../../vendor/cubism/dist/motion/cubismmotion";
import type { AvatarRenderer, PresentationState } from "./types";

import { faceShape } from "./moodFace";
import { loadCubismCore } from "./cubismCore";

const base = "/live2d/dujiaoshou_4/";

// A 4x4 identity, shared: CubismMatrix44's constructor AND loadIdentity() each
// allocate a Float32Array(16), and the draw loop used to build a new matrix every
// frame (30/s). setMatrix() copies element-wise and scale()/translate() only
// assign, so resetting from this constant is a complete per-frame reset.
const IDENTITY = new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);

class CompanionModel extends CubismUserModel {
  motions = new Map<string, CubismMotion>();
  parameters = new Set<string>();
  focus = { x: 0, y: 0 };
  elapsed = 0;
  lip = 0;
  state: PresentationState | null = null;

  initializeParameters() {
    for (let i = 0; i < this._model.getParameterCount(); i++) {
      this.parameters.add(this._model.getParameterId(i).getString());
    }
  }

  parameter(name: string, value: number, weight = 1) {
    if (this.parameters.has(name)) {
      this._model.setParameterValueById(CubismFramework.getIdManager().getId(name), value, weight);
    }
  }

  play(name: string, priority = 2) {
    const motion = this.motions.get(name);
    if (motion) this._motionManager.startMotionPriority(motion, false, priority);
  }

  update(dt: number) {
    this.elapsed += dt;
    this._model.loadParameters();
    if (this._motionManager.isFinished()) this.play("idle", 1);
    this._motionManager.updateMotion(this._model, dt);
    this._model.saveParameters();
    this._dragManager.set(this.focus.x, this.focus.y);
    this._dragManager.update(dt);
    this.parameter("ParamAngleX", this._dragManager.getX() * 18, 0.4);
    this.parameter("ParamAngleY", this._dragManager.getY() * 12, 0.4);
    this.parameter("ParamEyeBallX", this._dragManager.getX(), 0.65);
    this.parameter("ParamEyeBallY", this._dragManager.getY(), 0.65);
    this.parameter("ParamBreath", (Math.sin(this.elapsed * 1.7) + 1) / 2);
    const blinkPhase = this.elapsed % 4.7;
    const blink = blinkPhase < 0.18 ? Math.abs(blinkPhase - 0.09) / 0.09 : 1;
    this.parameter("ParamEyeLOpen", blink);
    this.parameter("ParamEyeROpen", blink);
    // P-319/P-324: the same rule the canvas avatar uses (avatar/moodFace.ts).
    // Before it, this line read `expression` only, and nothing in production ever
    // sends the presentation set command -- so expression stays "neutral" and the
    // Live2D face stayed still while her mood moved.
    //
    // NOTE the honest scope: `faceShape` answers six shapes, but only `smile` and
    // `frown` are drawn here. `surprised` / `thinking` / `blink` have no verified
    // parameter on this model (blink is driven by `blink` above, not by mood), and
    // inventing parameters for a model I cannot run would be a guess, not a fix.
    const face = faceShape(this.state);
    if (face === "smile") this.parameter("ParamMouthForm", 0.7, 0.7);
    else if (face === "frown") this.parameter("ParamMouthForm", -0.7, 0.7);
    this._physics?.evaluate(this._model, dt);
    // Motions may include mouth curves. The mouth opens only while speech is
    // happening: the playback layer (E8) drives this.lip from the audio
    // envelope, Core's semantic lip_sync contributes its own level, and max
    // merges them — silence stays silent only when both sources are silent.
    const semanticActive = this.state?.lip_sync.active
      ? Math.max(0, Math.min(1, this.state.lip_sync.level)) : 0;
    this.parameter("ParamMouthOpenY", Math.max(semanticActive, this.lip));
    this._model.update();
  }

  bounds() {
    let left = Infinity, right = -Infinity, bottom = Infinity, top = -Infinity;
    for (let i = 0; i < this._model.getDrawableCount(); i++) {
      if (this._model.getDrawableOpacity(i) < 0.01) continue;
      const vertices = this._model.getDrawableVertices(i);
      for (let j = 0; j < vertices.length; j += 2) {
        left = Math.min(left, vertices[j]); right = Math.max(right, vertices[j]);
        bottom = Math.min(bottom, vertices[j + 1]); top = Math.max(top, vertices[j + 1]);
      }
    }
    return { left, right, bottom, top };
  }

  override release() {
    super.release();
    this.motions.forEach((motion) => ACubismMotion.delete(motion));
    this.motions.clear();
  }
}

export class CubismAvatarRenderer implements AvatarRenderer {
  readonly id = "cubism-5-r5";
  private canvas: HTMLCanvasElement | null = null;
  private gl: WebGLRenderingContext | null = null;
  private model: CompanionModel | null = null;
  private textures: WebGLTexture[] = [];
  private abort = new AbortController();
  private disposed = false;
  private loading = false;
  private frame = 0;
  private previous = 0;
  private bounds = { left: -1, right: 1, top: 1, bottom: -1 };
  private state: PresentationState | null = null;
  private touchedAt = 0;
  // The shell keeps this component mounted while the chat view is hidden (v-show),
  // so the WebGL context, the parsed model and the uploaded texture survive a trip
  // to settings -- but a hidden canvas must not keep a 30 fps loop alive.
  private visible = true;
  private frames = 0;
  private readonly matrix = new CubismMatrix44();
  // Reused per frame; setRenderState is called synchronously before drawModel().
  private readonly viewport: number[] = [0, 0, 0, 0];

  private async bytes(file: string) {
    const response = await fetch(base + file, { signal: this.abort.signal });
    if (!response.ok) throw new Error(`模型文件加载失败 (${response.status})`);
    return response.arrayBuffer();
  }

  async mount(canvas: HTMLCanvasElement) {
    this.loading = true;
    this.canvas = canvas;
    try {
      // Idempotent: AvatarStage awaits this before importing this module (the core
      // must exist when the framework is evaluated); calling it again here keeps
      // the module self-contained for any other caller.
      await loadCubismCore();
      this.abort.signal.throwIfAborted();
      if (!CubismFramework.isStarted()) CubismFramework.startUp();
      if (!CubismFramework.isInitialized()) CubismFramework.initialize();
      const response = await fetch(base + "dujiaoshou_4.model3.json", { signal: this.abort.signal });
      if (!response.ok) throw new Error("模型配置加载失败");
      const config = await response.json() as { FileReferences: { Moc: string; Physics: string; Textures: string[] } };
      const refs = config.FileReferences;
      const names = ["idle", "login", "touch_head"];
      const [moc, physics, ...motions] = await Promise.all([
        this.bytes(refs.Moc), this.bytes(refs.Physics),
        ...names.map((name) => this.bytes(`motions/${name}.motion3.json`)),
      ]);
      this.abort.signal.throwIfAborted();
      const gl = canvas.getContext("webgl", { alpha: true, premultipliedAlpha: true, antialias: true });
      if (!gl) throw new Error("此设备暂时无法启用 WebGL");
      this.gl = gl;
      const model = new CompanionModel();
      this.model = model;
      model.loadModel(moc, true);
      if (!model.getModel()) throw new Error("模型无法解析");
      model.initializeParameters();
      model.loadPhysics(physics, physics.byteLength);
      motions.forEach((buffer, i) => {
        const motion = model.loadMotion(buffer, buffer.byteLength, names[i]);
        if (!motion) throw new Error("模型动作无法解析");
        // Cubism leaves these lists null until explicitly configured. Blink and
        // lip sync are applied by CompanionModel.update, not motion effect curves.
        motion.setEffectIds([], []);
        model.motions.set(names[i], motion);
      });
      model.update(0);
      this.bounds = model.bounds();
      if (!Number.isFinite(this.bounds.left)) throw new Error("模型没有可显示的画面");
      model.createRenderer(canvas.width, canvas.height);
      const renderer = model.getRenderer();
      renderer.startUp(gl);
      renderer.setIsPremultipliedAlpha(true);
      for (const [index, file] of refs.Textures.entries()) {
        const buffer = await this.bytes(file);
        this.abort.signal.throwIfAborted();
        const url = URL.createObjectURL(new Blob([buffer], { type: "image/png" }));
        const image = new Image();
        try {
          image.src = url;
          await image.decode();
          this.abort.signal.throwIfAborted();
          const texture = gl.createTexture();
          if (!texture) throw new Error("模型纹理创建失败");
          this.textures.push(texture);
          gl.bindTexture(gl.TEXTURE_2D, texture);
          gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, 1);
          gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
          renderer.bindTexture(index, texture);
        } finally { URL.revokeObjectURL(url); }
      }
      renderer.loadShaders("/vendor/cubism/shaders/");
      const shader = CubismShaderManager_WebGL.getInstance().getShader(gl);
      const deadline = performance.now() + 15000;
      while (!shader._isShaderLoaded) {
        this.abort.signal.throwIfAborted();
        if (performance.now() > deadline) throw new Error("模型着色器加载超时");
        await new Promise((resolve) => window.setTimeout(resolve, 25));
      }
      this.abort.signal.throwIfAborted();
      model.play("login");
      if (this.state) this.apply(this.state);
      // A renderer mounted while hidden (the presence scene is v-show'd, not v-if'd)
      // must not start a loop it will not use.
      if (this.visible) this.frame = requestAnimationFrame(this.draw);
    } catch (error) {
      this.cleanup();
      throw error;
    } finally {
      this.loading = false;
      if (this.disposed) this.cleanup();
    }
  }

  private draw = (now: number) => {
    if (this.disposed || !this.visible || !this.canvas || !this.gl || !this.model) return;
    this.frame = requestAnimationFrame(this.draw);
    if (document.hidden) { this.previous = 0; return; }
    const canvas = this.canvas, gl = this.gl;
    // A v-show'd ancestor leaves the canvas in the DOM with a 0x0 box. Resizing
    // the drawing buffer down to 1x1 and drawing into it was pure waste, and the
    // next visible frame paid to resize it back.
    const cssW = canvas.clientWidth, cssH = canvas.clientHeight;
    if (!cssW || !cssH) { this.previous = 0; return; }
    if (now - this.previous < 1000 / 30) return;
    const dt = this.previous ? Math.min((now - this.previous) / 1000, 0.1) : 0;
    this.previous = now;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.max(1, Math.round(cssW * dpr));
    const h = Math.max(1, Math.round(cssH * dpr));
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    this.model.update(dt);
    const b = this.bounds;
    const scale = Math.min(w / (b.right - b.left), h / (b.top - b.bottom)) * 0.91;
    const matrix = this.matrix;
    matrix.setMatrix(IDENTITY);
    matrix.scale(scale * 2 / w, scale * 2 / h);
    matrix.translate(-(b.left + b.right) * scale / w, -(b.bottom + b.top) * scale / h);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, w, h);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    const renderer = this.model.getRenderer();
    renderer.setMvpMatrix(matrix);
    this.viewport[0] = 0; this.viewport[1] = 0; this.viewport[2] = w; this.viewport[3] = h;
    // `null` is the default framebuffer in WebGL; the vendored signature types the
    // parameter as WebGLFramebuffer only, so it is widened at this one call site
    // rather than asserting a non-null value that the runtime does not have.
    renderer.setRenderState(null as unknown as WebGLFramebuffer, this.viewport);
    renderer.drawModel();
    // Liveness hook for the runtime probes (no app code reads it; the e2e gate
    // watches .avatar-stage[data-ready]). Counting in a field avoids a DOM
    // attribute READ on every frame just to increment what we last wrote.
    this.frames += 1;
    canvas.dataset.frame = String(this.frames);
  };

  /**
   * Pause/resume the render loop without tearing the renderer down. The presence
   * scene is hidden with v-show when the user opens settings or toggles 专心聊天,
   * so this is what keeps the ~1.9 MB of model + texture from being re-fetched,
   * re-decoded and re-uploaded every time they come back.
   */
  setVisible(visible: boolean) {
    if (this.visible === visible) return;
    this.visible = visible;
    if (visible) {
      if (!this.disposed && this.canvas && this.model && !this.frame) {
        this.previous = 0;
        this.frame = requestAnimationFrame(this.draw);
      }
    } else {
      cancelAnimationFrame(this.frame);
      this.frame = 0;
    }
  }

  apply(state: PresentationState) {
    const oldMotion = this.state?.motion;
    this.state = state;
    if (!this.model) return;
    this.model.state = state;
    // E8: semantic lip level is remembered, not written onto the model — the
    // playback layer writes this.model.lip directly, and update() merges the
    // two with max so neither source can silence the other (a semantic "she
    // is speaking" patch survives playback silence; playback moves the mouth
    // without waiting for a patch).
    this.setFocus(state.gaze.x, state.gaze.y);
    if (state.motion === "wave" && oldMotion !== "wave") this.model.play("login");
    if (state.motion === "nod" && oldMotion !== "nod") this.model.play("touch_head");
  }
  setLipLevel(level: number) { if (this.model) this.model.lip = Math.max(0, Math.min(1, level)); }
  setFocus(x: number, y: number) {
    if (this.model) this.model.focus = { x: Math.max(-1, Math.min(1, x)), y: Math.max(-1, Math.min(1, y)) };
  }
  touch() {
    if (performance.now() - this.touchedAt > 1800) {
      this.model?.play("touch_head");
      this.touchedAt = performance.now();
    }
  }
  private cleanup() {
    this.model?.release(); this.model = null;
    this.textures.forEach((texture) => this.gl?.deleteTexture(texture));
    this.textures = [];
    if (this.gl) this.gl.getExtension("WEBGL_lose_context")?.loseContext();
    this.gl = null;
  }
  dispose() {
    this.disposed = true;
    this.abort.abort();
    cancelAnimationFrame(this.frame);
    if (!this.loading) this.cleanup();
  }
}
