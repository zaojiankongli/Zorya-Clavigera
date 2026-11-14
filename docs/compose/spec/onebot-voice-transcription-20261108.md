# OneBot 语音段的识别路 — 2026-11-08

backlog 里「语音入站各需要识别与存储两条不同的路」：P-402 做完存储路，
本篇把识别路接上 Core 已有的 ASR 端口。

## 改动

- `onebot_bot.py` 的 `_collect_media` 在写对象仓的同时保留语音段字节；
  下载失败或写入失败时记一个空位，正文仍会说明没能转写。
- 新增 `_transcribe_audio`：语音段字节原样交给 `ctx.recognizer`
  （`sora.ports.voice.transcribe_or_decline`），编码格式由 ASR Provider
  判定，Core 不解析音频容器。Provider 给出文本时把「语音转写：…」拼进
  消息正文；零 Provider、Provider 报错、回包没有文本、字节没取到时
  正文写「（收到一段语音，未能转写）」。视频与文件段不送 ASR。
- `status()` 增 `transcribe_ok` / `transcribe_failed` 两个读数。
  附件引用与消息行的 `modality=voice` 不随识别结果变化。

零 Provider 规则保持：`DisabledRecognizer` 与未装配的 `recognizer` 都不
发起网络请求。字节格式由用户配置的网关决定，Core 不猜测 silk、amr 或
其它容器。

## Verification（真实跑过的命令与读数）

- `test_onebot_channel.py` → **43 passed**（新增五条：真本机 ASR 服务 +
  真 `OpenAICompatibleRecognizer` 把转写文本写进消息行、
  `DisabledRecognizer` 不假装转写、Provider 报错与回包无文本各一次、
  视频与文件段不送识别路）。既有 38 条保持绿。
- 受影响面 14 套件（含 `test_voice_ports.py` / `test_chained_voice.py` /
  `test_voice_omni_contract.py` / `test_architecture_layers.py` /
  `test_core_context_contract.py`）→ **164 passed**。
- ruff 全范围 → All checks passed。
- 全档 `uv run python scripts/verify_tree.py` → **VERIFY_TREE_OK 25 gate(s)**，
  退出码 0（1157.1s，`output/verify-tree-full-20261108-voice.log`）；
  11 道门 + 14 条旅程全绿，内含全量 pytest（832.5s）。
- 冻结产物重建：`build_core_exe.ps1` → BUILD_EXIT=0；
  `frozen_smoke.py` → FROZEN_SMOKE_OK；`perf_all.py --quick` →
  PERF_ALL_OK（无 stale artifact）。

## 诚实清单（未做项）

- 音频编码格式由 ASR Provider 判定；Provider 不接受 OneBot 语音段字节时
  消息正文会说明未能转写。
- 视频与文件段只有存储路；`get_image` 取回其它 image 形状未接。
- 富媒体出站未接；真实 QQ 账号端到端仍需运行中的 SnowLuma 实例。
