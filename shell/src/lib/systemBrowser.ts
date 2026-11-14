// 打开本机管理端页面。
//
// 三条路都试过，结果是：
//   1. window.open —— Tauri 的 WebView 不实现它，wry 对未注册处理器的
//      NewWindowRequested 直接 SetHandled(true)，点击后没有任何反应；
//   2. opener 插件 / ShellExecuteW —— 从壳进程调用会返回成功却不启动浏览器；
//   3. cmd stop start / explorer.exe —— 从壳进程分别静默失败与 0xC0000142。
// 同一个命令从普通 PowerShell 调用能正常拉起浏览器，所以问题在壳进程这一侧，
// 不在地址。这里改用壳自己开一扇窗口，路径与推流层相同、已经被验证过。

const TAURI_GLOBAL = "__TAURI_INTERNALS__";
export const ADMIN_WINDOW_LABEL = "admin";

/** 是否跑在 Tauri 运行时里。浏览器开发时走 window.open。 */
export function runsInTauri(globals: Record<string, unknown>): boolean {
  return TAURI_GLOBAL in globals;
}

/** 管理端地址。分区名与 shell/src/admin/sections.ts 一致。 */
export function adminPageUrl(port: number, section?: string): string {
  const hash = section ? "#" + section : "";
  return "http://127.0.0.1:" + port + "/admin" + hash;
}

type OpenWindowFn = (url: string, label: string) => Promise<void>;
type OpenTabFn = (url: string) => Window | null;

async function defaultOpenWindow(url: string, label: string): Promise<void> {
  const { WebviewWindow } = await import("@tauri-apps/api/webviewWindow");
  const existing = await WebviewWindow.getByLabel(label);
  if (existing) {
    // 标签唯一，且 Core 重启后端口可能变化：先关掉旧窗口，再按当前地址重开。
    await existing.close();
  }
  const created = new WebviewWindow(label, {
    url,
    title: "早空 · 管理端",
    width: 1180,
    height: 860,
    minWidth: 900,
    minHeight: 640,
  });
  await new Promise<void>((resolve, reject) => {
    void created.once("tauri://created", () => resolve());
    void created.once("tauri://error", (event) =>
      reject(new Error("管理端窗口创建失败：" + JSON.stringify(event.payload))),
    );
  });
}

function defaultOpenTab(url: string): Window | null {
  return window.open(url, "_blank");
}

/**
 * 打开管理端。Tauri 里开一扇壳的窗口，浏览器里开新标签页。
 *
 * 浏览器拦截弹窗时 window.open 返回 null，这里抛出，调用方据此告诉用户
 * 「允许本站弹出窗口」；静默忽略会让按钮看起来是坏的。
 */
export async function openAdminPage(
  port: number,
  section?: string,
  options: {
    globals?: Record<string, unknown>;
    openWindow?: OpenWindowFn;
    openTab?: OpenTabFn;
  } = {},
): Promise<void> {
  const globals = options.globals ?? (window as unknown as Record<string, unknown>);
  const openWindow = options.openWindow ?? defaultOpenWindow;
  const openTab = options.openTab ?? defaultOpenTab;
  const url = adminPageUrl(port, section);
  if (runsInTauri(globals)) {
    await openWindow(url, ADMIN_WINDOW_LABEL);
    return;
  }
  const opened = openTab(url);
  if (opened === null) {
    throw new Error("浏览器拦截了新窗口，请允许本站弹出窗口后重试");
  }
}
