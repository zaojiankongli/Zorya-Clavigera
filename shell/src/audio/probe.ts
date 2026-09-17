export type AudioProbePhase =
  | "idle"
  | "requesting"
  | "recording"
  | "recorded"
  | "playing"
  | "error";

export type AudioDeviceInfo = {
  deviceId: string;
  label: string;
  kind: MediaDeviceKind;
};

export type AudioProbeState = {
  phase: AudioProbePhase;
  error: string | null;
  devices: AudioDeviceInfo[];
  selectedDeviceId: string | null;
  level: number;
  durationMs: number;
  hasClip: boolean;
};

type Listener = (state: AudioProbeState) => void;

/**
 * Local-only microphone/playback probe for M0.
 * Never talks to Core or any cloud provider.
 */
export class AudioProbe {
  private state: AudioProbeState = {
    phase: "idle",
    error: null,
    devices: [],
    selectedDeviceId: null,
    level: 0,
    durationMs: 0,
    hasClip: false,
  };
  private listeners = new Set<Listener>();
  private stream: MediaStream | null = null;
  private recorder: MediaRecorder | null = null;
  private chunks: BlobPart[] = [];
  private blob: Blob | null = null;
  private audio: HTMLAudioElement | null = null;
  private audioCtx: AudioContext | null = null;
  private analyser: AnalyserNode | null = null;
  private raf = 0;
  private startedAt = 0;

  subscribe(fn: Listener): () => void {
    this.listeners.add(fn);
    fn(this.snapshot());
    return () => this.listeners.delete(fn);
  }

  snapshot(): AudioProbeState {
    return { ...this.state };
  }

  private emit(patch: Partial<AudioProbeState>) {
    this.state = { ...this.state, ...patch };
    for (const fn of this.listeners) fn(this.snapshot());
  }

  async listDevices(): Promise<void> {
    try {
      const all = await navigator.mediaDevices.enumerateDevices();
      const devices = all
        .filter((d) => d.kind === "audioinput" || d.kind === "audiooutput")
        .map((d) => ({
          deviceId: d.deviceId,
          label: d.label || (d.kind === "audioinput" ? "麦克风" : "扬声器"),
          kind: d.kind,
        }));
      this.emit({ devices, error: null });
    } catch (e) {
      this.emit({ phase: "error", error: String(e) });
    }
  }

  selectDevice(deviceId: string): void {
    this.emit({ selectedDeviceId: deviceId || null });
  }

  async startRecording(): Promise<void> {
    if (this.state.phase === "recording" || this.state.phase === "requesting") return;
    this.emit({ phase: "requesting", error: null });
    try {
      const constraints: MediaStreamConstraints = {
        audio: this.state.selectedDeviceId
          ? { deviceId: { exact: this.state.selectedDeviceId } }
          : true,
      };
      this.stream = await navigator.mediaDevices.getUserMedia(constraints);
      await this.listDevices();
      this.chunks = [];
      this.recorder = new MediaRecorder(this.stream);
      this.recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) this.chunks.push(ev.data);
      };
      this.recorder.onstop = () => {
        if (this.state.phase === "recording" || this.state.phase === "requesting") {
          this.blob = new Blob(this.chunks, { type: this.recorder?.mimeType || "audio/webm" });
          this.emit({
            phase: "recorded",
            hasClip: true,
            level: 0,
            durationMs: Date.now() - this.startedAt,
          });
        }
        this.teardownStream();
      };
      this.startedAt = Date.now();
      this.recorder.start(100);
      this.emit({ phase: "recording", hasClip: false });
      this.startLevelMeter(this.stream);
    } catch (e) {
      this.teardownStream();
      this.emit({
        phase: "error",
        error: e instanceof Error ? e.message : String(e),
      });
    }
  }

  stopRecording(): void {
    if (this.recorder && this.recorder.state !== "inactive") {
      this.recorder.stop();
    } else {
      this.teardownStream();
      this.emit({ phase: "idle", level: 0 });
    }
  }

  cancelRecording(): void {
    if (this.recorder && this.recorder.state !== "inactive") {
      this.recorder.onstop = () => {
        this.teardownStream();
        this.emit({ phase: "idle", level: 0, durationMs: 0 });
      };
      this.recorder.stop();
      this.chunks = [];
      this.blob = null;
      this.emit({ hasClip: false });
      return;
    }
    this.teardownStream();
    this.chunks = [];
    this.blob = null;
    this.emit({ phase: "idle", level: 0, hasClip: false, durationMs: 0 });
  }

  async playClip(): Promise<void> {
    if (!this.blob) {
      this.emit({ error: "没有可播放的录音" });
      return;
    }
    this.stopPlayback();
    const url = URL.createObjectURL(this.blob);
    this.audio = new Audio(url);
    this.audio.onended = () => {
      URL.revokeObjectURL(url);
      this.audio = null;
      this.emit({ phase: "recorded", level: 0 });
    };
    this.emit({ phase: "playing", error: null });
    try {
      await this.audio.play();
      this.startPlaybackLevel(this.audio);
    } catch (e) {
      this.emit({ phase: "error", error: String(e) });
    }
  }

  stopPlayback(): void {
    cancelAnimationFrame(this.raf);
    if (this.audio) {
      this.audio.pause();
      this.audio = null;
    }
    this.emit({ level: 0 });
    if (this.state.phase === "playing") this.emit({ phase: "recorded" });
  }

  dispose(): void {
    this.cancelRecording();
    this.stopPlayback();
    void this.audioCtx?.close();
    this.audioCtx = null;
    this.listeners.clear();
  }

  private teardownStream(): void {
    cancelAnimationFrame(this.raf);
    this.stream?.getTracks().forEach((t) => t.stop());
    this.stream = null;
    this.analyser = null;
    this.emit({ level: 0 });
  }

  private ensureCtx(): AudioContext {
    if (!this.audioCtx) this.audioCtx = new AudioContext();
    return this.audioCtx;
  }

  private startLevelMeter(stream: MediaStream): void {
    const ctx = this.ensureCtx();
    const source = ctx.createMediaStreamSource(stream);
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 512;
    source.connect(analyser);
    this.analyser = analyser;
    const data = new Uint8Array(analyser.frequencyBinCount);
    const tick = () => {
      if (!this.analyser) return;
      this.analyser.getByteTimeDomainData(data);
      let sum = 0;
      for (let i = 0; i < data.length; i++) {
        const v = (data[i] - 128) / 128;
        sum += v * v;
      }
      const rms = Math.sqrt(sum / data.length);
      this.emit({ level: Math.min(1, rms * 3) });
      this.raf = requestAnimationFrame(tick);
    };
    this.raf = requestAnimationFrame(tick);
  }

  private startPlaybackLevel(audio: HTMLAudioElement): void {
    const ctx = this.ensureCtx();
    const source = ctx.createMediaElementSource(audio);
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 512;
    source.connect(analyser);
    analyser.connect(ctx.destination);
    this.analyser = analyser;
    const data = new Uint8Array(analyser.frequencyBinCount);
    const tick = () => {
      if (!this.analyser || this.state.phase !== "playing") return;
      this.analyser.getByteTimeDomainData(data);
      let sum = 0;
      for (let i = 0; i < data.length; i++) {
        const v = (data[i] - 128) / 128;
        sum += v * v;
      }
      const rms = Math.sqrt(sum / data.length);
      this.emit({ level: Math.min(1, rms * 3) });
      this.raf = requestAnimationFrame(tick);
    };
    this.raf = requestAnimationFrame(tick);
  }
}
