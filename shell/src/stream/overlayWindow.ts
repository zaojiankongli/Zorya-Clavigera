// 推流层的打开方式：Tauri 里开一个真正的独立窗口，浏览器里开一个弹出窗口。
//
// 两边的差别只在窗口怎么创建；叠图层本身是同一个页面（overlay.html），所以
// 直播软件抓哪一个都一样。

export const OVERLAY_LABEL = "stream-overlay";
export const OVERLAY_PAGE = "overlay.html";
/** 创建窗口的等待上限：静默失败会让调用方的 Promise 永远挂着。 */
const CREATE_TIMEOUT_MS = 8000;

let creating: Promise<void> | null = null;
let browserWindow: Window | null = null;

/** 是否跑在 Tauri 里。浏览器开发时走 window.open。 */
export function overlaySupported(globals: Record<string, unknown>): boolean {
  return "__TAURI_INTERNALS__" in globals;
}

function describePayload(payload: unknown): string {
  if (typeof payload === "string") return payload;
  try {
    const text = JSON.stringify(payload);
    return text && text !== "{}" ? text : "窗口创建失败";
  } catch {
    return "窗口创建失败";
  }
}

async function createTauriWindow(): Promise<void> {
  const { WebviewWindow } = await import("@tauri-apps/api/webviewWindow");
  const existing = await WebviewWindow.getByLabel(OVERLAY_LABEL);
  if (existing) {
    await existing.setFocus();
    return;
  }
  const created = new WebviewWindow(OVERLAY_LABEL, {
    url: OVERLAY_PAGE,
    title: "早空推流层",
    width: 900,
    height: 700,
    transparent: true,
    decorations: false,
    alwaysOnTop: true,
    resizable: true,
  });
  await new Promise<void>((resolve, reject) => {
    const timer = setTimeout(
      () => reject(new Error("推流层窗口创建超时")),
      CREATE_TIMEOUT_MS,
    );
    const settle = (finish: () => void) => {
      clearTimeout(timer);
      finish();
    };
    void created.once("tauri://created", () => settle(resolve));
    void created.once("tauri://error", (event) =>
      settle(() => reject(new Error(describePayload(event.payload)))),
    );
  });
}

export async function openOverlayWindow(): Promise<void> {
  if (!overlaySupported(window as unknown as Record<string, unknown>)) {
    const opened = window.open(
      OVERLAY_PAGE,
      OVERLAY_LABEL,
      "width=900,height=700,menubar=no,toolbar=no",
    );
    if (opened === null) {
      throw new Error("浏览器拦截了推流层弹窗，请允许本站弹出窗口后重试");
    }
    browserWindow = opened;
    return;
  }
  // 连点两次只创建一次：第二次复用同一次创建流程，而不是撞上重复标签。
  if (creating !== null) {
    await creating;
    return;
  }
  creating = createTauriWindow();
  try {
    await creating;
  } finally {
    creating = null;
  }
}

export async function closeOverlayWindow(): Promise<void> {
  if (!overlaySupported(window as unknown as Record<string, unknown>)) {
    browserWindow?.close();
    browserWindow = null;
    return;
  }
  const { WebviewWindow } = await import("@tauri-apps/api/webviewWindow");
  const existing = await WebviewWindow.getByLabel(OVERLAY_LABEL);
  if (existing) await existing.close();
}

/** 主窗按钮用的开关：开着就关，没开就开。 */
export async function toggleOverlayWindow(): Promise<void> {
  if (!overlaySupported(window as unknown as Record<string, unknown>)) {
    if (browserWindow !== null && !browserWindow.closed) {
      browserWindow.close();
      browserWindow = null;
      return;
    }
    await openOverlayWindow();
    return;
  }
  if (creating !== null) {
    await creating;
    return;
  }
  const { WebviewWindow } = await import("@tauri-apps/api/webviewWindow");
  const existing = await WebviewWindow.getByLabel(OVERLAY_LABEL);
  if (existing) {
    await existing.close();
    return;
  }
  await openOverlayWindow();
}
