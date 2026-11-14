---
feature: provider-run-error-visible
status: 已修——模型超时不再表现为「发消息没反应」：失败句子进聊天 + 超时可配置（默认 60s）
updated: 2026-10-19
baseline: HEAD 373dffb + 本片改动
sources: 用户实测数据（dist/sora-portable-2/test-data）；实测复现（真实 provider 调用）；tests/test_provider_timeout_config.py、tests/test_chat_run_error_visible.py（新）
---

# 真机反馈第一轮：「发消息没反应」的根因与修复

## 1. 现象与取证

用户用免安装包实测（干净数据根 + 真实模型配置）后报告：能发消息，但「没有反应」，也说不出连没连上。
我没有让他截图，而是直接读了他那次运行留下的库：

```text
runs:  status=error  provider_profile=openai-compatible-default  error=model_provider_timeout
       started_at=11:50:47.013   ended_at=11:51:17.866   (30.87 s)
messages: user "你好" (2 字节)  →  assistant 内容长度 0、status=error
```

结论：**不是连不上，也不是消息没发出去**——用户消息已写入数据库、run 已开始；模型调用在 **30.87 s** 后超时
（适配器的 30 s 读超时），助手消息被持久化成**空内容 + error**，而聊天界面只把状态写成一个小小的
「未完成」，正文是空气泡。从用户视角看，与「程序不理我」完全一样。

同一份数据根早先那次（没有模型配置）反而正常：`provider_profile=offline-v1`、run complete、
助手真回了话。所以「离线能回、配了模型不回」这条对比本身就是关键线索。

## 2. 直接测量（不是推断）

用用户真实配置直接调一次适配器（`OpenAICompatibleModel.stream`）：

| 尝试 | 首块延迟 | 总耗时 | 结果 |
| --- | --- | --- | --- |
| timeout 30 s | 13.28 s | 13.48 s | 14 块、21 字（成功） |
| timeout 120 s | 4.59 s | 4.59 s | 13 块、19 字（成功） |

端点可达（`/models` 1.10 s、TCP 0.27 s），本机没有代理环境变量。也就是说：这个网关的首块延迟在
几秒到十几秒间漂，**30 s 只是一个刚好不够的安全垫**——真实那次的 30.87 s 不是「网关挂了」，而是
「这一次比 30 秒慢」。

## 3. 修了什么（两半，缺一不可）

**A. 失败必须说话（壳）**：

- `coreErrorText.ts` 新增 `RUN_ERROR_TEXT`（5 个适配器失败码 → 中文句子）与 `describeRunError()`；
  **故意不并进 `CORE_ERROR_TEXT`**——那些是 `make_error` 码，有交叉核对测试，混进去会让校验失真。
- `useCompanion`：终态 `conversation.run_state(status=error)` 的 `error` 被翻译成
  `message.errorText`；若没匹配到气泡（老事件不带 message_id），退回应用级错误条，仍然不静默。
- `ChatPane`：渲染 `data-testid="chat-run-error"` 的错误行；有句子时不再同时显示「未完成」。

**B. 超时可配置且更合理（Core + 壳注入）**：

- 适配器默认 30 s → **60 s**（`DEFAULT_MODEL_TIMEOUT_S`），与网关自身的默认期限同阶；
  新增 `SORA_OPENAI_TIMEOUT_S`（1–600 s，env 或 `provider-env.json` 都可），坏值回落默认而不是崩。
- 解析放在 `OpenAICompatibleModel.__init__`：`build_model()` 与能力注册表两条构造路径**共用**同一结果，
  避免「从哪条路进来超时不一样」这种没人会找第二次的差异。
- `openai_settings()` 把该键一并带出（配置文件路径）；壳的 `PROVIDER_ENV_ALLOWLIST` 加同名变量（43 → 44），
  否则环境变量路径根本到不了 Core。

## 3.5 修后实测（用新包 + 用户那份数据根的副本 + 他的真实配置跑一轮真对话）

新包 `dist/sora-portable-3`（壳与冻结 Core 都重编）对**用户自己那份 state.db 的副本**发一条「你好」：

```text
providers: {chat: configured, asr: configured, embedding: configured, ...}
first_chunk_s=2.16  total_s=2.23  terminal=done  reply_chars=5
```

也就是说：同一条链路在新构建下**真的回了话**（2.16 s 首块，远低于 60 s 新默认）。
上一版同一份数据得到的是 `run_state:error:model_provider_timeout`、0 字节回复。

## 4. 复现命令（可在本机重跑）

```text
cd core
uv run pytest -q -o asyncio_mode=auto ../tests/test_provider_timeout_config.py   # 10 passed
uv run pytest -q -o asyncio_mode=auto ../tests/test_chat_run_error_visible.py    # 5 passed
```

## 5. 诚实边界

- 我没有看到用户当时的界面，只能从库与代码判断「空气泡 + 未完成」是当时的呈现；**真实渲染**由
  `tests/test_chat_run_error_visible.py` 的静态断言 + 下一次真人实测覆盖（没有再跑一遍浏览器 e2e）。
- 60 s 不是「保证够」：它只是高于实测冷路径（13 s）与那次失败（30.9 s）的安全垫，并且现在可调。
  如果网关长时间不响应，用户仍会在 60 s 后看到超时句子——这正是期望行为。
- 没做「自动改用离线模型」：那会把「模型挂了」悄悄换成「她换了个声音回答」，属于产品决策，不在本次。
