// EmotionStateController + IdleActionScheduler 的壳侧适配器（P3，研究文档
// §1 / §13 / §19.5 / §20.5）。
//
// Core 的语义 emotion 是唯一权威：本适配器以「事件投影」模式接收 emotion
// 变化（setEmotion -> nudge），engine 只产生短时、非持久的身体表现投影。
// ambient drift 关闭（ambientDriftStrength: 0，updateAmbientDrift 在
// strength <= 0 时直接返回），engine 的 VAD 只随 Core 事件移动，不会自己
// 产生用户可见的心情变化，因此无需 fork engine。
//
// 安静时 IdleActionScheduler 产生低频 idle 动作（small-nod/head-tilt/
// side-look/weight-shift/gentle-lean/sigh-sink/slow-blink）；眨眼与 breath
// 仍归 Sora 手写逻辑：映射目标属于 SORA_OWNED_SPEECH_PARAMS 的通道整体不
// 投影（本模型的 eyeBlinkL/R 复用 ParamEyeLOpen/ROpen）。说话时 idle 退让
// （setSpeaking(true) 清除当前动作并进入 suppressed），停止说话后恢复调度。
//
// 本模块保持零浏览器依赖（engine 是纯计算），node 行为检查用 type stripping
// 直接 import 运行；运行时 import 全部带扩展名。
import {
  IdleActionScheduler,
  facsKeys,
  loadModelProfile,
} from "../../vendor/soullink-engine/dist/index.js";
import type {
  FACSKey,
  IdleActionSchedulerState,
  IdleActionUpdateContext,
  ModelProfile,
  PartialFACSLikeState,
} from "../../vendor/soullink-engine/dist/index.js";
import {
  EmotionStateController,
  VADExpressionMapper,
  defaultFACSState,
  neutralVAD,
} from "../../vendor/soullink-engine/dist/internal.js";
import type { VADRuntimeState } from "../../vendor/soullink-engine/dist/internal.js";
import type { Emotion } from "./types";
import { EMOTION_TO_ENGINE, applyProfileRule } from "./soullinkProjection.ts";
import { ProjectionViolationError } from "./speechOwnership.ts";

const DEFAULT_SEED = 20261102;
// Core 的 PresentationState.emotion 没有强度字段，事件强度固定：投影幅度
// 由 engine preset 与此常量决定，同输入确定（浏览器旅程复现用同一性质）。
const EVENT_INTENSITY = 0.6;
const FACS_KEY_SET: ReadonlySet<string> = new Set(facsKeys);

export interface SoullinkIdleAdapterOptions {
  seed?: number;
  minIntervalSeconds?: number;
  maxIntervalSeconds?: number;
}

export class SoullinkIdleAdapter {
  private readonly profile: ModelProfile;
  private readonly emotion: EmotionStateController;
  private readonly scheduler: IdleActionScheduler;
  private readonly expressionMapper: VADExpressionMapper;
  // 中性 VAD 的 mapper 输出作为增量参考：Core neutral 时投影精确归零，
  // 情绪事件投影的是相对安静面容的变化量。
  private readonly neutralExpression: PartialFACSLikeState;
  private vad: VADRuntimeState;
  private clock = 0;
  private speaking = false;
  private lastEmotion: Emotion | null = null;

  constructor(profile: ModelProfile, options: SoullinkIdleAdapterOptions = {}) {
    this.profile = profile;
    this.emotion = new EmotionStateController({ ambientDriftStrength: 0 });
    this.scheduler = new IdleActionScheduler({
      seed: options.seed ?? DEFAULT_SEED,
      minIntervalSeconds: options.minIntervalSeconds,
      maxIntervalSeconds: options.maxIntervalSeconds,
    });
    this.expressionMapper = new VADExpressionMapper();
    this.neutralExpression = this.expressionMapper.toFACS(neutralVAD, 1, { dominantEmotion: "neutral" });
    this.vad = this.emotion.update(0);
  }

