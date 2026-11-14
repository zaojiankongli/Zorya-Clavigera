// SpeechPerformancePlanner 的壳侧适配器（P2，研究文档 §19.4 / §20.5）。
//
// 说话开始时用语义 emotion + 真实音频时长 planSpeechPerformance，播放期间
// 用真实播放时钟 sampleSpeechPerformance；采样结果经 ModelProfile 的
// parameterMap 映射成 Cubism 参数增量。输出只包含 head/body/gaze/
// expression accent 通道，且目标参数避开 SORA_OWNED_SPEECH_PARAMS
// （mouthOpen/eyeOpen/眨眼/breath 永远归 Sora 手写逻辑）。
//
// 本模块保持零浏览器依赖（engine 是纯计算），node 行为检查用
// type stripping 直接 import 运行；运行时 import 全部带扩展名。
import {
  deriveSpeechPerformanceCapabilities,
  loadModelProfile,
  planSpeechPerformance,
  sampleSpeechPerformance,
  speechExpressionChannels,
  speechGestureChannels,
} from "../../vendor/soullink-engine/dist/index.js";
import type {
  FACSKey,
  ModelProfile,
  SpeechPerformanceCapabilities,
  SpeechPerformancePlan,
} from "../../vendor/soullink-engine/dist/index.js";
import type { Emotion } from "./types";
import { EMOTION_TO_ENGINE, applyProfileRule } from "./soullinkProjection.ts";
import { ProjectionViolationError } from "./speechOwnership.ts";

const SPEECH_GESTURE_CHANNELS: ReadonlySet<string> = new Set(speechGestureChannels);
const SPEECH_EXPRESSION_CHANNELS: ReadonlySet<string> = new Set(speechExpressionChannels);

export class SoullinkSpeechAdapter {
  private readonly profile: ModelProfile;
  private readonly capabilities: SpeechPerformanceCapabilities;
  private plan: SpeechPerformancePlan | null = null;

  constructor(profile: ModelProfile) {
    this.profile = profile;
    this.capabilities = deriveSpeechPerformanceCapabilities(profile);
  }

  /** 从随模型一起部署的 profile 加载（loadModelProfile 内部做 validate，失败即抛出）。
   *  profile 地址由调用方按当前模型给出：模型清单在 live2d-models.json。 */
  static async load(profileUrl: string): Promise<SoullinkSpeechAdapter> {
    const { profile } = await loadModelProfile(profileUrl);
    return new SoullinkSpeechAdapter(profile);
  }

  /** 一段音频开始播放时规划一次；durationMs 来自真实音频时长。 */
  begin(emotion: Emotion, durationMs: number): void {
    this.plan = planSpeechPerformance({
      emotion: EMOTION_TO_ENGINE[emotion],
      durationMs,
      capabilities: this.capabilities,
    });
  }

  /** 停止说话：丢弃计划，之后 sample 归零，参数归还给手写逻辑。 */
  end(): void {
    this.plan = null;
  }

  /**
   * 按播放时钟采样，返回 Cubism 参数增量（可为空对象）。
   * speechGesture 是 -1..1 的归一化动作，expressionAccent 是 0..1 的表情
   * 重音；两者都按 profile 规则的 scale/mode 换算，增量叠加在 drag/mood
   * 写入之上，最终范围由 Cubism 参数自身的区间约束。
   */
  sample(elapsedMs: number): Record<string, number> {
    if (!this.plan) return {};
    const sampled = sampleSpeechPerformance(this.plan, elapsedMs);
    const deltas: Record<string, number> = {};
    // 白名单是静态常量：模块级的 Set 判等，60fps 热路径上不做数组线性扫。
    for (const [key, value] of Object.entries(sampled.speechGesture)) {
      if (!SPEECH_GESTURE_CHANNELS.has(key)) {
        throw new ProjectionViolationError(`speech gesture 通道不在白名单: ${key}`);
      }
      applyProfileRule(deltas, this.profile, key as FACSKey, value ?? 0);
    }
    for (const [key, value] of Object.entries(sampled.expressionAccent)) {
      if (!SPEECH_EXPRESSION_CHANNELS.has(key)) {
        throw new ProjectionViolationError(`speech expression 通道不在白名单: ${key}`);
      }
      applyProfileRule(deltas, this.profile, key as FACSKey, value ?? 0);
    }
    return deltas;
  }
}