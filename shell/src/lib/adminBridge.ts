import { ref, type Ref } from "vue";

import { technicalDetail } from "./userFacingError";

export interface AdminBridge {
  authed: Ref<boolean>;
  error: Ref<string | null>;
  request(type: string, payload?: Record<string, unknown>): Promise<Record<string, unknown>>;
  // 没有 reply_to 的推定事件（Core 的广播）。管理端的数据层靠它知道
  // 「刚刚有事发生」，再按需重读——不订阅的话，那一页永远停在加载时的那份。
  onEvent(handler: (type: string, payload: Record<string, unknown>) => void): () => void;
  providerConfigGet(): Promise<Record<string, string>>;
  providerConfigSet(values: Record<string, string>): Promise<string[]>;
  restartCore(): Promise<void>;
  close(): void;
}

interface Reply {
  type: string;
  payload: Record<string, unknown>;
  reply_to?: string;
}

interface Pending {
  resolve: (value: Record<string, unknown>) => void;
  reject: (reason: Error) => void;
  timer: number;
}

interface Outgoing {
  id: string;
  type: string;
  payload: Record<string, unknown>;
}

const REQUEST_TIMEOUT_MS = 30000;
// Core 因配置保存重启时，页面要等它退出、被壳重新拉起、再次监听同一个端口。
// 单次 900ms 的重连常常打在空窗里，所以按固定间隔重试有限次。
const RECONNECT_DELAY_MS = 900;
const RECONNECT_ATTEMPTS = 12;

// Core 的 Envelope.id 必须是合法 UUID；自增计数拼成 UUID 字符串，
// 响应的 reply_to 与它逐字相等，配对就靠这个 id。
function makeRequestId(counter: number): string {
  const tail = counter.toString(16).padStart(12, "0");
  return `00000000-0000-4000-8000-${tail}`;
}

function parseReply(raw: unknown): Reply | null {
  if (typeof raw !== "string") return null;
  let decoded: unknown;
  try {
    decoded = JSON.parse(raw) as unknown;
  } catch {
    return null;
  }
  if (typeof decoded !== "object" || decoded === null) return null;
  const record = decoded as Record<string, unknown>;
  if (typeof record.type !== "string") return null;
  const payload = record.payload;
  const reply: Reply = {
    type: record.type,
    payload:
      typeof payload === "object" && payload !== null && !Array.isArray(payload)
        ? (payload as Record<string, unknown>)
        : {},
  };
  if (typeof record.reply_to === "string") reply.reply_to = record.reply_to;
  return reply;
}

function parseToken(body: unknown): string | null {
  if (typeof body !== "object" || body === null || !("token" in body)) return null;
  const token = body.token;
  return typeof token === "string" && token.length > 0 ? token : null;
}

function describeError(payload: Record<string, unknown>): string {
  const code = typeof payload.code === "string" ? payload.code : "unknown";
  const message = typeof payload.message === "string" ? payload.message : "";
  return message ? `请求失败（${code}）：${message}` : `请求失败（${code}）`;
}

function errorText(cause: unknown): string {
  // 非 Error 抛出物走与 userFacingError 同一条渲染（JSON，再退类型名）：
  // String() 会把一个抛出的对象打成 "[object Object]"，诊断信息全丢。
  if (cause instanceof Error) return cause.message;
  return technicalDetail(cause) || `未知错误（${typeof cause}）`;
}

