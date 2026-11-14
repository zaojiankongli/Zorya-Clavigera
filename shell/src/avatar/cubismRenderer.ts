import { CubismFramework } from "../../vendor/cubism/dist/live2dcubismframework";
import { CubismUserModel } from "../../vendor/cubism/dist/model/cubismusermodel";
import { CubismMatrix44 } from "../../vendor/cubism/dist/math/cubismmatrix44";
import { CubismShaderManager_WebGL } from "../../vendor/cubism/dist/rendering/cubismshader_webgl";
import { ACubismMotion } from "../../vendor/cubism/dist/motion/acubismmotion";
import type { CubismMotion } from "../../vendor/cubism/dist/motion/cubismmotion";
import type { AvatarRenderer, Emotion, PresentationState } from "./types";

import { faceShape } from "./moodFace";
import { loadCubismCore } from "./cubismCore";
import { ProjectionViolationError, SORA_OWNED_SPEECH_PARAMS } from "./speechOwnership";
import { loadLive2DProfile, type Live2DModelEntry } from "./soullinkProfile";
import type { MotionJson } from "./motionLease";
import { curveParameterIds, leaseFrom } from "./motionLease";
import { gestureForChange } from "./emotionMotion";

// A 4x4 identity, shared: CubismMatrix44's constructor AND loadIdentity() each
// allocate a Float32Array(16), and the draw loop used to build a new matrix every
// frame (30/s). setMatrix() copies element-wise and scale()/translate() only
// assign, so resetting from this constant is a complete per-frame reset.
const IDENTITY = new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);

class CompanionModel extends CubismUserModel {
  motions = new Map<string, CubismMotion>();
  // 常驻 motion 的语义名（profile motionMap 里 loop: true 的那个）：
  // isFinished 后的重播与租约判定都按它，清单来自声明，不再硬编码。
  idleMotionName = "idle";
  parameters = new Set<string>();
  focus = { x: 0, y: 0 };
  elapsed = 0;
  lip = 0;
  state: PresentationState | null = null;
  // 原生 motion 租约（motionLease.ts）：一次性 motion（wave、nod）播放期间，
  // 其曲线动画的参数归 motion 所有，常驻程序化写入（ambient）让位；idle
  // 重播时归还（leased = null）。常驻 idle motion 本身不租借。租约集合在
  // mount 时从真实 motion3.json 的曲线构建（curveParameterIds + leaseFrom，
  // 口型除外）。
  //
  // 这里的名字是 profile 的 motionMap 语义名，与 Core 表现层词表同一套：
  // `motions` 表就是按那批键注册的，写成文件里的名字（login / touch_head）
  // 会查不到，play() 静默返回，动作永远不会发生。
  motionLeases: Map<string, ReadonlySet<string>> = new Map();
  leased: ReadonlySet<string> | null = null;
  // P2/P3 参数 owner 表：engine 的 speech/idle projection 只拥有 head/body/
  // gaze/expression accent 的增量，叠加在 drag/mood 写入之上（idle 仅安静
  // 期间，speech 仅说话期间，两者互斥）；ParamMouthOpenY/ParamEyeLOpen/
  // ParamEyeROpen/ParamBreath 永远归下面的手写 lip/blink/breath 逻辑，
  // setSpeechProjection/setIdleProjection 会拒绝这些键。
  speechProjection: Record<string, number> | null = null;
  idleProjection: Record<string, number> | null = null;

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

  /**
   * 常驻程序化写入（drag/呼吸/眨眼/mood）：一次性 motion 播放期间让位给
   * 租约参数——motion 的曲线每帧写同批参数，常驻写入原样盖掉手势。
   * 口型（ParamMouthOpenY）不在租约内（E8 语音内容），lip 写入不走这里。
   */
  ambient(name: string, value: number, weight = 1) {
    if (this.leased?.has(name)) return;
    this.parameter(name, value, weight);
  }

  play(name: string, priority = 2) {
    const motion = this.motions.get(name);
    if (!motion) return;
    this._motionManager.startMotionPriority(motion, false, priority);
    // 常驻 motion（loop 声明）不租借——程序化层叠在 idle 之上是有意分层
    // （ambient drift）；一次性 motion 租借它动画的参数。
    this.leased = name === this.idleMotionName ? null : (this.motionLeases.get(name) ?? null);
  }

