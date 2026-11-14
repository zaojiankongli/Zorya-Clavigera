// 本地断句（live-presence R2b）：把麦克风的连续电平变成「一句开始 / 一句结束」。
//
// 这里只做一件事：读电平、判门限、给边沿。录音与转写仍然走既有的
// startTalk / stopTalkAndSend，所以按键说话与免按键共用同一条链路——
// 两条路各写一份录音逻辑，迟早会在其中一条上修 bug 而漏掉另一条。
//
// 门限是声明值，不是调出来的魔法数：说话阈值取 0.045（16 位满量程归一化后的
// RMS），静音回落取 0.030（回滞，避免边沿抖动），起音要连续 3 帧、收尾要连续
// 25 帧。她自己说话时阈值乘 3：扬声器的声音会被麦克风收回去，不抬门限就会把
// 她自己的话当成对方在说。

export type VadEvent = "speech_started" | "speech_stopped";

export interface VadConfig {
  /** RMS above this counts as speech. */
  speechRms: number;
  /** RMS below this counts as silence (hysteresis: lower than speechRms). */
  silenceRms: number;
  /** Consecutive speech frames before an onset is emitted. */
  onsetFrames: number;
  /** Consecutive silence frames before an utterance is closed. */
  holdFrames: number;
  /** Frames of speech required before a segment is worth transcribing. */
  minSpeechFrames: number;
  /** Multiplier applied to speechRms while she is the one talking. */
  selfSpeechScale: number;
}

export const VAD_DEFAULT_CONFIG: VadConfig = {
  speechRms: 0.045,
  silenceRms: 0.03,
  onsetFrames: 3,
  holdFrames: 25,
  minSpeechFrames: 8,
  selfSpeechScale: 3,
};

/** RMS of one time-domain window of float samples in [-1, 1]. */
export function computeRms(samples: Float32Array): number {
  if (samples.length === 0) return 0;
  let sum = 0;
  for (let index = 0; index < samples.length; index += 1) {
    const value = samples[index];
    sum += value * value;
  }
  return Math.sqrt(sum / samples.length);
}

export class VadGate {
  private readonly config: VadConfig;
  private speechRun = 0;
  private silenceRun = 0;
  private speechFrames = 0;
  private inSpeech = false;

  constructor(config: VadConfig = VAD_DEFAULT_CONFIG) {
    const values = [
      config.speechRms,
      config.silenceRms,
      config.selfSpeechScale,
      config.onsetFrames,
      config.holdFrames,
      config.minSpeechFrames,
    ];
    // NaN 比较恒为 false，会绕过下面每一条比较：不先挡住，门限会变成 NaN 并且
    // 永远不触发——一个静默失效的断句器，看起来跟「一直没说话」一模一样。
    if (values.some((value) => !Number.isFinite(value) || value <= 0)) {
      throw new Error("VadConfig values must be finite positive numbers");
    }
    if (config.silenceRms > config.speechRms) {
      throw new Error("silenceRms must not exceed speechRms");
    }
    this.config = config;
  }

  /** 每帧调用一次；返回边沿，没有边沿返回 null。 */
  update(rms: number, selfSpeaking: boolean): VadEvent | null {
    // 一帧坏数据不该改变状态：NaN 与任何门限比较都是 false，会被当成静音帧
    // 累加，正在说的那段话因此被提前收尾。
    if (!Number.isFinite(rms)) return null;
    const on = this.config.speechRms * (selfSpeaking ? this.config.selfSpeechScale : 1);
    // 收尾门限不随她说话抬高：段内她一开口，她自己的声音会被算成静音帧，
    // 最多 holdFrames 就把对方还没说完的句子提前闭合。抬高只该作用于起音。
    const off = this.config.silenceRms;
    if (!this.inSpeech) {
      if (rms >= on) {
        this.speechRun += 1;
        if (this.speechRun >= this.config.onsetFrames) {
          this.inSpeech = true;
          // 起音那几帧本来就是说话，算进段长里；从 0 开始会让刚好够起音的
          // 一段话被判成「太短」。
          this.speechFrames = this.speechRun;
          this.speechRun = 0;
          this.silenceRun = 0;
          return "speech_started";
        }
      } else {
        this.speechRun = 0;
      }
      return null;
    }
    if (rms > off) {
      // 只有真的高于静音门限的帧才算「说过话」：把静音帧也算进去，
      // 一声咳嗽跟一段 25 帧的安静加起来就够长，短促噪声会被当成一句。
      this.speechFrames += 1;
      this.silenceRun = 0;
      return null;
    }
    this.silenceRun += 1;
    if (this.silenceRun >= this.config.holdFrames) {
      const longEnough = this.speechFrames >= this.config.minSpeechFrames;
      this.reset();
      return longEnough ? "speech_stopped" : null;
    }
    return null;
  }

  /** 音频流结束时调用：把还没闭合的一句收尾。 */
  finish(): VadEvent | null {
    if (!this.inSpeech) return null;
    const longEnough = this.speechFrames >= this.config.minSpeechFrames;
    this.reset();
    return longEnough ? "speech_stopped" : null;
  }

  reset(): void {
    this.speechRun = 0;
    this.silenceRun = 0;
    this.speechFrames = 0;
    this.inSpeech = false;
  }

  get speaking(): boolean {
    return this.inSpeech;
  }
}