export function createAdminBridge(): AdminBridge {
  const authed = ref(false);
  const error = ref<string | null>(null);
  let socket: WebSocket | null = null;
  let nextId = 0;
  let closed = false;
  let reconnectAttempts = 0;
  // /admin/session 发下的令牌同时保护配置读写与重启三个端点。
  let adminToken: string | null = null;
  // 会话是异步建立的；管理分区可能在令牌回来之前就要读配置。等它，
  // 别把「还没连上」当成一次读取失败报给用户。
  let sessionReady: Promise<void> | null = null;

  function scheduleReconnect(): void {
    if (closed || reconnectAttempts >= RECONNECT_ATTEMPTS) return;
    reconnectAttempts += 1;
    window.setTimeout(() => {
      // 定时器可能排在关闭之后：那时再去取会话只会在已经关闭的页面上写一条错误。
      if (closed) return;
      sessionReady = connect();
    }, RECONNECT_DELAY_MS);
  }

  const pending = new Map<string, Pending>();
  const queue: Outgoing[] = [];
  const eventHandlers = new Set<(type: string, payload: Record<string, unknown>) => void>();

  function onEvent(handler: (type: string, payload: Record<string, unknown>) => void): () => void {
    eventHandlers.add(handler);
    return () => { eventHandlers.delete(handler); };
  }

  function setError(message: string): void {
    error.value = message;
  }

  function rejectPending(id: string, reason: Error): void {
    const entry = pending.get(id);
    if (!entry) return;
    pending.delete(id);
    window.clearTimeout(entry.timer);
    entry.reject(reason);
  }

  function removeFromQueue(id: string): void {
    const index = queue.findIndex((item) => item.id === id);
    if (index >= 0) queue.splice(index, 1);
  }

  function dispatch(message: Outgoing): void {
    const connection = socket;
    if (!connection || connection.readyState !== WebSocket.OPEN || !authed.value) {
      queue.push(message);
      return;
    }
    try {
      connection.send(
        JSON.stringify({
          v: 1,
          revision: 0,
          id: message.id,
          type: message.type,
          payload: message.payload,
        }),
      );
    } catch (cause) {
      rejectPending(message.id, cause instanceof Error ? cause : new Error(errorText(cause)));
      removeFromQueue(message.id);
    }
  }

  function flushQueue(): void {
    const waiting = queue.splice(0);
    for (const message of waiting) dispatch(message);
  }

  function handleMessage(event: MessageEvent): void {
    const reply = parseReply(event.data as unknown);
    if (!reply) return;
    if (reply.type === "hello.ack") {
      authed.value = true;
      error.value = null;
      reconnectAttempts = 0;
      flushQueue();
      return;
    }
    if (reply.type === "error") setError(describeError(reply.payload));
    const id = reply.reply_to;
    if (!id) {
      if (reply.type !== "error") {
        for (const handler of eventHandlers) handler(reply.type, reply.payload);
      }
      return;
    }
    const entry = pending.get(id);
    if (!entry) return;
    pending.delete(id);
    window.clearTimeout(entry.timer);
    if (reply.type === "error") {
      entry.reject(new Error(describeError(reply.payload)));
    } else {
      entry.resolve(reply.payload);
    }
  }

  function request(
    type: string,
    payload: Record<string, unknown> = {},
  ): Promise<Record<string, unknown>> {
    return new Promise<Record<string, unknown>>((resolve, reject) => {
      if (closed) {
        reject(new Error("本地连接已关闭"));
        return;
      }
      nextId += 1;
      const id = makeRequestId(nextId);
      const timer = window.setTimeout(() => {
        pending.delete(id);
        removeFromQueue(id);
        reject(new Error("请求超时"));
      }, REQUEST_TIMEOUT_MS);
      pending.set(id, { resolve, reject, timer });
      dispatch({ id, type, payload });
    });
  }

  function close(): void {
    if (closed) return;
    closed = true;
    const connection = socket;
    socket = null;
    if (connection) {
      connection.onopen = null;
      connection.onmessage = null;
      connection.onerror = null;
      connection.onclose = null;
      connection.close();
    }
    authed.value = false;
    for (const entry of pending.values()) {
      window.clearTimeout(entry.timer);
      entry.reject(new Error("本地连接已关闭"));
    }
    pending.clear();
    queue.length = 0;
  }


  // 三个管理端点与 /admin/session 同源，令牌经响应体交付后放在请求头里，
  // 不进 URL。浏览器对同源 POST 附带的 Origin 由 Core 的同源校验放行。
  async function adminFetch(path: string, init?: RequestInit): Promise<unknown> {
    if (!adminToken && sessionReady) await sessionReady;
    if (!adminToken) throw new Error("本地会话尚未就绪");
    const headers = new Headers(init?.headers);
    headers.set("X-Sora-Admin-Token", adminToken);
    const response = await fetch(path, { ...init, headers, cache: "no-store" });
    let body: unknown;
    try {
      body = (await response.json()) as unknown;
    } catch {
      throw new Error(`配置请求返回了无法解析的响应（HTTP ${response.status}）`);
    }
    if (!response.ok) {
      const record = body as Record<string, unknown>;
      const inner = record.error as Record<string, unknown> | undefined;
      const code = typeof inner?.code === "string" ? inner.code : `HTTP ${response.status}`;
      throw new Error(`配置请求失败（${code}）`);
    }
    return body;
  }

  async function providerConfigGet(): Promise<Record<string, string>> {
    const body = (await adminFetch("/admin/provider-config")) as Record<string, unknown>;
    const values = body.values;
    if (typeof values !== "object" || values === null || Array.isArray(values)) {
      throw new Error("配置响应缺少 values");
    }
    const result: Record<string, string> = {};
    for (const [key, value] of Object.entries(values)) {
      // 键的形状由 Core 的写入口校验（write_config_values 只收字符串），读回来
      // 却不是字符串说明本机配置文件被改坏了；静默丢掉那个键会把问题藏起来。
      if (typeof value !== "string") {
        throw new Error(`配置响应里的 ${key} 不是字符串`);
      }
      result[key] = value;
    }
    return result;
  }

  async function providerConfigSet(values: Record<string, string>): Promise<string[]> {
    const body = (await adminFetch("/admin/provider-config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ values }),
    })) as Record<string, unknown>;
    const keys = body.keys;
    if (!Array.isArray(keys) || keys.some((item: unknown) => typeof item !== "string")) {
      throw new Error("配置响应缺少 keys");
    }
    return keys as string[];
  }

  async function restartCore(): Promise<void> {
    await adminFetch("/admin/restart", { method: "POST" });
  }

  async function connect(): Promise<void> {
    let token: string;
    try {
      const response = await fetch("/admin/session");
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const body = (await response.json()) as unknown;
      const parsed = parseToken(body);
      if (!parsed) throw new Error("会话响应缺少令牌");
      token = parsed;
      adminToken = parsed;
    } catch (cause) {
      setError(`获取本地会话失败：${errorText(cause)}`);
      scheduleReconnect();
      return;
    }
    if (closed) return;
    const { hostname, port } = window.location;
    const authority = port ? `${hostname}:${port}` : hostname;
    const connection = new WebSocket(`ws://${authority}/ws`);
    socket = connection;
    connection.onopen = () => {
      connection.send(JSON.stringify({ v: 1, revision: 0, type: "auth", payload: { token } }));
    };
    connection.onmessage = (event: MessageEvent) => {
      handleMessage(event);
    };
    connection.onerror = () => {
      setError("本地连接出错");
    };
    connection.onclose = () => {
      if (socket !== connection) return;
      socket = null;
      authed.value = false;
      if (error.value === null) setError("本地连接已断开");
      for (const entry of pending.values()) {
        window.clearTimeout(entry.timer);
        entry.reject(new Error("本地连接已断开"));
      }
      pending.clear();
      queue.length = 0;
      // Core 因配置保存而重启时令牌会变，旧连接必然断开。重新取一次会话，
      // 管理端自己连回去，用户不必手动刷新页面。
      scheduleReconnect();
    };
  }

  sessionReady = connect();

  return { authed, error, request, onEvent, providerConfigGet, providerConfigSet, restartCore, close };
}
