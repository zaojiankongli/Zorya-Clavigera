// Live2D Cubism Core is a plain <script> global (228 kB, 66 kB gzip). The vendored
// framework reads `Live2DCubismCore.*` while its module is being EVALUATED, so the
// core must already be on the page before `cubismRenderer` is imported -- that is
// why it used to be a blocking <script> tag in both entry HTML files, paid on every
// page view by windows and portraits that never mount a Cubism model.
//
// Now that the framework itself is imported on demand, the core can be too: this
// module is the single owner of that load, and AvatarStage awaits it immediately
// before the dynamic import of the framework, which is exactly the ordering the
// framework needs. A failure here costs the avatar (AvatarStage renders the message
// and a retry button) instead of the entire window.
const CORE_SRC = "/vendor/cubism/live2dcubismcore.min.js";

let pending: Promise<void> | null = null;

export function loadCubismCore(): Promise<void> {
  if (pending) return pending;
  pending = new Promise<void>((resolve, reject) => {
    const script = document.createElement("script");
    script.src = CORE_SRC;
    script.onload = () => resolve();
    script.onerror = () => { script.remove(); reject(new Error("Live2D 运行库加载失败")); };
    document.head.appendChild(script);
  }).catch((error) => {
    // A failed load must not be cached as the answer for every later retry.
    pending = null;
    throw error;
  });
  return pending;
}
