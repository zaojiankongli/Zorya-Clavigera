# 移除 QQ 官方机器人适配器，QQ 统一走 SnowLuma

日期：2026-11-17

## 起因

QQ 官方机器人适配器（`gateway/adapters/qq_bot.py` + `qq_protocol.py`）与 SnowLuma / OneBot v11
通道并存，两套通路各自维护。用户要求只保留 SnowLuma 一条 QQ 通路，删除官方适配器。

## 删除范围

后端（`core/src/sora`）：

- `gateway/adapters/qq_bot.py`、`gateway/adapters/qq_protocol.py` 整文件删除。
- `gateway/config.py`：删除 `QqBotConfig`、`_qq_valid_api_base`、`_QQ_LOOPBACK_HOSTS`、
  `QQ_API_BASE_DEFAULT` / `QQ_API_BASE_SANDBOX` / `QQ_TOKEN_BASE_DEFAULT` 与 `urlsplit` 导入；
  开关拼写常量 `_QQ_SANDBOX_TRUTHY` / `_QQ_SANDBOX_FALSY` 更名为 `_TRUTHY_VALUES` / `_FALSY_VALUES`
  （现只服务 OneBot 通道）。`Channel` 字面量保留 `"qq"`，它是通用渠道标识。
- `gateway/service.py`：删除 `QqBotAdapter` 导入、`qq_config` 构造参数与接线。
- `app.py`：删除 `QqBotConfig` 导入与 `qq_config` 传参。
- `provider_env.py`：删除 `SORA_QQ_APP_ID`、`SORA_QQ_APP_SECRET`、`SORA_QQ_ALLOWED_SENDERS`、
  `SORA_QQ_PAIRING`、`SORA_QQ_API_BASE`、`SORA_QQ_SANDBOX`、`SORA_QQ_TOKEN_BASE_URL` 七个字段；
  重新生成 `provider_env_generated.rs` 与 `providerEnvSchema.generated.ts`（50 keys / 6 groups）。

壳（`shell/src`）：

- `ChannelsPanel.vue`：删除 QQ 身份配对段（候选 openid、采纳按钮、提示、样式），随之精简
  `Adapter` 类型里的 `pairing` / `pairing_candidates` 字段、`restart` / `backend` 属性与
  `invoke` / `isTauri` / `describeTechnicalFailure` 导入。
- `AdminApp.vue`：`<ChannelsPanel>` 不再传 `restart` / `backend`。

测试与脚本：

- 删除 `tests/test_qq_adapter.py`、`tests/test_qq_protocol.py`、`tests/test_qq_inbound_media.py`、
  `tests/test_qq_adapter_read_failures.py`、`tests/qq_fake_server.py`、`shell/e2e/qq-pairing.e2e.mjs`、
  `scripts/verify_qq_channel.py`、`scripts/e2e_qq_pairing.py`。
- 同步清理引用：`test_failure_log_levels.py`、`test_gateway_error_text_covers_codes.py`、
  `test_no_silent_pass.py`、`test_provider_env_schema.py`、`test_temp_root.py`、
  `test_packaged_journey_member.py`、`test_performance_catalog.py`、`performance.py`、
  `verify_tree.py`、`e2e_ui_packaged.py`，以及壳端 `gatewayErrorText.ts` 的 17 条官方专属错误文案。

## 保留

- SnowLuma / OneBot v11 通道（`onebot_bot.py`、`OneBotConfig`、`/onebot/ws`）完全不变。
- `Channel` 枚举仍含 `qq`，网关绑定与路由语义不变。
- 官方适配器的主题切片文档已整篇删除；交接文档与路线图中的相关引用一并清理，`doc_claims.py` 通过。

## Verification

- `pytest`：`test_gateway` / `test_provider_env_schema` / `test_gateway_error_text_covers_codes` /
  `test_failure_log_levels` / `test_no_silent_pass` / `test_temp_root` / `test_packaged_journey_member` /
  `test_performance_catalog` / `test_architecture_layers` / `test_adr_packages` / `test_adr_tables` /
  `test_core_context_contract` 合跑 **171 passed**。
- `ruff check`：改动文件 All checks passed。
- `scripts/shell_lint.py`：`SHELL_LINT_OK`。
- `scripts/shell_build.py`：`SHELL_BUILD_OK`（17 js bundles）。
- `scripts/doc_claims.py`：`DOC_CLAIMS_OK`。
- 文档：删除 8 篇官方适配器主题切片；全库指向它们的链接清零；历史过程中出现失效文件名的地方改为中性表述；`doc_claims.py` 通过。
- 引用壳源码的测试（`test_provider_env_file` / `test_refresh_queue` / `test_shell_technical_error_text` / `test_shell_split` / `test_shell_testid_inventory` 等 15 个）合跑通过；testid 钩子总数 339→337、被旅程引用 225→223 已同步文档。

未做：全量 `pytest`、`perf_all`、`eval_all`、真机 QQ 收发读数。