  update(dt: number) {
    this.elapsed += dt;
    this._model.loadParameters();
    if (this._motionManager.isFinished()) this.play(this.idleMotionName, 1);
    this._motionManager.updateMotion(this._model, dt);
    this._model.saveParameters();
    // 以下常驻写入全部走 ambient：一次性 motion 租约期内的参数让位给
    // motion 曲线（手势必须可见），motion 结束后 ambient 恢复常态。
    this._dragManager.set(this.focus.x, this.focus.y);
    this._dragManager.update(dt);
    this.ambient("ParamAngleX", this._dragManager.getX() * 18, 0.4);
    this.ambient("ParamAngleY", this._dragManager.getY() * 12, 0.4);
    this.ambient("ParamEyeBallX", this._dragManager.getX(), 0.65);
    this.ambient("ParamEyeBallY", this._dragManager.getY(), 0.65);
    this.ambient("ParamBreath", (Math.sin(this.elapsed * 1.7) + 1) / 2);
    const blinkPhase = this.elapsed % 4.7;
    const blink = blinkPhase < 0.18 ? Math.abs(blinkPhase - 0.09) / 0.09 : 1;
    this.ambient("ParamEyeLOpen", blink);
    this.ambient("ParamEyeROpen", blink);
    // P-319/P-324: the same rule the canvas avatar uses (avatar/moodFace.ts).
    // Before it, this line read `expression` only, and nothing in production ever
    // sends the presentation set command -- so expression stays "neutral" and the
    // Live2D face stayed still while her mood moved.
    //
    // 形状到参数的映射（G8）。只用这个模型上确实存在的参数：parameter() 对缺席
    // 的名字静默跳过，所以写错一个名字不会崩，只会安静地少一个表情——这正是
    // 之前四个新情绪看起来一模一样的原因。
    //
    // ParamMouthForm 是嘴角弧度，ParamBrowLY/RY 是眉毛高度，ParamEyeLOpen/ROpen
    // 归上面的 blink，这里不碰。每种形状给一组组合，而不是单个参数。
    const face = faceShape(this.state);
    switch (face) {
      case "smile":
        this.ambient("ParamMouthForm", 0.7, 0.7);
        break;
      case "grin": // 兴奋：笑得更开，眉梢抬起
        this.ambient("ParamMouthForm", 1, 0.9);
        this.ambient("ParamBrowLY", 0.35, 0.6);
        this.ambient("ParamBrowRY", 0.35, 0.6);
        break;
      case "laugh": // 好笑：嘴角上扬、眼睛眯起来
        this.ambient("ParamMouthForm", 0.85, 0.8);
        this.ambient("ParamEyeLOpen", 0.45, 0.8);
        this.ambient("ParamEyeROpen", 0.45, 0.8);
        break;
      case "frown":
        this.ambient("ParamMouthForm", -0.7, 0.7);
        break;
      case "puzzled": // 困惑：一边嘴角下沉、一边眉抬起
        this.ambient("ParamMouthForm", -0.35, 0.6);
        this.ambient("ParamBrowLY", 0.5, 0.7);
        this.ambient("ParamBrowRY", -0.2, 0.5);
        break;
      case "bashful": // 窘迫：嘴角微收、两边眉都压低
        this.ambient("ParamMouthForm", -0.2, 0.5);
        this.ambient("ParamBrowLY", -0.3, 0.6);
        this.ambient("ParamBrowRY", -0.3, 0.6);
        break;
      default:
        break;
    }
    this.overlay(this.idleProjection, "idle");
    this.overlay(this.speechProjection, "speech");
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

  // engine 投影增量层。形状校验已在 set*Projection 入口一次性做完（fail-fast
  // 到可见错误），这里与 parameter()/initializeParameters 的既有策略一致：
  // 目标参数缺失就跳过该参数，渲染热路径不再逐帧抛错冻结画面；同名参数
  // 的告警只发一次（60fps 下每帧刷 console 没有读者）。
  private warnedMissing = new Set<string>();
  private overlay(projection: Record<string, number> | null, source: string) {
    if (!projection) return;
    for (const [name, delta] of Object.entries(projection)) {
      if (!this.parameters.has(name)) {
        if (!this.warnedMissing.has(name)) {
          this.warnedMissing.add(name);
          console.warn(`${source} projection 目标参数不在模型上，跳过: ${name}`);
        }
        continue;
      }
      const id = CubismFramework.getIdManager().getId(name);
      this.parameter(name, this._model.getParameterValueById(id) + delta);
    }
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
  /** 上一次的情绪：手势只在变化时播一次，启动时不动。 */
  private lastEmotion: Emotion | undefined;
  private speechProjection: Record<string, number> | null = null;
  private idleProjection: Record<string, number> | null = null;
  private touchedAt = 0;
  // The shell keeps this component mounted while the chat view is hidden (v-show),
  // so the WebGL context, the parsed model and the uploaded texture survive a trip
  // to settings -- but a hidden canvas must not keep a 30 fps loop alive.
  private visible = true;
  private frames = 0;
  private readonly matrix = new CubismMatrix44();
  // Reused per frame; setRenderState is called synchronously before drawModel().
  private readonly viewport: number[] = [0, 0, 0, 0];

  // model3.json 所在目录：profile 声明了 model3 的路径，其余文件都相对它解析。
  private modelBase = "";

  private async bytes(file: string) {
    const response = await fetch(this.modelBase + file, { signal: this.abort.signal });
    if (!response.ok) throw new Error(`模型文件加载失败 (${response.status})`);
    return response.arrayBuffer();
  }

  // 模型条目在构造时给出：AvatarRenderer 端口只认「画布」，模型相关的部署信息
  // （模型目录、profile）属于具体渲染器的构造参数，换成别的渲染器不影响端口。
  private readonly entry: Live2DModelEntry;

  constructor(entry: Live2DModelEntry) {
    this.entry = entry;
  }

  async mount(canvas: HTMLCanvasElement) {
    this.loading = true;
    this.canvas = canvas;
    this.modelBase = this.entry.directory;
    try {
      // Idempotent: AvatarStage awaits this before importing this module (the core
      // must exist when the framework is evaluated); calling it again here keeps
      // the module self-contained for any other caller.
      await loadCubismCore();
      this.abort.signal.throwIfAborted();
      if (!CubismFramework.isStarted()) CubismFramework.startUp();
      if (!CubismFramework.isInitialized()) CubismFramework.initialize();
      // profile 同时给出 model3 路径与动作清单：两者都以模型目录里的
      // profile.json 为唯一来源，换模型只改 live2d-models.json 与那份 profile。
      const profile = await loadLive2DProfile(this.entry);
      const response = await fetch(profile.modelPath, { signal: this.abort.signal });
      if (!response.ok) throw new Error("模型配置加载失败");
      const config = await response.json() as { FileReferences: { Moc: string; Physics: string; Textures: string[] } };
      const refs = config.FileReferences;
      // motion 清单与语义映射来自 profile 的 motionMap 声明（Core 表现层
      // 词表 idle/nod/shake/wave 是键），模型换清单只改 profile。
      const motionMap = profile.motionMap;
      const names = Object.keys(motionMap);
      const [moc, physics, ...motions] = await Promise.all([
        this.bytes(refs.Moc), this.bytes(refs.Physics),
        ...names.map((name) => this.bytes(motionMap[name].file)),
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
        if (motionMap[names[i]].loop) model.idleMotionName = names[i];
        // 从真实 motion3.json 构建一次性 motion 的租约（curveParameterIds
        // 剔除口型）：仲裁的输入是模型自带文件的真实曲线，不是猜测。
        // 租约是增强：buffer 已经被 loadMotion 接受（合法 motion），
        // 二次解析失败只损失租约（按无租约降级），不放大成整条模型加载失败。
        try {
          const motionJson = JSON.parse(
            new TextDecoder("utf-8").decode(buffer)
          ) as MotionJson;
          model.motionLeases.set(names[i], leaseFrom(curveParameterIds(motionJson)));
        } catch {
          console.warn("motion lease build failed; motion works without arbitration", names[i]);
        }
      });
      model.update(0);
      this.bounds = model.bounds();
      if (!Number.isFinite(this.bounds.left)) throw new Error("模型没有可显示的画面");
      // 模型就绪时复验已挂起的投影：applyProjection 在 model 为空时跳过
      // 目标校验（投影被保存待用），这里是它真正能被验证的时刻。
      for (const pending of [this.speechProjection, this.idleProjection]) {
        if (!pending) continue;
        for (const name of Object.keys(pending)) {
          if (!model.parameters.has(name)) {
            throw new ProjectionViolationError(
              `projection 目标参数不在模型上（检查 profile 的参数映射）: ${name}`,
            );
          }
        }
      }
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
      model.play("wave");
      if (this.state) this.apply(this.state);
      model.speechProjection = this.speechProjection;
      model.idleProjection = this.idleProjection;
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
    const oldEmotion = this.lastEmotion;
    this.state = state;
    if (!this.model) return;
    this.model.state = state;
    // E8: semantic lip level is remembered, not written onto the model — the
    // playback layer writes this.model.lip directly, and update() merges the
    // two with max so neither source can silence the other (a semantic "she
    // is speaking" patch survives playback silence; playback moves the mouth
    // without waiting for a patch).
    this.setFocus(state.gaze.x, state.gaze.y);
    // 语义动作按名字播放，清单来自 profile 的 motionMap：写死 wave 与 nod 时，
    // Core 词表里的 shake/tilt/shrug 永远不会发生，而画面看起来只是「模型没动」。
    // play() 对没装载的名字静默返回，所以多一个未覆盖的名字不会炸。
    // 切回常驻 idle 不重播：它本来就在循环。
    if (state.motion !== oldMotion && state.motion !== this.model.idleMotionName) {
      this.model.play(state.motion);
    }
    // 情绪手势：只在情绪变化时播一次（emotionMotion.ts）。
    const gesture = gestureForChange(oldEmotion, state.emotion);
    if (gesture) this.model.play(gesture);
    this.lastEmotion = state.emotion;
  }
  setLipLevel(level: number) { if (this.model) this.model.lip = Math.max(0, Math.min(1, level)); }
  /**
   * P2/P3：两类投影的共同写入路径。空对象与 null 都表示归还参数（update
   * 不再叠加，head/body/gaze 回到 drag/mood 的值）；写入所有权参数就地抛出；
   * 目标参数不在模型上时以可见错误拒绝——校验发生在**入口**、一次性的
   * fail-fast，update 的每帧 overlay 不再在渲染热路径里重复抛。
   */
  private applyProjection(kind: "speech" | "idle", projection: Record<string, number> | null) {
    const next = projection && Object.keys(projection).length > 0 ? projection : null;
    if (next) {
      for (const name of Object.keys(next)) {
        if (SORA_OWNED_SPEECH_PARAMS.has(name)) {
          throw new ProjectionViolationError(
            `${kind} projection 试图写入 Sora 所有权参数: ${name}`,
          );
        }
      }
      if (this.model) {
        for (const name of Object.keys(next)) {
          if (!this.model.parameters.has(name)) {
            throw new ProjectionViolationError(
              `${kind} projection 目标参数不在模型上（检查 profile 的参数映射）: ${name}`,
            );
          }
        }
      }
    }
    const wasActive =
      kind === "speech" ? this.speechProjection !== null : this.idleProjection !== null;
    if (kind === "speech") this.speechProjection = next;
    else this.idleProjection = next;
    if (this.model) {
      if (kind === "speech") this.model.speechProjection = next;
      else this.model.idleProjection = next;
    }
    // 浏览器旅程的 liveness hook（同 data-frame 先例）：只在状态切换时写 DOM。
    if (this.canvas && wasActive !== (next !== null)) {
      if (next) this.canvas.dataset[kind] = "active";
      else delete this.canvas.dataset[kind];
    }
  }
  /**
   * P2：engine 说话投影的唯一入口。
   */
  setSpeechProjection(projection: Record<string, number> | null) {
    this.applyProjection("speech", projection);
  }
  /**
   * P3：idle/情绪投影的唯一入口，所有权边界与说话投影相同。
   * 安静期间叠加在 drag/mood 写入之上，说话期间由 AvatarStage 传入 null
   * （speech projection 优先）。
   */
  setIdleProjection(projection: Record<string, number> | null) {
    this.applyProjection("idle", projection);
  }
  setFocus(x: number, y: number) {
    if (this.model) this.model.focus = { x: Math.max(-1, Math.min(1, x)), y: Math.max(-1, Math.min(1, y)) };
  }
  touch() {
    if (performance.now() - this.touchedAt > 1800) {
      this.model?.play("nod");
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
