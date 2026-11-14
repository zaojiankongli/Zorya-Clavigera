---
feature: persona-voice-acceptance
status: acceptance-pending
updated: 2026-09-26
branch: master
commits: working tree (uncommitted at time of writing)
---

# 语音真实验收清单与自动化契约矩阵

> 本文档把"自动化能证明的"和"必须人耳验收的"分开。自动化绿不等于真实播放通过；
> 真机听感由用户填写下表后，本片才算语音侧收口。

## 1. 自动化契约矩阵（已由测试覆盖）

| 契约 | 覆盖位置 | 状态 |
|---|---|---|
| Provider 三态（disabled / needs_profile / configured） | `tests/test_provider_status.py`（含"只设 Key 未开档位"用例） | ✅ |
| `voice.speak` 契约字段（`audio_base64`/`encoding`/`sample_rate`/`bytes`） | `tests/test_voice_ports.py::test_speak_success_returns_audio_for_shell_playback` | ✅ |
| disabled 不假装出声（speak 拒绝路径） | `tests/test_voice_ports.py::test_speak_disabled_does_not_fake_audio`、`test_ws_voice_speak_declines` | ✅ |
| DPAPI 加密后写入磁盘 / 坏 blob fail-closed | `tests/test_persona_env_file.py`、Rust `secrets_are_encrypted_at_rest_and_roundtrip` | ✅ |
| 真实 MiMo 适配器请求/错误分层（MockTransport） | `tests/test_mimo_tts.py` | ✅ |

## 2. 壳层播放行为（代码级保护，无浏览器单测设施）

以下行为在 `shell/src` 中实现但**没有浏览器端单元测试**（shell 无 vitest 基建），
列为已知自动化缺口；它们由实现审查 + 人工验收共同覆盖：

- 历史快照回放的消息永不自动朗读（`markHistorySpoken`，useCompanion.ts）；
- 发送新消息立即停止当前播放（`sendChat` → `stopSpeaking`）；
- 错误占位回复（「（模型网关错误…」「（无法连接模型网关…」）不触发朗读；
- 播放器单一 owner（`speak.ts` 的 `current` 单实例，新播放先停旧）；
- 页脚静音开关持久化（localStorage `sora.voice.muted`）。

## 3. 真实人工验收清单（显式配置 MiMo 后执行）

环境：`SORA_VOICE_PROFILE=mimo-tts-template` + MiMo Key（设置页或本地配置文件），
重启 Core 后执行；主窗与桌面浮窗各过一遍。

| # | 步骤 | 期望 | 结果（主窗） | 结果（浮窗） |
|---|---|---|---|---|
| 1 | 发送一条普通消息 | 回复完成后能听到对应朗读 | ☐ | ☐ |
| 2 | 听感 | 音色（默认冰糖）/语速/采样率无异常（24000Hz） | ☐ | ☐ |
| 3 | 朗读中立即发送新消息 | 旧音频立刻停止，新回复完成后播新音频 | ☐ | ☐ |
| 4 | 断开网络/重启 Core 再重连 | 不重复播放历史消息 | ☐ | ☐ |
| 5 | 页脚静音开关 | 开启后新回复不再出声，重启后记住静音 | ☐ | ☐ |
| 6 | 未配置/仅设 Key | 界面显示"语音未启用 / 已设 API Key 未开启档位"，永不假装出声 | ☐ | ☐ |

记录字段：日期 ____、设备 ____、MiMo profile ____、执行人 ____。
未完成项与听感问题记入本表下方备注。

## 备注

（人工验收后填写：通过/失败/残留问题）
