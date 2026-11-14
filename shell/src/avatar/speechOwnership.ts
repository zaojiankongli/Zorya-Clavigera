// 说话表现的参数所有权表（P2，研究文档 §19.4 / §20.5）。
//
// 这些参数永远归 Sora 既有手写逻辑：CompanionModel.update 的 blink/breath、
// 播放层与语义 lip_sync 合并出的 ParamMouthOpenY。engine 的 speech projection
// 只拥有 head/body/gaze/expression accent 的增量；任何写入这里的尝试都是
// 边界违规，渲染器就地抛出。
//
// 独立成零依赖模块：cubismRenderer 与 soullinkAdapter 共同引用，node 行为
// 检查可以直接 import（渲染器模块依赖浏览器 Cubism Core，node 无法运行）。
export const SORA_OWNED_SPEECH_PARAMS: ReadonlySet<string> = new Set([
  "ParamMouthOpenY",
  "ParamEyeLOpen",
  "ParamEyeROpen",
  "ParamBreath",
]);

/** 投影违约（写所有权参数 / 目标参数不在模型上 / 通道不在白名单）。
 * 渲染器入口与适配器采样抛它，舞台用它把「fail-fast 契约的违约」与
 * 「单帧数值异常」分开处理。住在这个零依赖模块里，两个消费方（渲染器
 * 与适配器）和 node 行为检查都能引用，不把 Cubism 拖进纯计算一侧。 */
export class ProjectionViolationError extends Error {}