  /** 从随模型一起部署的 profile 加载（loadModelProfile 内部做 validate，失败即抛出）。
   *  profile 地址由调用方按当前模型给出：模型清单在 live2d-models.json。 */
  static async load(profileUrl: string, options: SoullinkIdleAdapterOptions = {}): Promise<SoullinkIdleAdapter> {
    const { profile } = await loadModelProfile(profileUrl);
    return new SoullinkIdleAdapter(profile, options);
  }

  /** Core 语义情绪变化事件；同一情绪不重复触发（事件语义，非周期重写）。 */
  setEmotion(emotion: Emotion): void {
    if (emotion === this.lastEmotion) return;
    this.lastEmotion = emotion;
    if (emotion === "neutral") {
      // Core 宣布安静即回基线：nudge 只走 62.8% 且重新延长 hold，
      // 会让面容在 neutral 事件后继续保持情绪几十秒。
      this.emotion.blendTo(neutralVAD, 1);
      return;
    }
    this.emotion.nudge({
      emotion: EMOTION_TO_ENGINE[emotion],
      intensity: EVENT_INTENSITY,
      contextTags: ["core-presentation"],
    });
  }

  /** 说话开始：idle 退让，清除当前动作并进入 suppressed；停止说话后下一次 sample 恢复调度。 */
  setSpeaking(speaking: boolean): void {
    // 舞台会在同一时刻多次调用（说话边沿一次、可见性恢复再一次）：重复推进
    // 调度器等于是给它注入一个零时长 tick，当前动作的进度会被结算两次。
    if (this.speaking === speaking) return;
    this.speaking = speaking;
    if (speaking) this.scheduler.update(this.clock, this.context(false));
  }

  /** 最近一次 update 的 VAD 状态（诊断与行为检查用；权威仍在 Core）。 */
  get emotionState(): VADRuntimeState {
    return this.vad;
  }

  /** 调度器状态（当前动作、最近动作窗口、suppressed）。 */
  get idleState(): IdleActionSchedulerState {
    return this.scheduler.getState();
  }

  /**
   * 推进 deltaSeconds 并返回 Cubism 参数增量（可为空对象）：情绪底色
   * （VADExpressionMapper 输出减去中性参考）叠加 idle 动作 pose，两者都经
   * profile 规则换算，所有权参数通道整体不投影。增量叠加在 drag/mood 写入
   * 之上，最终范围由 Cubism 参数自身的区间约束。
   */
  sample(deltaSeconds: number): Record<string, number> {
    if (!Number.isFinite(deltaSeconds) || deltaSeconds < 0) {
      throw new Error(`idle 采样时间非法: ${deltaSeconds}`);
    }
    this.clock += deltaSeconds;
    this.vad = this.emotion.update(deltaSeconds);
    const deltas: Record<string, number> = {};
    const expression = this.expressionMapper.toFACS(this.vad.current, 1, {
      dominantEmotion: this.vad.dominantEmotion,
    });
    for (const [key, value] of Object.entries(expression)) {
      const reference = this.neutralExpression[key as FACSKey] ?? defaultFACSState[key as FACSKey];
      this.project(deltas, key, (value ?? 0) - reference);
    }
    const pose = this.scheduler.update(this.clock, this.context(!this.speaking));
    for (const [key, value] of Object.entries(pose)) {
      this.project(deltas, key, value ?? 0);
    }
    return deltas;
  }

  private context(enabled: boolean): IdleActionUpdateContext {
    return { enabled, focusLevel: 0, vad: this.vad, profile: this.profile, suppressed: !enabled };
  }

  private project(deltas: Record<string, number>, key: string, value: number): void {
    if (!FACS_KEY_SET.has(key)) {
      // 与 speech 侧同一违约类：舞台的 isProjectionViolation 靠它把
      // fail-fast 违约与单帧数值异常分开。
      throw new ProjectionViolationError(`idle/emotion 投影通道不在 FACS 词表: ${key}`);
    }
    if (value === 0) return;
    applyProfileRule(deltas, this.profile, key as FACSKey, value);
  }
}