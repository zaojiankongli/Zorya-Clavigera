import { onBeforeUnmount, ref, watch, type Ref } from "vue";
import { createAdminBridge, type AdminBridge } from "../lib/adminBridge";
import type { SendFn } from "../components/SettingsPanel.vue";
import { errorText } from "./format";

export type AdminRequest = (
  type: string,
  payload?: Record<string, unknown>,
) => Promise<Record<string, unknown>>;

export type AdminSession = {
  bridge: AdminBridge;
  authed: Ref<boolean>;
  error: Ref<string | null>;
  coreVersion: Ref<string | null>;
  versionError: Ref<string | null>;
  send: SendFn;
  request: AdminRequest;
  // 管理端的配置读写经由 bridge 的 HTTP 端点；桌面端组件不传 backend，仍走 Tauri IPC。
  configBackend: {
    get(): Promise<Record<string, string>>;
    set(values: Record<string, string>): Promise<string[]>;
  };
  restart: () => Promise<void>;
  reload: () => void;
};

// 面板读的是 reply.payload，bridge.request 已经给出应答的 payload 对象，
// 所以适配层把它包回 { type, payload }；应答类型由 bridge 的配对逻辑负责。
export function useAdminSession(): AdminSession {
  const bridge = createAdminBridge();
  const coreVersion = ref<string | null>(null);
  const versionError = ref<string | null>(null);

  const request: AdminRequest = (commandType, payload) => bridge.request(commandType, payload);

  const send: SendFn = (commandType, payload = {}) =>
    request(commandType, payload).then((data) => ({ type: commandType, payload: data }));

  // 管理端的配置读写与重启经由 bridge 的三个 HTTP 端点。
  const configBackend = {
    get: () => bridge.providerConfigGet(),
    set: (values: Record<string, string>) => bridge.providerConfigSet(values),
  };

  const restart = () => bridge.restartCore();
  // 顶栏「重新载入」只刷新管理端页面；重启 Core 是配置保存路径专属的动作。
  const reload = () => window.location.reload();

  // 顶部状态条的 Core 版本单独读一次，概览页卸载时状态条仍然有数可读。
  watch(
    bridge.authed,
    (ready) => {
      if (!ready) return;
      void request("health.get").then(
        (health) => {
          const version = health.core_version;
          coreVersion.value = typeof version === "string" ? version : null;
          versionError.value = null;
        },
        (cause: unknown) => {
          versionError.value = "读取 Core 版本失败：" + errorText(cause);
        },
      );
    },
    { immediate: true },
  );

  onBeforeUnmount(() => bridge.close());

  return {
    bridge,
    authed: bridge.authed,
    error: bridge.error,
    coreVersion,
    versionError,
    send,
    request,
    configBackend,
    restart,
    reload,
  };
}
