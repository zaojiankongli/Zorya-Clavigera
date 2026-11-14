// engine 投影的共享工具（P2 speech / P3 idle + emotion 事件投影）。
//
// 语义 emotion 词表映射与 profile 规则换算只在此处声明一次：两条投影路径
// 共用同一个所有权检查——映射目标属于 SORA_OWNED_SPEECH_PARAMS 的通道整体
// 不投影（mouthOpen/eyeOpen/眨眼/breath 永远归 Sora 手写逻辑）。
//
// 零浏览器依赖：engine 类型只做 type import，node 行为检查用 type stripping
// 直接运行；运行时 import 全部带扩展名。
import type { FACSKey, ModelProfile } from "../../vendor/soullink-engine/dist/index.js";
import type { Emotion } from "./types";
import {
  ProjectionViolationError,
  SORA_OWNED_SPEECH_PARAMS,
} from "./speechOwnership.ts";

// Sora 的语义 emotion 到 engine 情绪词表的显式映射；engine 支持
// neutral/happy/sad/surprised 等 16 个词，thinking/listening 没有同名项。
export const EMOTION_TO_ENGINE: Record<Emotion, string> = {
  neutral: "neutral",
  happy: "happy",
  sad: "sad",
  surprised: "surprised",
  thinking: "curious",
  listening: "calm",
  // R6 的四个新词落在 engine 已有的词上：语义层可以更细，engine 的 16 个词是
  // 固定集合，硬塞新词会让一整类情绪退到中性。
  excited: "happy",
  amused: "happy",
  confused: "curious",
  embarrassed: "sad",
};

/**
 * 把一个 FACS 通道值按 profile 规则换算成 Cubism 参数增量并累加进 deltas。
 * 未映射通道保持安静；目标属于 Sora 所有权参数的通道整体不投影；
 * 不支持的 blend mode 就地抛出。
 */
export function applyProfileRule(
  deltas: Record<string, number>,
  profile: ModelProfile,
  key: FACSKey,
  value: number,
): void {
  const rule = profile.parameterMap[key];
  if (!rule) return; // 未映射通道保持安静（mouthPucker/tear/sweat）
  const targets = rule.targets ?? (rule.target ? [rule.target] : []);
  // 本模型的 eyeSquint/eyeBlinkL/eyeBlinkR 复用 ParamEyeLOpen/ROpen，
  // 那两个参数归手写 blink，因此这些通道在此模型上不生效。
  if (targets.some((target) => SORA_OWNED_SPEECH_PARAMS.has(target))) return;
  const scale = rule.scale ?? 1;
  // min/max 描述通道幅值的值域：先把幅值钳到该区间，再按 mode 取号。
  // 先取号再钳会让 subtract 规则的合法负增量（min >= 0 的规则如
  // eyeSquint/eyeBlink）被整段夹成 0，通道静默失效。
  const magnitude = Math.max(rule.min ?? -Infinity, Math.min(rule.max ?? Infinity, value * scale));
  let delta: number;
  switch (rule.mode ?? "set") {
    case "set":
    case "add":
      delta = magnitude;
      break;
    case "subtract":
      delta = -magnitude;
      break;
    default:
      throw new ProjectionViolationError(`不支持的 parameterMap blend mode: ${String(rule.mode)}`);
  }
  if (delta === 0) return;
  for (const target of targets) {
    deltas[target] = (deltas[target] ?? 0) + delta;
  }
}