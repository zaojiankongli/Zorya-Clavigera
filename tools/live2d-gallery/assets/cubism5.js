const CORE_SRC = "/shell/public/vendor/cubism/live2dcubismcore.min.js";
const MODULE_BASE = "../../../shell/vendor/cubism/dist/";
const SHADER_PATH = "/shell/public/vendor/cubism/shaders/";
const IDENTITY = new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
const MOTION_LIMIT_PER_GROUP = 6;

const params = new URLSearchParams(location.search);
const modelUrl = params.get("model");
const canvas = document.getElementById("canvas");
const message = document.getElementById("message");

function fail(text) {
  message.hidden = false;
  message.textContent = text;
  parent.postMessage({ kind: "error", message: text }, "*");
}

function loadCore() {
  return new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = CORE_SRC;
    script.onload = () => resolve();
    script.onerror = () => reject(new Error("Live2D Cubism Core 加载失败：" + CORE_SRC));
    document.head.append(script);
  });
}

// 段落类型与它占用的数组长度、产出的点数，与 shell/vendor/cubism 里 CubismMotion.parse 的
// 分支一一对应；有些从游戏里提取出来的 motion3.json 的 Meta 计数与实际曲线对不上，
// 运行库会在解析时写到未分配的位置上，所以先算一遍并把是哪一份文件说清楚。
const MOTION_SEGMENT_STEP = { 0: 3, 1: 7, 2: 3, 3: 3 };
const MOTION_SEGMENT_POINTS = { 0: 1, 1: 3, 2: 1, 3: 1 };

function measureMotion(name, text) {
  let json;
  try {
    json = JSON.parse(text);
  } catch (error) {
    throw new Error("动作文件 " + name + " 不是合法的 JSON：" + error.message);
  }
  let points = 0;
  for (const curve of json.Curves || []) {
    const list = curve.Segments || [];
    let position = 0;
    while (position < list.length) {
      if (position === 0) {
        points += 1;
        position += 2;
        continue;
      }
      const type = list[position];
      const step = MOTION_SEGMENT_STEP[type];
      if (!step) throw new Error("动作文件 " + name + " 的段落类型无法识别：" + type);
      points += MOTION_SEGMENT_POINTS[type];
      position += step;
    }
  }
  const declared = json.Meta ? json.Meta.TotalPointCount : undefined;
  if (typeof declared === "number" && points > declared) {
    throw new Error(
      "动作文件 " + name + " 的 Meta 计数与实际曲线对不上（声明 " + declared +
      " 个点，曲线需要 " + points + " 个点），Cubism 运行库无法解析，这个模型要先修好这份动作文件",
    );
  }
}

async function fetchBuffer(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error("读取失败 " + url + "（HTTP " + response.status + "）");
  return response.arrayBuffer();
}

