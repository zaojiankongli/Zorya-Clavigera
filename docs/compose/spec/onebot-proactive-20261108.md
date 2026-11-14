# 她主动开口时把那句话发到 QQ（OneBot 通道）— 2026-11-08

两条通道的额度差别见 [onebot-snowluma-channel-20261107.md](onebot-snowluma-channel-20261107.md)
§接入现成项目的依据。本篇把 Core 的主动开口接到这条通道，做成**默认关**的
显式开关，用户不打开就不会往 QQ 发任何主动消息。

## 目标怎么定

不引入「默认收件人」配置：每条连接记住它上面最近一次私聊的发送者，
主动开口只发给这个真实对话里出现过的人。群消息不覆盖这个目标，因此
群里不会收到她的主动消息。同一条主动消息按 Core 的消息 id 只发一次。

## 实现

- `provider_env.py` 增 `SORA_ONEBOT_PROACTIVE`（开关，默认关）；
  `generate_provider_env.py` 重生成 Rust 白名单与设置页表单。
  `OneBotConfig.from_env()` 解析它，未显式开启时 `proactive=False`。
- `onebot_protocol.py` 抽出 `private_action(user_id, text, echo)`，
  被动回复与主动开口共用同一个动作构造点。
- `onebot_bot.py`：`start()` 通过 `ctx.add_emitter` 订阅 Core 的广播漏斗，
  `close()` 移除订阅；每条连接维护 `websocket → 最近私聊发送者`。
  `_on_core_event` 按「事件带 `initiative_reason` 键」识别主动消息：
  `reason_for_initiative` 可能返回 None，普通回合的助手消息不带这个键，
  按键存在判定覆盖两种生产形状。读数增 `proactive_sent` /
  `proactive_skipped`，失败沿用既有 `send_failed` 错误码。
- 主动消息来自 `initiative_speaker` 的同一个 `conversation.message`
  广播，桌面与这条通道看到同一句话，记忆与情绪状态仍由 Core 持有。

## Verification（真实跑过的命令与读数）

- `test_onebot_channel.py` → **26 passed**：新增七条，覆盖开关默认关、
  开启后送达最近私聊发送者、同一条只发一次、无私聊目标时跳过、
  `initiative_reason` 为 None 的生产路径、普通助手消息不推到 QQ、
  配置解析。负对照用「下一条 WS 帧必须是新的私聊回复」驱动，不靠等待
  超时推断。
- 壳与受影响面 12 套件合验（provider_env / core_context_contract /
  initiative_speaker / initiative_mode / initiative_rejudge /
  architecture_layers / command_surface_inventory / shell_testid_inventory /
  gateway / gateway_error_text_covers_codes / onebot_channel）→ **191 passed**。
- `shell_lint.py` → SHELL_LINT_OK；`shell_build.py` → SHELL_BUILD_OK；
  ruff 全范围 → All checks passed。
- 全量：`cd core && uv run pytest -q` → **4477 passed / 10 skipped / 0 failed**，
  退出码 0（16:56，`output/suite-20261108-proactive.log`）。
- 冻结产物重建：`build_core_exe.ps1` → BUILD_EXIT=0；
  `frozen_smoke.py` → FROZEN_SMOKE_OK；`perf_all.py --quick` →
  PERF_ALL_OK（无 stale artifact）。

## 诚实清单（未做项）

- 主动消息只发私聊目标；群里的主动开口需要另定目标规则。
- `record_only` 主动模式是否经过同一广播未单独驱动，按同一 emit 路径处理。
- 真实 QQ 账号端到端仍需一个运行中的 SnowLuma 实例。
- 语音段、视频/文件段、富媒体出站与 `get_image` 取回其它 image 形状未接。
