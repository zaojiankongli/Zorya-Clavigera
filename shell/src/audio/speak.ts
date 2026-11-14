// Playback of synthesized voice from Core. Core returns raw PCM16 (mono)
// base64 via voice.speak; wrap it in a WAV header so the audio graph can
// decode it. Previous contract only reported byte counts, so nothing could
// ever play — keep this module the single place that owns playback.
// 11.7: an utterance queue for chained voice. Segments play in order under
// one utterance_id; clearUtterances() is the single barge-in/stop entry.
// E8 (11.7/11.8): playback drives the lip level (AnalyserNode RMS envelope)
// and owns the speaking lifecycle — "at least one segment has started and the
// queue has not been cleared". Synthesizing is not speaking; streaming is not
// speaking; the gap between segments is (she has not finished the sentence).

let current: HTMLAudioElement | null = null;
const pending: Array<() => void> = [];
// 串行队列的结算链：每段 commitSegment 等前一段的结算 Promise 之后才
// 接管 current（见 commitSegment 的串行注释）。空 Promise 让第一段直接走。
let currentSettled: Promise<void> = Promise.resolve();
// 当前段在共享 AudioContext 里的媒体源；cleanup 时断开，音频图不随段数累积。
let detachAnalyserSource: (() => void) | null = null;

// --- P2: 播放时钟与 generation fence（研究文档 §17.2 / §20.5 P0） -----------
// stopSpeaking 递增 generation；attach/play 期间发生的 stop 使迟到的段作废，
// 队列调用方（useCompanion）在 voice.speak 返回后核对 generation 丢弃旧响应。
let playbackGeneration = 0;
let segmentCounter = 0;
// 正在播放的段号（current 属于哪一段）：commitSegment 追加时自增的
// segmentCounter 是「已入队」计数，串行队列下会在第一段播放期间提前
// 跳到下一段；消费方（AvatarStage）拿它当换段信号会提早用上一段的
// 时长重新规划。段间空隙为 0，progress.duration > 0 的门会自然跳过。
let currentSegmentId = 0;

export function getPlaybackGeneration(): number {
  return playbackGeneration;
}

export interface PlaybackProgress {
  /** 每次 stopSpeaking 递增；采样方用它丢弃旧计划。 */
  generation: number;
  /** 每个追加的音频段递增；段切换时重新规划。 */
  segmentId: number;
  /** 当前段的播放位置（秒）；无活跃段时为 0。 */
  currentTime: number;
  /** 当前段时长（秒）；metadata 未知时为 0。 */
  duration: number;
  /** 无活跃段或当前段已播完（段间空隙也视为 ended）。 */
  ended: boolean;
}

/** 只读播放进度访问器：speech performance 适配器按真实音频时钟采样。 */
export function getPlaybackProgress(): PlaybackProgress {
  const audio = current;
  const duration = audio?.duration ?? 0;
  return {
    generation: playbackGeneration,
    segmentId: currentSegmentId,
    currentTime: audio?.currentTime ?? 0,
    duration: Number.isFinite(duration) ? duration : 0,
    ended: audio === null || audio.ended,
  };
}

// --- E8: lip level + speaking lifecycle -------------------------------------
type LevelListener = (level: number) => void;
type SpeakingListener = (speaking: boolean) => void;
const levelListeners = new Set<LevelListener>();
const speakingListeners = new Set<SpeakingListener>();
let speaking = false;
let smoothedLevel = 0;

function publishLevel(level: number): void {
  for (const listener of levelListeners) listener(level);
}

function setSpeaking(next: boolean): void {
  if (speaking === next) return;
  speaking = next;
  if (!next) {
    smoothedLevel = 0;
    publishLevel(0);
  }
  for (const listener of speakingListeners) listener(next);
}

export function onSpeakingChange(listener: SpeakingListener): () => void {
  speakingListeners.add(listener);
  listener(speaking);
  return () => speakingListeners.delete(listener);
}

export function isSpeaking(): boolean {
  return speaking;
}

export function onLipLevel(listener: LevelListener): () => void {
  levelListeners.add(listener);
  return () => levelListeners.delete(listener);
}

/**
 * RMS of unsigned byte time-domain samples (128 = silence), smoothed and
 * clamped to 0..1. Exported as a pure function so e2e can sanity-check the
 * envelope math without a real AudioContext (design:
 * lip-sync-speaking-lifecycle-20261010 §S2.2).
 */
export function computeLipLevel(samples: Uint8Array, previous = 0): number {
  if (!samples.length) return 0;
  let sum = 0;
  for (let i = 0; i < samples.length; i++) {
    const centered = samples[i] - 128;
    sum += centered * centered;
  }
  const rms = Math.sqrt(sum / samples.length) / 128;
  const target = Math.max(0, Math.min(1, rms * 2.2));
  // Attack faster than release: mouths open with sound instantly and close
  // with a short glide, which reads as speech rather than flicker.
  const next = target > previous ? previous + (target - previous) * 0.55 : previous * 0.82;
  return Math.max(0, Math.min(1, next));
}

