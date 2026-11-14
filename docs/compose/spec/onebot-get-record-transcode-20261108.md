# 用 get_record 把语音缓存键转成标准 WAV — 2026-11-08

## 一手依据

`D:\SnowLuma\index.mjs` 的 `defineAction({name: "get_record"})`：参数
`file` 取自语音消息段，`out_format` 取 `wav` 等格式时服务端转码，
成功回包在 `mediaInfoSchema` 之外附带 `out_format` 与 `base64`
（转码后的音频字节）；格式转换依赖服务端可用的转换工具。

## 改动

- `onebot_protocol.py`：`OneBotInbound` 增 `pending_record_files`，
  record 段里没有下载地址的 `file` / `file_id` 收进这个元组；
  新增 `get_record_action` 与 `record_audio_from_response`，回包按
  `retcode`、echo 前缀、`out_format` 白名单、`base64` 解码结果逐项校验，
  字节上限与对象仓上传口同用 `MAX_ASSET_BYTES`。
  base64 解码与内联图片段共用同一个 `_decode_base64`。
- `onebot_bot.py`：P-412 的动作聚合机制扩到两类动作，按 echo 前缀
  分派 `get_image` 与 `get_record` 回包；到齐或超时后一次派发。
  转码字节写入对象仓（`audio/wav`），并按真实媒体标注交给 ASR Provider；
  回包不可用或超时补一个空位，正文写明未能转写。
  `status()` 增 `record_actions_sent` / `resolved` / `failed`。
  图片与语音两类动作可以出现在同一条消息里，合成一个回合。

## Verification（真实跑过的命令与读数）

- `test_onebot_channel.py` → **66 passed**（新增七条：动作与回包形状、
  缓存键解析、真本机 ASR 服务收到转码后的 WAV 并把转写文本写进消息行、
  坏回包三类、图片与语音两类回包合成一个回合）。既有 59 条保持绿。
- 受影响面 14 套件 → **212 passed**；ruff 全范围 → All checks passed。
- 全档 `uv run python scripts/verify_tree.py` → **VERIFY_TREE_OK 25 gate(s)**，
  退出码 0（1194.1s，`output/verify-tree-full-20261108-record-final.log`）；
  11 道门 + 14 条旅程全绿，内含全量 pytest **4530 passed / 10 skipped /
  0 failed**（862.00s）与 `e2e_inner_space`（93.7s）。
- 冻结产物重建：`build_core_exe.ps1` → BUILD_EXIT=0；
  `frozen_smoke.py` → FROZEN_SMOKE_OK；`perf_all.py --quick` →
  PERF_ALL_OK（无 stale artifact）。
- 全档里 `e2e_inner_space` 刷新后的分钟读数允许跨过一次时钟边界，
  超过一分钟才算时间漂移；`test_inner_space_flake_and_member.py` 的静态固定
  跟着比较形状一起更新。`shell_lint.py` → SHELL_LINT_OK，
  该旅程单跑两次都是 `INNER_SPACE_E2E_OK 67 step(s)`。

## 诚实清单（未做项）

- 转码依赖 SnowLuma 服务端的转换工具；工具不可用或缓存未命中时
  正文说明未能转写，文本回合照常。
- 富媒体出站未接；真实 QQ 账号端到端仍需运行中的 SnowLuma 实例并登录。
