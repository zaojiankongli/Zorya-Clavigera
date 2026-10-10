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
  pending.splice(0).forEach((cancel) => cancel());
  if (current) {
    current.pause();
    current = null;
  }
  stopEnvelopeLoop();
  setSpeaking(false);
}

export function utteranceQueueLength(): number {
  return pending.length;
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
  await appendUtterance(base64, sampleRate);
  return new Promise((resolve) => pending.push(resolve));
}

/**
 * Omni turns (stage 1) already deliver a fully-encoded audio file (WAV per
 * the request format) — wrapping it in a second WAV header would corrupt it.
 * Play the encoded bytes as-is through the same element/lifecycle path so
 * barge-in and the speaking envelope keep working.
 */
export async function playEncodedAudio(base64: string, mimeType = "audio/wav"): Promise<void> {
  stopSpeaking();
  await appendEncodedUtterance(base64, mimeType);
  return new Promise((resolve) => pending.push(resolve));
}

/**
 * Queue one segment without cutting the currently playing one (11.7). The
 * returned promise resolves when this segment finishes; the last segment's
 * promise doubles as the queue-drain signal. stopSpeaking() both stops
 * playback and cancels every queued resolve.
 *
 * E8: the element is routed through a shared AudioContext + AnalyserNode so
 * the RMS envelope can drive the lip level. If the context cannot start
 * (autoplay policy), playback degrades to silent-but-audible via the element
 * alone — voice is best-effort and must never break the chat flow.
 */
export async function appendEncodedUtterance(
  base64: string,
  mimeType: string,
): Promise<void> {
  // Identical lifecycle to appendUtterance; only the container differs —
  // these bytes are already a complete audio file, no WAV header to add.
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  const url = URL.createObjectURL(new Blob([bytes], { type: mimeType }));
  const audio = new Audio(url);
  current = audio;
  const cleanup = () => {
    URL.revokeObjectURL(url);
    if (current === audio) current = null;
    const index = pending.indexOf(done);
    if (index >= 0) pending.splice(index, 1);
    if (!pending.length && !current) {
      stopEnvelopeLoop();
      setSpeaking(false);
    }
  };
  const done = () => {
    cleanup();
  };
  audio.onended = done;
  audio.onerror = done;
  pending.push(done);
  try {
    await attachAnalyser(audio);
    await audio.play();
    setSpeaking(true);
    runEnvelopeLoop();
  } catch (e) {
    cleanup();
    throw e;
  }
}

export async function appendUtterance(base64: string, sampleRate: number): Promise<void> {
  const binary = atob(base64);
  const pcm = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) pcm[i] = binary.charCodeAt(i);
  const url = URL.createObjectURL(wavFromPcm(pcm, sampleRate > 0 ? sampleRate : 24000));
  const audio = new Audio(url);
  current = audio;
  const cleanup = () => {
    URL.revokeObjectURL(url);
    if (current === audio) current = null;
    const index = pending.indexOf(done);
    if (index >= 0) pending.splice(index, 1);
    if (!pending.length && !current) {
      stopEnvelopeLoop();
      setSpeaking(false);
    }
  };
  const done = () => {
    cleanup();
  };
  audio.onended = done;
  audio.onerror = done;
  pending.push(done);
  try {
    await attachAnalyser(audio);
    await audio.play();
    setSpeaking(true);
    runEnvelopeLoop();
  } catch (e) {
    cleanup();
    throw e;
  }
}

async function attachAnalyser(audio: HTMLAudioElement): Promise<void> {
  try {
    if (!audioCtx) audioCtx = new AudioContext();
    if (audioCtx.state === "suspended") await audioCtx.resume();
    if (audioCtx.state !== "running") return; // autoplay policy: play without lips
    if (!analyser) {
      analyser = audioCtx.createAnalyser();
      analyser.fftSize = 1024;
      analyser.connect(audioCtx.destination);
    }
    const source = audioCtx.createMediaElementSource(audio);
    source.connect(analyser);
  } catch {
    // Routing failure must not silence her: the element still plays alone.
  }
}

export function clearUtterances(): void {
  stopSpeaking();
}
