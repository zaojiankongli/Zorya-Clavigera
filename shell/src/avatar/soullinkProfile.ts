// Live2D 模型的部署清单与 profile 装载：渲染器（model3 路径与动作清单）与两处
// 适配器（说话 / idle）共享的单一声明。模型清单在 live2d-models.json，加一个模型
// 只需要那份 JSON 加一行、目录里放好模型与 profile。
import modelManifest from "./live2d-models.json";

export interface Live2DModelEntry {
  id: string;
  displayName: string;
  directory: string;
  profile: string;
}

export const LIVE2D_MODELS: readonly Live2DModelEntry[] = modelManifest.models;
export const DEFAULT_LIVE2D_MODEL_ID: string = modelManifest.default;

export function isLive2DModelId(value: unknown): value is string {
  return typeof value === "string" && LIVE2D_MODELS.some((model) => model.id === value);
}

export function findLive2DModel(id: string): Live2DModelEntry {
  const model = LIVE2D_MODELS.find((entry) => entry.id === id);
  if (!model) throw new Error("未知的 Live2D 模型 id: " + id);
  return model;
}

export function modelProfileUrl(model: Live2DModelEntry): string {
  return model.directory + model.profile;
}

// motion 的语义映射（profile 的 motionMap 段）：语义名是 Core 表现层词表
// （presence/presentation.py 的 MOTIONS：idle/nod/shake/wave），文件与
// loop 标记按模型声明。渲染器按它加载与解析 motion，模型清单不再硬编码。
export interface MotionMapEntry {
  file: string;
  loop?: boolean;
}
export type MotionMap = Record<string, MotionMapEntry>;

// Core 表现层词表（presence/presentation.py 的 MOTIONS）。渲染器按语义名
// 播放入场与情绪动作：profile 少了其中一个键，那个动作永远不会发生，而画面
// 看起来只是「模型没动」。缺键不阻断装载——一个模型能正常显示、只是不做某个
// 动作，比整个形象打不开要好；缺口在装载期报一次，可被发现。
// 六个都要在这里：只列四个时 tilt 与 shrug 的缺口不会被装载期报出来，而画面看起来
// 只是「模型没动」。词表由 tests/test_presentation_vocabulary.py 对着 Core 逐字比对。
export const PRESENTATION_MOTIONS = [
  "idle",
  "nod",
  "shake",
  "wave",
  "tilt",
  "shrug",
] as const;

export interface LoadedLive2DProfile {
  /** model3.json 的部署路径，profile 里的声明是唯一来源。 */
  modelPath: string;
  /** motionMap 与 emotionMotionMap 合并后的动作表。 */
  motionMap: MotionMap;
}

export async function loadLive2DProfile(model: Live2DModelEntry): Promise<LoadedLive2DProfile> {
  const response = await fetch(modelProfileUrl(model));
  if (!response.ok) throw new Error("模型 profile 加载失败 (" + response.status + ")");
  // motionMap 只放表现层的六个语义动作；情绪手势是另一组键，放在
  // emotionMotionMap 里，避免把情绪名混进动作词表。装载时合并成一张表，
  // 渲染器按语义名查表即可，两者都播放。
  const profile = (await response.json()) as {
    modelPath?: string;
    motionMap?: MotionMap;
    emotionMotionMap?: MotionMap;
  };
  const map = profile.motionMap;
  // 空映射按损坏 profile 报错：渲染器加载 motion 的清单来自这里，
  // 静默空会让模型一张动作都没有且无从排查。
  if (!map || !Object.keys(map).length) throw new Error("模型 profile 没有 motionMap 声明");
  const missing = PRESENTATION_MOTIONS.filter((name) => !(name in map));
  if (missing.length) {
    console.warn("模型 profile 的 motionMap 缺少语义动作，对应动作不会播放", missing.join("、"));
  }
  // model3 的路径同样只认 profile：渲染器不再自带文件名，换模型不会漏改。
  if (!profile.modelPath) throw new Error("模型 profile 没有 modelPath 声明");
  return { modelPath: profile.modelPath, motionMap: { ...map, ...(profile.emotionMotionMap ?? {}) } };
}
