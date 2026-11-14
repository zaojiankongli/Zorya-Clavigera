// P-162: the browser half of a realtime voice call.
//
// Core owns the session and the downlink contract (P-160 pinned it:
//   {omni: true, audio_base64, encoding: "pcm_s16le", sample_rate: 24000});
// this module owns the two things only a browser can do: capture the microphone as
// PCM16 frames and play the PCM back. Nothing here invents state: every
// transition follows a command reply or a broadcast.
import { onUnmounted, ref } from "vue";
import type { SendFn } from "../components/SettingsPanel.vue";

export type OmniState = "idle" | "starting" | "active" | "closing";

//: Core pins these (P-160); the browser must match them rather than guess.
const SAMPLE_RATE = 24000;
//: ~85 ms at 24 kHz. Small enough to feel live, large enough not to swamp the
//: socket with one frame per audio quantum.
const FRAME_SAMPLES = 2048;

function toBase64(bytes: Uint8Array): string {
  let binary = "";
  for (let i = 0; i < bytes.length; i += 1) binary += String.fromCharCode(bytes[i]);
  return btoa(binary);
}

function fromBase64(text: string): Uint8Array {
  const binary = atob(text);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

export function useOmniCall(
  send: SendFn,
  onOmniEvent: (handler: (payload: Record<string, unknown>) => void) => () => void,
  currentConversationId?: () => string | null,
) {
  const state = ref<OmniState>("idle");
  const line = ref("");
  const error = ref("");

  let captureCtx: AudioContext | null = null;
  let stream: MediaStream | null = null;
  let processor: ScriptProcessorNode | null = null;
  let playCtx: AudioContext | null = null;
  let playHead = 0;
  // 已排进 AudioContext 的源：打断要真的让它们闭嘴。只把 playHead 归零，已经
  // start() 的 BufferSource 照旧出声——这就是「点了打断她还在说」的根因。
  const scheduled = new Set<AudioBufferSourceNode>();
  let unsubscribe: (() => void) | null = null;

  function stopCapture() {
    processor?.disconnect();
    processor = null;
    stream?.getTracks().forEach((track) => track.stop());
    stream = null;
    void captureCtx?.close().catch(() => {});
    captureCtx = null;
  }

  function playPcm(base64: string, sampleRate: number) {
    // Core sends raw PCM16LE; the browser wants floats. A tiny queue keeps
    // frames contiguous instead of clicking at every chunk boundary.
    const bytes = fromBase64(base64);
    const samples = new Int16Array(bytes.buffer, bytes.byteOffset, Math.floor(bytes.length / 2));
    if (!samples.length) return;
    if (!playCtx) playCtx = new AudioContext();
    const buffer = playCtx.createBuffer(1, samples.length, sampleRate);
    const channel = buffer.getChannelData(0);
    for (let i = 0; i < samples.length; i += 1) channel[i] = samples[i] / 32768;
    const source = playCtx.createBufferSource();
    source.buffer = buffer;
    source.connect(playCtx.destination);
    const now = playCtx.currentTime;
    playHead = Math.max(now, playHead);
    scheduled.add(source);
    source.onended = () => scheduled.delete(source);
    source.start(playHead);
    playHead += buffer.duration;
  }

  function handleEvent(payload: Record<string, unknown>) {
    if (typeof payload.audio_base64 === "string") {
      const rate = typeof payload.sample_rate === "number" ? payload.sample_rate : SAMPLE_RATE;
      playPcm(payload.audio_base64, rate);
      return;
    }
    const event = payload.event;
    if (event === "assistant_transcript" && typeof payload.text === "string") {
      line.value = payload.text;
    } else if (event === "session_ended") {
      cleanup();
      state.value = "idle";
    } else if (payload.error) {
      error.value = "语音会话出错了（技术原因：语音服务返回了错误）。";
    }
  }

  function stopPlayback() {
    for (const source of scheduled) {
      // 已自然播完的源 stop() 会抛 InvalidStateError；那一条没有声音要停。
      try { source.stop(); } catch { /* already stopped */ }
    }
    scheduled.clear();
    playHead = 0;
  }

  function cleanup() {
    stopCapture();
    stopPlayback();
    unsubscribe?.();
    unsubscribe = null;
    playHead = 0;
    void playCtx?.close().catch(() => {});
    playCtx = null;
  }

  async function start() {
    if (state.value !== "idle") return;
    error.value = "";
    line.value = "";
    state.value = "starting";
    try {
      // Ask for the microphone FIRST: a refused permission must not open a
      // session that then has nothing to send.
      // 回声消除三件套：她自己说话时扬声器声会被麦克风收回去，VAD 与转写都会
      // 把它当成「对方在说话」。浏览器自带的能力先用上，软件层的门限留给 R2b。
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      captureCtx = new AudioContext({ sampleRate: SAMPLE_RATE });
      const source = captureCtx.createMediaStreamSource(stream);
      processor = captureCtx.createScriptProcessor(FRAME_SAMPLES, 1, 1);
      processor.onaudioprocess = (audioEvent) => {
        const input = audioEvent.inputBuffer.getChannelData(0);
        const pcm = new Int16Array(input.length);
        for (let i = 0; i < input.length; i += 1) {
          const clamped = Math.max(-1, Math.min(1, input[i]));
          pcm[i] = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
        }
        // Best-effort uplink: a dropped frame is a dropped syllable, not a reason
        // to tear the call down.
        void send("voice.omni.send_audio", { audio_base64: toBase64(new Uint8Array(pcm.buffer)) }).catch(() => {});
      };
      source.connect(processor);
      // A ScriptProcessor only runs when it is connected to a destination; a
      // silent gain node keeps it alive without echoing the mic back.
      const mute = captureCtx.createGain();
      mute.gain.value = 0;
      processor.connect(mute);
      mute.connect(captureCtx.destination);

      unsubscribe = onOmniEvent(handleEvent);
      const conversationId = currentConversationId?.() ?? null;
      await send(
        "voice.omni.start",
        conversationId ? { conversation_id: conversationId } : {},
        ["voice.state"],
      );
      state.value = "active";
    } catch (cause) {
      cleanup();
      state.value = "idle";
      // getUserMedia throws a DOMException without a Chinese sentence; the send
      // path throws one WITH it. Keep whichever is a sentence.
      const text = cause instanceof Error ? cause.message : String(cause);
      error.value = text.trim() ? text : "没能开始语音通话。";
    }
  }

  async function interrupt() {
    if (state.value !== "active") return;
    line.value = "";
    // 本地先静音，再告诉 Core：网络往返期间她已经不该出声了。
    stopPlayback();
    try { await send("voice.omni.interrupt", {}, ["voice.state"]); } catch (cause) {
      error.value = cause instanceof Error ? cause.message : String(cause);
    }
  }

  async function end() {
    if (state.value === "idle" || state.value === "closing") return;
    state.value = "closing";
    try { await send("voice.omni.close", {}, ["voice.state"]); } catch (cause) {
      error.value = cause instanceof Error ? cause.message : String(cause);
    } finally {
      cleanup();
      state.value = "idle";
      line.value = "";
    }
  }

  onUnmounted(cleanup);

  return { state, line, error, start, interrupt, end };
}
