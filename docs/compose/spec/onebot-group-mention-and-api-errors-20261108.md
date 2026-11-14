# OneBot 群消息 @ 过滤与动作回包失败可见 — 2026-11-08

P-395 的诚实清单里留着「群消息目前接受全部群事件（没有 @ 过滤）」。
本篇把这道过滤补齐，同时让 SnowLuma 拒绝发送动作这件事在诊断面看得见。

## 改动

- `provider_env.py` 增 `SORA_ONEBOT_GROUP_REQUIRE_AT`（开关，默认开，
  `default="1"`）；`generate_provider_env.py` 重生成 Rust 白名单与设置页
  表单，两个 checked-in 产物与声明一致。`OneBotConfig.from_env()` 解析它：
  空值取默认开，显式 `0`/`false` 才关。
- `onebot_protocol.py`：`OneBotInbound` 增 `at_self`。群事件按 `self_id`
  判定 `at` 段：命中自身 QQ 号或 `all` 为真，指向别人为不命中，缺少
  `self_id` 时保守按未命中；私聊恒为真。
- `onebot_bot.py`：开启过滤且群里没 @ 到她的事件只计
  `group_unmentioned`，不开回合、不写记忆；动作回包（`retcode != 0`）计
  `api_errors` 并把 `error` 置为 `onebot_api_failed`，回包内容不进读数
  或日志。`status()` 增两个计数，壳的渠道面板按既有 `error` 字段显示
  中文句子（`shell/src/lib/gatewayErrorText.ts` 补了对应文案）。

## Verification（真实跑过的命令与读数）

- `test_onebot_channel.py` → **19 passed**（原 14 条 + 群 @ 判定、开关默认、
  未 @ 群事件不进 Core、@ 群事件拿到 `send_group_msg`、动作回包失败可见
  五条）。未 @ 群事件的负对照用「随后一条私聊照常拿到回复」驱动，
  避免靠等待超时推断「没有发生」。
- 壳与结构门合验（provider_env_schema / provider_env_file /
  command_surface_inventory / shell_testid_inventory /
  gateway_error_text_covers_codes / architecture_layers / adr_packages /
  onebot_channel / gateway / qq_inbound_media）→ **167 passed**。
- `shell_lint.py` → SHELL_LINT_OK；`shell_build.py` → SHELL_BUILD_OK；
  ruff 全范围 → All checks passed。
- 全量：`cd core && uv run pytest -q` → **4470 passed / 10 skipped / 0 failed**，
  退出码 0（14:58，`output/suite-20261108-group.log`）。
- 冻结产物重建：`build_core_exe.ps1` → BUILD_EXIT=0；
  `frozen_smoke.py` → FROZEN_SMOKE_OK；`perf_all.py --quick` →
  PERF_ALL_OK（无 stale artifact）。

## 诚实清单（未做项）

- 主动开口经 OneBot 发送尚未接线：这需要先决定发给哪个 QQ 会话，
  属于产品决定。
- 语音段、视频/文件段、富媒体出站仍未接入；OneBot image 段的本地路径、
  `base64://` 数据与过期链接按 `get_image` 取回字节是下一步。
- 真实 QQ 账号端到端仍需一个运行中的 SnowLuma 实例。