async function main() {
  if (!modelUrl) {
    fail("没有给出模型地址");
    return;
  }
  await loadCore();
  // 地址里不要带 .js：这些模块之间互相按 "./model/cubismmodel" 这样引用，浏览器按
  // 地址字符串区分模块实例，带与不带扩展名会得到两份互不相干的框架状态，
  // CubismFramework.initialize() 之后 cubismmodel 里那份仍然是空的。
  const { CubismFramework } = await import(MODULE_BASE + "live2dcubismframework");
  const { CubismUserModel } = await import(MODULE_BASE + "model/cubismusermodel");
  const { CubismMatrix44 } = await import(MODULE_BASE + "math/cubismmatrix44");
  const { CubismShaderManager_WebGL } = await import(MODULE_BASE + "rendering/cubismshader_webgl");

  CubismFramework.startUp();
  CubismFramework.initialize();

  class GalleryModel extends CubismUserModel {
    constructor() {
      super();
      this.motions = new Map();
      this.expressions = new Map();
      this.expressionNames = [];
      this.motionCounts = {};
      this.brokenMotions = [];
      this.parameterIds = new Set();
      this.focus = { x: 0, y: 0 };
      this.elapsed = 0;
      this.idleKey = null;
    }

    collectParameters() {
      const model = this.getModel();
      for (let index = 0; index < model.getParameterCount(); index++) {
        this.parameterIds.add(model.getParameterId(index).getString());
      }
    }

    write(name, value, weight = 1) {
      if (!this.parameterIds.has(name)) return;
      this.getModel().setParameterValueById(CubismFramework.getIdManager().getId(name), value, weight);
    }

    playMotion(key, priority = 2) {
      const motion = this.motions.get(key);
      if (!motion) return;
      this._motionManager.startMotionPriority(motion, false, priority);
    }

    playExpression(name) {
      const expression = this.expressions.get(name);
      if (!expression) return;
      this._expressionManager.startMotion(expression, false);
    }

    update(dt) {
      this.elapsed += dt;
      const model = this.getModel();
      model.loadParameters();
      if (this._motionManager.isFinished() && this.idleKey) this.playMotion(this.idleKey, 1);
      this._motionManager.updateMotion(model, dt);
      this._expressionManager.updateMotion(model, dt);
      this.write("ParamAngleX", this.focus.x * 18, 0.4);
      this.write("ParamAngleY", this.focus.y * 12, 0.4);
      this.write("ParamEyeBallX", this.focus.x, 0.65);
      this.write("ParamEyeBallY", this.focus.y, 0.65);
      this.write("ParamBreath", (Math.sin(this.elapsed * 1.7) + 1) / 2);
      const blinkPhase = this.elapsed % 4.7;
      const blink = blinkPhase < 0.18 ? Math.abs(blinkPhase - 0.09) / 0.09 : 1;
      this.write("ParamEyeLOpen", blink);
      this.write("ParamEyeROpen", blink);
      model.saveParameters();
      if (this._physics) this._physics.evaluate(model, dt);
      model.update();
    }

    bounds(includeHidden = false) {
      let left = Infinity, right = -Infinity, bottom = Infinity, top = -Infinity;
      const model = this.getModel();
      for (let index = 0; index < model.getDrawableCount(); index++) {
        if (!includeHidden && model.getDrawableOpacity(index) < 0.01) continue;
        const vertices = model.getDrawableVertices(index);
        for (let cursor = 0; cursor < vertices.length; cursor += 2) {
          left = Math.min(left, vertices[cursor]);
          right = Math.max(right, vertices[cursor]);
          bottom = Math.min(bottom, vertices[cursor + 1]);
          top = Math.max(top, vertices[cursor + 1]);
        }
      }
      return { left, right, bottom, top };
    }
  }

  const absoluteModelUrl = new URL(modelUrl, location.origin).href;
  const configResponse = await fetch(absoluteModelUrl);
  if (!configResponse.ok) throw new Error("模型配置读取失败（HTTP " + configResponse.status + "）");
  const config = await configResponse.json();
  const references = config.FileReferences || {};
  const modelDirectory = new URL("./", absoluteModelUrl).href;

  const model = new GalleryModel();
  const mocBuffer = await fetchBuffer(references.Moc ? new URL(references.Moc, modelDirectory).href : absoluteModelUrl);
  model.loadModel(mocBuffer, true);
  if (!model.getModel()) {
    const version = model.getMocVersionFromBuffer(mocBuffer);
    throw new Error("这个 moc3 的版本是 " + version + "，Cubism 5 运行库无法读取，请改用同版本的运行库或更换模型。");
  }
  model.collectParameters();

  if (references.Physics) {
    const physicsBuffer = await fetchBuffer(new URL(references.Physics, modelDirectory).href);
    model.loadPhysics(physicsBuffer, physicsBuffer.byteLength);
  }
  if (references.Pose) {
    const poseBuffer = await fetchBuffer(new URL(references.Pose, modelDirectory).href);
    model.loadPose(poseBuffer, poseBuffer.byteLength);
  }

  const motions = references.Motions || {};
  for (const [group, entries] of Object.entries(motions)) {
    const list = Array.isArray(entries) ? entries : [];
    const limited = list.slice(0, MOTION_LIMIT_PER_GROUP);
    model.motionCounts[group] = 0;
    for (let index = 0; index < limited.length; index++) {
      const entry = limited[index];
      if (!entry || !entry.File) continue;
      try {
        const buffer = await fetchBuffer(new URL(entry.File, modelDirectory).href);
        measureMotion(entry.File, new TextDecoder("utf-8").decode(buffer));
        const motion = model.loadMotion(buffer, buffer.byteLength, group + "#" + index);
        if (!motion) throw new Error("运行库没有接受这份动作");
        motion.setEffectIds([], []);
        model.motions.set(group + "#" + index, motion);
        model.motionCounts[group] += 1;
        // 常驻动作：先看分组名，再看文件名，有些模型的 motion3.json 把分组名留空。
        const wantsIdle = group.toLowerCase().includes("idle") || /idle/i.test(entry.File);
        if (!model.idleKey && wantsIdle) model.idleKey = group + "#" + index;
      } catch (error) {
        // 一份读不出来的动作文件不该让整张模型消失：逐个记下来在画面上列出，
        // 项目真正会用到的那几个动作是否可用，由这份清单说话。
        model.brokenMotions.push(entry.File + "：" + (error && error.message ? error.message : String(error)));
      }
    }
  }
  if (!model.idleKey && model.motions.size) model.idleKey = model.motions.keys().next().value;

  const expressions = references.Expressions || [];
  for (const entry of expressions) {
    if (!entry || !entry.File) continue;
    const buffer = await fetchBuffer(new URL(entry.File, modelDirectory).href);
    const expression = model.loadExpression(buffer, buffer.byteLength, entry.Name || entry.File);
    if (!expression) continue;
    model.expressions.set(entry.Name || entry.File, expression);
    model.expressionNames.push(entry.Name || entry.File);
  }

  // preserveDrawingBuffer 让画布可以被截图与读取像素，画廊要靠它确认画出来的不是空画面。
  // 先要 WebGL2：官方示例里的 Ren 需要 WebGL2 才能拷贝蒙版缓冲，项目现在的渲染器只开
  // WebGL1，所以画廊比项目宽松一些，能不能用的结论以画廊的检查记录为准。
  const contextOptions = {
    alpha: true,
    premultipliedAlpha: true,
    antialias: true,
    preserveDrawingBuffer: true,
  };
  const gl = canvas.getContext("webgl2", contextOptions) || canvas.getContext("webgl", contextOptions);
  if (!gl) throw new Error("这台设备没有可用的 WebGL");
  model.createRenderer(canvas.width, canvas.height);
  const renderer = model.getRenderer();
  renderer.startUp(gl);
  renderer.setIsPremultipliedAlpha(true);

  const textures = Array.isArray(references.Textures) ? references.Textures : [];
  for (const [index, file] of textures.entries()) {
    const buffer = await fetchBuffer(new URL(file, modelDirectory).href);
    const url = URL.createObjectURL(new Blob([buffer], { type: "image/png" }));
    const image = new Image();
    try {
      image.src = url;
      await image.decode();
      const texture = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, texture);
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, 1);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      renderer.bindTexture(index, texture);
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  renderer.loadShaders(SHADER_PATH);
  const shader = CubismShaderManager_WebGL.getInstance().getShader(gl);
  const deadline = performance.now() + 15000;
  while (!shader._isShaderLoaded) {
    if (performance.now() > deadline) throw new Error("着色器读取超时：" + SHADER_PATH);
    await new Promise((resolve) => window.setTimeout(resolve, 25));
  }

  model.update(0);
  // 先按当前可见的部分取范围；有些提取出来的模型启动时把画面全部隐藏，
  // 这时连隐藏部分一起量，画面还是能看，等到动作播放出来自然就露出来。
  let bounds = model.bounds();
  if (!Number.isFinite(bounds.left)) bounds = model.bounds(true);
  if (!Number.isFinite(bounds.left)) throw new Error("这个模型没有任何可以显示的顶点");

  const matrix = new CubismMatrix44();
  const viewport = [0, 0, 0, 0];
  let previous = 0;
  let frameHandle = 0;
  let frames = 0;

  function draw(now) {
    frameHandle = requestAnimationFrame(draw);
    if (document.hidden) { previous = 0; return; }
    if (now - previous < 1000 / 30) return;
    const dt = previous ? Math.min((now - previous) / 1000, 0.1) : 0;
    previous = now;
    const cssWidth = canvas.clientWidth || window.innerWidth;
    const cssHeight = canvas.clientHeight || window.innerHeight;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const width = Math.max(1, Math.round(cssWidth * dpr));
    const height = Math.max(1, Math.round(cssHeight * dpr));
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    model.update(dt);
    const scale = Math.min(width / (bounds.right - bounds.left), height / (bounds.top - bounds.bottom)) * 0.9;
    matrix.setMatrix(IDENTITY);
    matrix.scale(scale * 2 / width, scale * 2 / height);
    matrix.translate(-(bounds.left + bounds.right) * scale / width, -(bounds.bottom + bounds.top) * scale / height);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, width, height);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    renderer.setMvpMatrix(matrix);
    viewport[0] = 0; viewport[1] = 0; viewport[2] = width; viewport[3] = height;
    renderer.setRenderState(null, viewport);
    renderer.drawModel();
    frames += 1;
    canvas.dataset.frames = String(frames);
  }

  canvas.addEventListener("mousemove", (event) => {
    const rect = canvas.getBoundingClientRect();
    model.focus = {
      x: Math.max(-1, Math.min(1, ((event.clientX - rect.left) / rect.width) * 2 - 1)),
      y: Math.max(-1, Math.min(1, 1 - ((event.clientY - rect.top) / rect.height) * 2)),
    };
  });
  canvas.addEventListener("click", () => {
    for (const [group, size] of Object.entries(model.motionCounts)) {
      if (!size) continue;
      if (/tap|touch|hit/i.test(group)) {
        model.playMotion(group + "#0");
        return;
      }
    }
  });
  window.addEventListener("message", (event) => {
    const data = event.data || {};
    if (data.kind === "motion" && typeof data.group === "string") {
      model.playMotion(data.group + "#" + (data.index || 0));
    }
    if (data.kind === "expression" && typeof data.name === "string") {
      model.playExpression(data.name);
    }
    if (data.kind === "reset") {
      model.focus = { x: 0, y: 0 };
    }
  });

  if (model.brokenMotions.length) {
    const warnings = document.getElementById("warnings");
    warnings.hidden = false;
    warnings.textContent =
      "以下动作文件读不出来，模型其余部分照常显示：\n" + model.brokenMotions.join("\n");
  }

  frameHandle = requestAnimationFrame(draw);
  parent.postMessage({ kind: "ready" }, "*");
  parent.postMessage({
    kind: "info",
    engine: "cubism5",
    mocVersion: model.getMocVersionFromBuffer(mocBuffer),
    motions: model.motionCounts,
    expressions: model.expressionNames,
    brokenMotions: model.brokenMotions,
  }, "*");
}

main().catch((error) => {
  console.error(error);
  fail(error && error.message ? error.message : String(error));
});