let audioCtx: AudioContext | null = null;
let analyser: AnalyserNode | null = null;
let envelopeBuf: Uint8Array<ArrayBuffer> | null = null;
let rafHandle = 0;

function stopEnvelopeLoop(): void {
  if (rafHandle) cancelAnimationFrame(rafHandle);
  rafHandle = 0;
}

function runEnvelopeLoop(): void {
  if (rafHandle) return;
  const tick = () => {
    rafHandle = 0;
    if (!analyser || !current || current.paused) {
      if (!pending.length) setSpeaking(false);
      return;
    }
    if (!envelopeBuf) envelopeBuf = new Uint8Array(analyser.fftSize);
    analyser.getByteTimeDomainData(envelopeBuf);
    smoothedLevel = computeLipLevel(envelopeBuf, smoothedLevel);
    publishLevel(smoothedLevel);
    rafHandle = requestAnimationFrame(tick);
  };
  rafHandle = requestAnimationFrame(tick);
}

export function stopSpeaking(): void {
  playbackGeneration += 1;
  // 只推进「取消 pending 里的段」这一件事：正在播放那一段的 pause、置空
  // current / currentSegmentId、断开 analyser 都在它自己的 cleanup 里，
  // 这里再写一遍就是两条互相覆盖的停止路径，将来删掉哪一条都会漏停。
  pending.splice(0).forEach((cancel) => cancel());
  stopEnvelopeLoop();
  setSpeaking(false);
}

/** 尚未结算的段数：含正在播放的一段，扣掉它才是「待播」队列长度。 */
export function utteranceQueueLength(): number {
  return Math.max(0, pending.length - (current ? 1 : 0));
}

function wavFromPcm(pcm: Uint8Array, sampleRate: number): Blob {
  const buffer = new ArrayBuffer(44 + pcm.length);
  const view = new DataView(buffer);
  const ascii = (offset: number, text: string) => {
    for (let i = 0; i < text.length; i++) view.setUint8(offset + i, text.charCodeAt(i));
  };
  ascii(0, "RIFF");
  view.setUint32(4, 36 + pcm.length, true);
  ascii(8, "WAVE");
  ascii(12, "fmt ");
  view.setUint32(16, 16, true); // fmt chunk size
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true); // byte rate: 16-bit mono
  view.setUint16(32, 2, true); // block align
  view.setUint16(34, 16, true); // bits per sample
  ascii(36, "data");
  view.setUint32(40, pcm.length, true);
  new Uint8Array(buffer, 44).set(pcm);
  return new Blob([buffer], { type: "audio/wav" });
}

export async function playPcmAudio(base64: string, sampleRate: number): Promise<void> {
  stopSpeaking();
  let settle!: () => void;
  // 播放完成的信号：自然播完（onended/onerror）、被 stopSpeaking 取代、
  // generation fence 作废，三条路都在 cleanup 里结算。调用方（如语音气泡
  // 的播放按钮）靠它复位「播放中」，缺了自然播完这一条按钮会永久卡住。
  // append* 本身 reject（atob 失败等在注册 onSettled 之前）时也要结算，
  // 否则 finished 悬空。
  const finished = new Promise<void>((resolve) => {
    settle = resolve;
  });
  try {
    await appendUtterance(base64, sampleRate, { onSettled: settle });
  } catch (e) {
    settle();
    throw e;
  }
  return finished;
}

/**
 * Omni turns (stage 1) already deliver a fully-encoded audio file (WAV per
 * the request format) — wrapping it in a second WAV header would corrupt it.
 * Play the encoded bytes as-is through the same element/lifecycle path so
 * barge-in and the speaking envelope keep working.
 */
export async function playEncodedAudio(
  base64: string,
  mimeType = "audio/wav",
  options: { onSettled?: () => void; onError?: () => void } = {},
): Promise<void> {
  stopSpeaking();
  let settle!: () => void;
  const finished = new Promise<void>((resolve) => {
    settle = resolve;
  });
  try {
    await appendEncodedUtterance(base64, mimeType, { onSettled: settle, onError: options.onError });
  } catch (e) {
    settle();
    options.onError?.();
    throw e;
  }
  return finished;
}

/**
 * 两个 append* 共享的段生命周期（注册/自移除/结算/fence 校验一体）。
 * 上一段还在播时追加下一段会把 current 换成自己，因此任何取消路径都要
 * 让本段静音（pause + revoke），否则显式停止后旧音频仍在响。
 * 返回的 Promise 在 play() 启动时 resolve；播放结束只能靠 options.onSettled
 * （自然播完 / onerror / 被 stopSpeaking 取代 / generation fence 作废，
 * 四种结果都会调用且只用于通知）。
 */
