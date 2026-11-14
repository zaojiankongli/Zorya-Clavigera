/**
 * Chinese text for the error VALUES Core puts in `gateway.status` (see
 * docs/compose/spec/gateway-error-text-at-the-shell-boundary-20261019.md).
 *
 * WHY THIS EXISTS
 * ---------------
 * §6.183 fixed the IPC **code** family: `useCompanion` used to reject with Core's
 * raw English message, so a Chinese user could be shown "goals not initialized"
 * as the whole sentence. That round ended by naming this second family and
 * explicitly NOT measuring it:
 *
 *   > shell 里还有别的地方自己拼 Core 文本（例如 ChannelsPanel 的
 *   > `连接失败：${adapter.error}` —— 适配器的错误，不是 IPC code，本轮没管、没量它是否英文）
 *
 * Measured 2026-10-19: `gateway.status` carries `error` (listener/gateway state)
 * and `adapters[*].error` (per adapter), and both are English snake_case
 * **codes**, never sentences -- `listener_failed`, `invalid_credentials`,
 * `token_rate_limited`, `reply_too_large`, ... `ChannelsPanel` rendered them with
 * no Chinese sentence at all: the `role="alert"` line was
 * `{{ error || gateway?.error || adapterError }}`, so a gateway that failed to bind
 * showed the user exactly "listener_failed".
 *
 * Same fix as §6.183, at the same boundary: the CODE picks a Chinese sentence and
 * the code itself is kept as labelled detail.
 *
 * WHERE THE SET COMES FROM (and why it is closed)
 * -----------------------------------------------
 * 33 codes. Two independent enumerations agreed on the same set: a static scan of
 * every shape that writes these two fields, and a second pass that *drove* the
 * real configs/listener/adapter and read `.error` back (see
 * tests/test_gateway_error_text_covers_codes.py). The runtime-derived values are
 * closed, not open-ended:
 *
 *   * `self.last_error = exc.code` stores **our** `GatewayError` code, whose
 *     literals all live in `core/src/sora/gateway/service.py`.
 *   * The platform's own `code` never becomes a string here: `_access_token`
 *     maps it to `token_rate_limited`/`token_rejected` (`qq_bot.py:431-434`) and
 *     deliberately keeps the platform's `message` out of the state.
 *   * The only stored payload code is `reuse of row["error_code"]`, written as
 *     "run_failed" or nothing.
 *
 * An earlier draft of this file claimed the opposite (that the platform's own
 * `error.code` was stored, making the set open-ended). That was wrong; the
 * fallback stays for unknown codes because a *future* adapter or a renamed code
 * must still render a readable sentence.
 */

/** Every gateway/adapter error value Core can put in `gateway.status`, with its Chinese sentence. */
export const GATEWAY_ERROR_TEXT: Record<string, string> = {
  answer_failed: "这条消息没能拿到回复",
  bind_failed: "监听端口无法绑定",
  connection_lost: "与平台的连接断开了",
  core_unavailable: "Core 内部服务尚未就绪",
  gateway_malformed: "平台返回的接入地址无法解析",
  gateway_rejected: "平台拒绝了接入请求",
  gateway_request_failed: "请求平台接入地址失败",
  heartbeat_timeout: "平台心跳没有回应",
  hello_timeout: "连上平台后没有收到握手回应",
  idempotency_conflict: "这条消息先前已处理过，未再执行",
  invalid_account_id: "OneBot 账号标识格式不合法",
  invalid_allowlist: "允许名单格式不合法",
  invalid_api_base: "平台接口地址不合法",
  invalid_credentials: "平台凭据不合法，无法登录",
  invalid_enabled: "网关启用开关的取值无法识别",
  invalid_channel: "通道名不合法",
  invalid_limits: "网关的端口或超时设置不合法",
  invalid_peer: "联动对方的标识不合法",
  invalid_proactive_group: "主动开口的群号格式不合法",
  invalid_token: "网关令牌不合法",
  invalid_token_base_url: "取令牌的地址不合法",
  listener_failed: "本地监听器启动失败",
  missing_token: "已打开但还没有配置令牌",
  no_authorized_senders: "还没有授权任何发件人",
  onebot_api_failed: "SnowLuma 拒绝了一个发送动作",
  not_found: "平台上没有找到这条消息对应的会话",
  protocol_error: "平台消息的格式不符合约定",
  reply_too_large: "回复内容超出平台的长度限制",
  reply_unavailable: "这条回复暂时取不到",
  run_failed: "这一回合在 Core 里没有跑完",
  send_failed: "消息没有发出去",
  send_rejected: "平台拒收了这条消息",
  shared_shell_token: "网关令牌与壳的令牌相同，出于安全被拒绝",
  storage_unavailable: "共享存储不可用",
  token_malformed: "平台的令牌响应无法解析",
  token_rate_limited: "取令牌被平台限流",
  token_rejected: "平台拒绝了凭据",
  token_request_failed: "请求平台令牌失败",
  unexpected_error: "适配器遇到未预期的错误",
  unavailable: "该平台当前不可用",
};

/**
 * Shown when the code is one this build does not know.
 *
 * Reachable in production, not a theoretical branch: the set is closed *for this
 * revision*, but a new adapter registered into `LocalChannelGateway.adapters` or a
 * renamed code would arrive here, and it must still read as a sentence.
 */
export const GATEWAY_ERROR_FALLBACK = "平台连接出现异常";

/**
 * Every gateway `state` Core sets, with its Chinese label.
 *
 * The same panel renders this token in a status chip, and the screenshot of the
 * first render pass showed the user **"misconfigured"** -- the scoped-audit's
 * "adjacent leak" (ChannelsPanel's `localState` fell through to `value.state`).
 * `ready` is kept although this Core emits `listening`: the status contract says
 * `listening`, older shells rendered `ready`, and `ChannelsPanel` accepts both.
 */
export const GATEWAY_STATE_TEXT: Record<string, string> = {
  disabled: "未启用",
  listening: "可用",
  misconfigured: "配置有误",
  ready: "可用",
  starting: "启动中",
  stopped: "已停止",
  stopping: "正在停止",
  unavailable: "不可用",
};

/**
 * The chip label for a gateway state.
 *
 * Known states get a short Chinese label (they must fit a status chip); an
 * UNKNOWN one keeps the raw token as labelled detail rather than showing the
 * user a bare English word, which is the defect this table exists to remove.
 */
export function gatewayStateLabel(state: unknown): string {
  const key = typeof state === "string" ? state : "";
  const known = Object.prototype.hasOwnProperty.call(GATEWAY_STATE_TEXT, key);
  if (known) return GATEWAY_STATE_TEXT[key];
  return key ? "状态未知（技术原因：" + key + "）" : "状态未知";
}

/**
 * A readable sentence for a gateway/adapter error value, with the code kept as detail.
 *
 * The code is never dropped. It is the only handle a user can quote to support,
 * and "连接失败" alone does not say whether the token, the allowlist or the
 * socket is at fault.
 */
export function describeGatewayError(code: unknown): string {
  const key = typeof code === "string" ? code : "";
  const sentence = GATEWAY_ERROR_TEXT[key] ?? GATEWAY_ERROR_FALLBACK;
  if (!key) return sentence;
  return sentence + "（技术原因：" + key + "）";
}
