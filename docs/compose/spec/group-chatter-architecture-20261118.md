# 群聊架构：presence 决策与公开群隐私边界（2026-11-18）

## 背景

QQ 群的水群原先在 OneBot 适配器里按条数与间隔判定，决策、状态、传输混在一起。本切片把发言决策移到 presence 层的 GroupChatter，适配器只负责收发；同时把公开群的记忆与提示词边界固定下来。

## 分层

- `core/src/sora/presence/group_chatter.py`：纯逻辑 GroupChatter，无 IO、不持连接、不读 runtime，构造注入 clock。按房间维护有界时间戳缓冲、冷却、短窗口密度、触发条数；档位映射节奏参数。返回原因限定在 SPEAK_REASONS 与 SILENCE_REASONS，未知原因抛出 ValueError。
- `core/src/sora/gateway/service.py`：LocalChannelGateway 持有 group_chatter，由 app.py 构造传入（关闭态也传 disabled 实例）。
- `core/src/sora/gateway/adapters/onebot_bot.py`：未 @ 且非唤醒的群消息先查 _delivered 去重，再问 GroupChatter；忙判定用 ctx.runs.has_active_run()。通过后走既有 submit 到 reply_action 回原群，去重、媒体、vision、分条沿用。唤醒词按独立片段匹配（开头、结尾，或前后紧邻空白与标点）。
- `core/src/sora/app.py`：按 OneBotConfig 的档位构造 GroupChatter 并传入网关。

## 消息来源标记

- `messages.turn_origin`（迁移 0067_turn_origin）：水群回合写 GROUP_CHATTER_MARKER，正常对话为 NULL。写入点在 application/conversation.py 的 insert_message 与 complete_run。
- 水群回合：跳过 _commit_user_turn 的记忆写入、insert_evidence(user_turn)、note_absence、maybe_speak_return、grow_familiarity、preempt_pending、step_coordinator.invalidate、_maybe_shared_story，以及 complete_run 的 assistant_turn 证据。消息行仍写入群会话，供群内接续。
- 生成阶段：水群回合跳过 _build_memory_context 整段与 prompt_nickname，系统提示词不渲染「对方的称呼」。

## 公开群提示词贡献者

PromptAssemblySpec 增加 audience_scope（public / private，默认 private）。水群回合只跑 public 的 8 项：persona.self_life、persona.output_rules、persona.mood、time.context、needs.signal、energy.load、skills.index、programme.segment。private 20 项留在私下对话。

## 档位

| 档位 | 冷却 | 密度 | 触发条数 | 强信号门槛 |
| --- | --- | --- | --- | --- |
| quiet | 60 秒 | 600 秒 2 句 | 12~24 | 2 个信号 |
| normal | 20 秒 | 300 秒 4 句 | 6~14 | 1 个信号 |
| active | 8 秒 | 300 秒 6 句 | 3~8 | 1 个信号 |

强信号：问句、求助、情绪、争执、带媒体，每个计 1；有内容但平淡的陈述算弱信号，只累计。得分不足且无媒体直接否决。密度是绝对约束，强信号越过累计阈值后仍受密度限制。旧数字字段保留读取作为显式覆盖，设置页标注已废弃。

## Verification

- `tests/test_group_chatter.py`：档位、阈值、冷却、密度、房间上限、原因封闭、stats 隐私。
- `tests/test_onebot_channel.py`：水群开关、强信号接话、冷却、群聊总开关、水群回合不写证据且消息行带 turn_origin。
- 回归：`test_group_chatter.py` + `test_onebot_channel.py` + `test_provider_env_schema.py` 共 124 passed；会话、提示词、记忆、分层与建表门禁共 45 passed；改动文件 ruff 全绿。
- 未做：真实群聊的人工观察；群聊总开关当前关闭（SORA_ONEBOT_GROUP_ENABLED=0）。
