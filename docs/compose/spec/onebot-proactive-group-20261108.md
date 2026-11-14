# 主动开口的群目标 — 2026-11-08

P-397 的诚实清单留着「主动消息只发私聊目标；群里的主动开口需要另定
目标规则」。本篇把这条收口成显式配置：用户填了 QQ 群号，同一句主动
消息也发到那个群；留空时行为与之前完全一致，只发最近一次私聊的 QQ 号。

## 改动

- `provider_env.py` 增 `SORA_ONEBOT_PROACTIVE_GROUP_ID`（默认空）；
  `generate_provider_env.py` 重生成 Rust 白名单与设置页表单。
  `OneBotConfig.from_env()` 校验群号：必须是数字且在标识符长度内，
  显式填了非法值时返回 `invalid_proactive_group`（可见错误，不开监听）。
  `shell/src/lib/gatewayErrorText.ts` 补了对应中文句子。
- `onebot_protocol.py` 抽出 `group_action(group_id, text, echo)`，
  被动群回复与主动开口共用这一个动作构造点。
- `onebot_bot.py`：`_on_core_event` 在私聊动作之后，对配置的群号发一条
  `send_group_msg`；多连接时共用其中一条连接作为出口，每次广播只发一条
  群动作。群动作与私聊动作共用 `_proactive_delivered` 的幂等键，
  同一条主动消息重放时不会在群里出现第二句。`status()` 增
  `proactive_group_sent` 读数，发送失败沿用既有 `send_failed` 错误码。
- 没有私聊目标、但配置了群号且连接存在时，群动作仍会发出；
  没有连接时计入 `proactive_skipped`。

## Verification（真实跑过的命令与读数）

- `test_onebot_channel.py` → **30 passed**（新增四条：群号配置校验、
  私聊与群同时收到同一句、无私聊目标时群仍收到、重放只发一条群动作）。
  协议单测同时固定 `group_action` 与 `reply_action` 群分支同形。
- 壳与受影响面 11 套件合验（provider_env / gateway_error_text /
  command_surface_inventory / shell_testid_inventory / architecture_layers /
  adr_packages / core_context_contract / gateway / initiative_speaker /
  onebot_channel）→ **183 passed**。
- `shell_lint.py` → SHELL_LINT_OK；`shell_build.py` → SHELL_BUILD_OK；
  ruff 全范围 → All checks passed。
- 全量：`cd core && uv run pytest -q` → **4481 passed / 10 skipped / 0 failed**，
  退出码 0（16:40，`output/suite-20261108-group-proactive.log`）。
- `verify_tree.py --structure` → VERIFY_TREE_STRUCTURE_OK 9 gate(s)（41.0s）；
  `perf_all.py --quick` → PERF_ALL_OK（无 stale artifact）。
- 冻结产物重建：`build_core_exe.ps1` → BUILD_EXIT=0；
  `frozen_smoke.py` → FROZEN_SMOKE_OK。

## 诚实清单（未做项）

- 群号由用户显式填写；Core 不从群事件里猜应该往哪个群发主动消息。
- 真实 QQ 账号端到端仍需运行中的 SnowLuma 实例。
- 语音段、视频/文件段、富媒体出站与 `get_image` 取回其它 image 形状未接。