async function commitSegment(
  audio: HTMLAudioElement,
  url: string,
  options: { onSettled?: () => void; onError?: () => void } = {},
): Promise<void> {
  segmentCounter += 1;
  const generation = playbackGeneration;
  // 幂等结算：onended / onerror / stopSpeaking / fence 四条路径都可能到达
  // cleanup，pause/revoke/onSettled 只允许发生一次。
  let settled = false;
  let settleSegment: () => void = () => {};
  // 串行队列：本段必须等上一段完全结算（自然播完/被停）才接管 current——
  // 否则 play() 启动即 resolve 的契约会让调用方立刻追加下一段，多段叠音、
  // 口型采样错位。等待期间被 stopSpeaking 停掉 → generation 变化 → 本段
  // 整体作废（cleanup 在 fence 检查处执行）。
  const previousSettled = currentSettled;
  const segmentSettled = new Promise<void>((resolve) => {
    settleSegment = resolve;
  });
  currentSettled = segmentSettled;
  const cleanup = () => {
    if (settled) return;
    settled = true;
    audio.pause();
    detachAnalyserSource?.();
    URL.revokeObjectURL(url);
    if (current === audio) { current = null; currentSegmentId = 0; }
    const index = pending.indexOf(done);
    if (index >= 0) pending.splice(index, 1);
    if (!pending.length && !current) {
      stopEnvelopeLoop();
      setSpeaking(false);
    }
    settleSegment();
    options.onSettled?.();
  };
  const done = () => {
    cleanup();
  };
  audio.onended = done;
  // media 元素的 error 事件有两种结局：play() 之前的加载失败让 play() 本身
  // reject（调用方的 catch 接得住）；play() 成功启动之后的异步解码失败
  // （流式后段损坏等）已经错过了 reject 的时机——onError 是那一种失败的
  // 唯一上报面。stopSpeaking / generation fence 走 done，不算错误。
  audio.onerror = () => {
    cleanup();
    options.onError?.();
  };
  pending.push(done);
  await previousSettled;
  if (generation !== playbackGeneration) {
    cleanup();
    return;
  }
  current = audio;
  currentSegmentId = segmentCounter;
  try {
    attachAnalyser(audio);
    // generation fence：attach/play 期间发生的 stopSpeaking 使本段作废，
    // 迟到的音频不得在静音/新回合之后启动播放。
    if (generation !== playbackGeneration) { cleanup(); return; }
    await audio.play();
    if (generation !== playbackGeneration) { cleanup(); return; }
    setSpeaking(true);
    runEnvelopeLoop();
  } catch (e) {
    cleanup();
    throw e;
  }
}

/**
 * Play one already-encoded audio segment (Omni turns deliver complete WAV
 * files — no second container header; the chat bubble's 播放 button uses this
 * too). The returned promise resolves when `play()` STARTS, not when playback
 * ends; `options.onSettled` is the only completion signal.
 *
 * E8: the element is routed through a shared AudioContext + AnalyserNode so
 * the RMS envelope can drive the lip level. If the context cannot start
 * (autoplay policy), playback degrades to silent-but-audible via the element
 * alone — voice is best-effort and must never break the chat flow.
 */
export async function appendEncodedUtterance(
  base64: string,
  mimeType: string,
  options: { onSettled?: () => void; onError?: () => void } = {},
): Promise<void> {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  const url = URL.createObjectURL(new Blob([bytes], { type: mimeType }));
  const audio = new Audio(url);
  return commitSegment(audio, url, options);
}

/**
 * Queue one PCM segment (16-bit mono), wrapped into a WAV container here.
 * The returned promise resolves when `play()` STARTS, not when playback ends;
 * `options.onSettled` is the only completion signal.
 */
export async function appendUtterance(
  base64: string,
  sampleRate: number,
  options: { onSettled?: () => void; onError?: () => void } = {},
): Promise<void> {
  const binary = atob(base64);
  const pcm = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) pcm[i] = binary.charCodeAt(i);
  const url = URL.createObjectURL(wavFromPcm(pcm, sampleRate > 0 ? sampleRate : 24000));
  const audio = new Audio(url);
  return commitSegment(audio, url, options);
}

function attachAnalyser(audio: HTMLAudioElement): void {
  try {
    if (!audioCtx) audioCtx = new AudioContext();
    // 自动播放策略下 resume() 可能长期 pending（直到用户手势）：不能阻塞
    // 播放与结算——触发后立刻降级，元素单独出声（fail-open，口型先缺着）。
    if (audioCtx.state === "suspended") {
      void audioCtx.resume().catch(() => {});
    }
    if (audioCtx.state !== "running") return; // autoplay policy: play without lips
    if (!analyser) {
      analyser = audioCtx.createAnalyser();
      analyser.fftSize = 1024;
      analyser.connect(audioCtx.destination);
    }
    // 上一段的清理若因异常路径没走到（stop 之后又 attach 新段），旧的
    // MediaElementSource 会一直挂在共享 AnalyserNode 上与新段同时出声。
    detachAnalyserSource?.();
    const source = audioCtx.createMediaElementSource(audio);
    source.connect(analyser);
    // 音频图节点随段数累积会让长通话内存/节点膨胀：cleanup 断开本段的源。
    detachAnalyserSource = () => {
      try { source.disconnect(); } catch { /* already disconnected */ }
      detachAnalyserSource = null;
    };
  } catch {
    // Routing failure must not silence her: the element still plays alone.
  }
}

export function clearUtterances(): void {
  stopSpeaking();
}
