import { invoke, isTauri } from "@tauri-apps/api/core";
import { computed, onMounted, onUnmounted, ref } from "vue";
import type { PresentationState } from "../avatar/types";
import type { SendFn, ToolApprovalItem } from "../components/SettingsPanel.vue";

export type Onboarding = {
  state: string; vault_mode: string | null; vault_exists: boolean; nickname: string | null;
  providers: Record<string, string>; sqlite_vec: string | null; data_dir: string;
};
type CoreStatus = {
  phase: string; error: string | null;
  ready: { host: string; port: number; token: string; version: string; data_dir: string } | null;
};
type Health = { status: string; db_ok: boolean; providers: Record<string, string>; core_version: string };
export type ChatMessage = { id: string; role: string; content: string; status: string; run_id?: string };
type Reply = { type: string; payload: Record<string, unknown>; reply_to?: string };

export function useCompanion() {
  const status = ref<CoreStatus | null>(null);
  const health = ref<Health | null>(null);
  const onboarding = ref<Onboarding | null>(null);
  const presentation = ref<PresentationState | null>(null);
  const wsState = ref("idle");
  const error = ref("");
  const messages = ref<ChatMessage[]>([]);
  const conversationId = ref<string | null>(null);
  const activeRunId = ref<string | null>(null);
  const sending = ref(false);
  const pendingApprovals = ref<ToolApprovalItem[]>([]);
  const lastToolResult = ref<Record<string, unknown> | null>(null);
  const lastOpenUrl = ref<string | null>(null);
  const profiles = ref<Array<Record<string, unknown>>>([]);
  const authed = computed(() => wsState.value === "authed");
  const needsWizard = computed(() => onboarding.value && onboarding.value.state !== "completed");
  const connectionLabel = computed(() => authed.value ? "已连接" : wsState.value === "connecting" ? "连接中" : "未连接");
  let socket: WebSocket | null = null;
  let timer: number | undefined;
  let disposed = false;
  let refreshing = false;
  let endpoint = "";

  const send: SendFn = (type, payload = {}, expect) => new Promise((resolve, reject) => {
    const connection = socket;
    if (!connection || connection.readyState !== WebSocket.OPEN || !authed.value) {
      reject(new Error("早空暂时没有连接")); return;
    }
    const id = crypto.randomUUID();
    const cleanup = () => {
      clearTimeout(timeout); connection.removeEventListener("message", onMessage);
      connection.removeEventListener("close", onClose);
    };
    const onClose = () => { cleanup(); reject(new Error("连接已断开")); };
    const timeout = window.setTimeout(() => { cleanup(); reject(new Error("请求超时")); }, 30000);
    const onMessage = (event: MessageEvent) => {
      let reply: Reply;
      try { reply = JSON.parse(event.data); } catch { return; }
      if (reply.reply_to !== id) return;
      cleanup();
      if (reply.type === "error") reject(new Error(String(reply.payload.message ?? "请求失败")));
      else if (expect && !expect.includes(reply.type)) reject(new Error("应答类型不匹配"));
      else resolve(reply);
    };
    connection.addEventListener("message", onMessage);
    connection.addEventListener("close", onClose);
    try { connection.send(JSON.stringify({ v: 1, revision: 0, id, type, payload })); }
    catch (e) { cleanup(); reject(e); }
  });

  async function request(type: string, payload: Record<string, unknown> = {}) {
    try { return await send(type, payload); }
    catch (e) { error.value = String(e); return null; }
  }

  // A run is "active" only while one of its messages is still streaming. The
  // protocol's success path ends with conversation.delta(done=true) followed by
  // conversation.message and never emits a terminal conversation.run_state -
  // that event is cancel/error only (see docs/compose/spec/m5-soak-runner.md).
  // Clearing activeRunId only on run_state therefore left the composer stuck on
  // "停止回应" after the first reply: exactly one message could be sent per page
  // load, and the send button never came back. Derive it from message status.
  function syncActiveRun() {
    activeRunId.value = [...messages.value].reverse().find((m) => m.status === "streaming")?.run_id ?? null;
  }

  function apply(reply: Reply) {
    const p = reply.payload;
    if (reply.type === "onboarding.state") onboarding.value = p as unknown as Onboarding;
    else if (reply.type === "presentation.state") presentation.value = p as unknown as PresentationState;
    else if (reply.type === "core.snapshot_state" || reply.type === "conversation.history_state") {
      messages.value = (p.messages as ChatMessage[]) || [];
      conversationId.value = (p.conversation_id as string) || null;
      syncActiveRun();
      if (p.presentation) presentation.value = p.presentation as PresentationState;
    } else if (reply.type.startsWith("conversation.")) {
      const cid = p.conversation_id as string | undefined;
      if (cid && conversationId.value && cid !== conversationId.value) return;
      if (!conversationId.value && cid) conversationId.value = cid;
      if (reply.type === "conversation.ack") {
        // The run id must live on the message too: syncActiveRun() reads it from
        // there, so a message pushed without it would hide the stop button as soon
        // as the first delta arrived, making a running reply impossible to cancel.
        const runId = (p.run_id as string) || undefined;
        const id = p.assistant_message_id as string;
        if (id && !messages.value.some((m) => m.id === id))
          messages.value.push({ id, role: "assistant", content: "", status: "streaming", run_id: runId });
        activeRunId.value = runId ?? null;
      } else if (reply.type === "conversation.delta") {
        const id = p.message_id as string;
        let message = messages.value.find((m) => m.id === id);
        if (!message) { message = { id, role: "assistant", content: "", status: "streaming", run_id: (p.run_id as string) || undefined }; messages.value.push(message); }
        message.content += (p.text as string) || "";
        // The terminal delta carries no text but does carry done=true: it is the
        // success-path end of the run, so the message stops streaming here.
        if (p.done) message.status = "complete";
        syncActiveRun();
      } else if (reply.type === "conversation.message") {
        const message = messages.value.find((m) => m.id === p.id);
        if (message) Object.assign(message, { content: p.content ?? message.content, status: p.status ?? message.status });
        else messages.value.push(p as unknown as ChatMessage);
        syncActiveRun();
      } else if (reply.type === "conversation.run_state") {
        const state = String(p.status);
        if (["complete", "cancelled", "error"].includes(state)) {
          const message = messages.value.find((m) => m.id === p.message_id);
          if (message) message.status = state;
          // run_state carries no message_id on the timeout path, so fall back to
          // the run id; syncActiveRun() then decides from message status.
          if (!p.message_id && (!p.run_id || p.run_id === activeRunId.value)) activeRunId.value = null;
          syncActiveRun();
        }
      }
    } else if (reply.type === "tool.approval_required") {
      const id = p.operation_id as string;
      if (id && !pendingApprovals.value.some((item) => item.operation_id === id)) {
        pendingApprovals.value.push({ operation_id: id, name: String(p.name), args: p.args as Record<string, unknown>,
          expires_in_s: typeof p.expires_in_s === "number" ? p.expires_in_s : null, received_at: Date.now() });
      }
    } else if (reply.type === "tool.result") {
      pendingApprovals.value = pendingApprovals.value.filter((item) => item.operation_id !== p.operation_id);
      lastToolResult.value = p;
    } else if (reply.type === "shell.open_url") lastOpenUrl.value = (p.url as string) || null;
    else if (reply.type === "model.profiles_state") profiles.value = (p.profiles as Array<Record<string, unknown>>) || [];
    else if (reply.type === "error" && !reply.reply_to) error.value = String(p.message ?? "请求失败");
  }

  async function refresh() {
    if (!isTauri() || disposed || refreshing) return;
    refreshing = true;
    try {
      status.value = await invoke<CoreStatus>("core_status");
      if (disposed) return;
      const ready = status.value.ready;
      if (status.value.phase !== "ready" || !ready) return;
      const address = `ws://${ready.host}:${ready.port}/ws`;
      if (endpoint !== address) { socket?.close(); socket = null; endpoint = address; }
      if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)) return;
      const connection = new WebSocket(address);
      socket = connection;
      wsState.value = "connecting";
      connection.onopen = () => connection.send(JSON.stringify({ v: 1, revision: 0, type: "auth", payload: { token: ready.token } }));
      connection.onmessage = (event) => {
        if (socket !== connection || disposed) return;
        try {
          const reply = JSON.parse(event.data) as Reply;
          if (reply.type === "hello.ack") {
            wsState.value = "authed"; error.value = ""; pendingApprovals.value = [];
            void request("onboarding.status");
            void request("presentation.get");
            void request("core.snapshot", conversationId.value ? { conversation_id: conversationId.value } : {});
            void invoke<Health>("core_health").then((value) => { health.value = value; }).catch(() => {});
          } else apply(reply);
        } catch { error.value = "无法读取早空的回应"; }
      };
      connection.onerror = () => { if (socket === connection) wsState.value = "error"; };
      connection.onclose = () => {
        if (socket !== connection) return;
        socket = null; wsState.value = "idle"; activeRunId.value = null;
      };
    } catch (e) { error.value = String(e); }
    finally { refreshing = false; }
  }

  async function sendChat(text: string) {
    if (!text.trim() || !authed.value || sending.value) return false;
    sending.value = true; error.value = "";
    try {
      await send("conversation.send", { conversation_id: conversationId.value, text: text.trim() });
      return true;
    } catch (e) { error.value = String(e); return false; }
    finally { sending.value = false; }
  }
  const cancel = () => activeRunId.value ? request("conversation.cancel", { run_id: activeRunId.value }) : Promise.resolve(null);
  const history = () => request("core.snapshot", conversationId.value ? { conversation_id: conversationId.value } : {});
  async function restart() {
    socket?.close(); socket = null; wsState.value = "idle";
    try { await invoke("core_restart"); await refresh(); } catch (e) { error.value = String(e); }
  }
  onMounted(() => { void refresh(); timer = window.setInterval(refresh, 2500); });
  onUnmounted(() => { disposed = true; clearInterval(timer); socket?.close(); });
  return { status, health, onboarding, presentation, wsState, error, messages, conversationId, activeRunId,
    sending, pendingApprovals, lastToolResult, lastOpenUrl, profiles, authed, needsWizard, connectionLabel,
    send, request, sendChat, cancel, history, restart,
    approve: (id: string) => send("tool.approve", { operation_id: id }, ["tool.result"]),
    reject: (id: string) => send("tool.reject", { operation_id: id }, ["tool.result"]) };
}
