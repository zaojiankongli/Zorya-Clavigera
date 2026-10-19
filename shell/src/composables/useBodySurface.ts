import { invoke, isTauri } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import { computed, onMounted, onUnmounted, ref } from "vue";
import { describeTechnicalFailure } from "../lib/userFacingError";

export type BodyState = { primary: "main" | "float" | "hidden"; epoch: number; click_through: boolean; always_on_top: boolean };
export function useBodySurface(surface: "main" | "float") {
  const state = ref<BodyState>({ primary: isTauri() ? "hidden" : surface, epoch: 0, click_through: false, always_on_top: true });
  const error = ref("");
  const active = computed(() => state.value.primary === surface);
  let unlisten: UnlistenFn | null = null;
  let timer: number | undefined;
  let disposed = false;
  function accept(next: BodyState) { if (!disposed && next.epoch >= state.value.epoch) state.value = next; }
  async function command(name: string, args: Record<string, unknown> = {}) {
    error.value = "";
    if (!isTauri()) { error.value = "桌面窗口尚未启动"; return; }
    try { accept(await invoke<BodyState>(name, args)); } catch (e) { error.value = describeTechnicalFailure("桌面窗口操作失败", e); }
  }
  onMounted(async () => {
    if (!isTauri()) return;
    try {
      const stop = await listen<BodyState>("body-surface", (event) => accept(event.payload));
      if (disposed) { stop(); return; }
      unlisten = stop;
    } catch { /* body_status also recovers missed native events. */ }
    if (disposed) return;
    await command("body_status");
    if (!disposed) timer = window.setInterval(() => void command("body_status"), 2000);
  });
  onUnmounted(() => { disposed = true; unlisten?.(); clearInterval(timer); });
  return { state, active, error, switchTo: (target: BodyState["primary"]) => command("body_switch", { target }),
    clickThrough: (enabled: boolean) => command("body_set_click_through", { enabled }),
    pin: (enabled: boolean) => command("body_set_always_on_top", { enabled }) };
}
