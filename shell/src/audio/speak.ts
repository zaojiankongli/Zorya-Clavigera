// Playback of synthesized voice from Core. Core returns raw PCM16 (mono)
// base64 via voice.speak; wrap it in a WAV header so the <audio> element can
// decode it. Previous contract only reported byte counts, so nothing could
// ever play — keep this module the single place that owns playback.
// 11.7: an utterance queue for chained voice. Segments play in order under
// one utterance_id; clearUtterances() is the single barge-in/stop entry.

let current: HTMLAudioElement | null = null;
const pending: Array<() => void> = [];

export function stopSpeaking(): void {
  pending.splice(0).forEach((cancel) => cancel());
  if (current) {
    current.pause();
    current = null;
  }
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
 * Queue one segment without cutting the currently playing one (11.7). The
 * returned promise resolves when this segment finishes; the last segment's
 * promise doubles as the queue-drain signal. stopSpeaking() both stops
 * playback and cancels every queued resolve.
 */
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
  };
  const done = () => {
    cleanup();
  };
  audio.onended = done;
  audio.onerror = done;
  pending.push(done);
  try {
    await audio.play();
  } catch (e) {
    cleanup();
    throw e;
  }
}

export function clearUtterances(): void {
  stopSpeaking();
}
