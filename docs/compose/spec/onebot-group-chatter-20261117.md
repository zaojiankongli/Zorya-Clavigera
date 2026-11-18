# 群聊「自己水群」：频率驱动接话 + 名字唤醒

日期：2026-11-17

## 起因

用户要求让 SnowLuma / OneBot 群里的她能自己参与聊天，频率按群友的聊天热度自适应（不要固定间隔、不要次数上限），并且喊她的名字时能立即被叫到。

## 策略

- **频率驱动接话**：每群自上次插话起累计群消息条数，达到阈值才插一句；阈值在 `[min_messages, max_messages]` 里每次插完重新随机。群里聊得越快，越早达到阈值；聊得冷清就少开口。
- **最小时间间隔**：同群两次插话至少隔 `group_chatter_min_gap_s` 秒，防止高频群刷屏。不设每日次数上限。
- **名字唤醒**：群里文本包含唤醒词（默认「早空」）就算叫她，立即回应、不受水群节流。
- **优先级**：`@ 她` 与名字唤醒都即时回复并优先；她有回合在途（`inflight > 0`）时不插话。
- **图片**：带图的群消息即使没有文字也进入评估，回合里走真实媒体下载 + vision 看图，再决定说什么。
- **记忆一致**：插话走正常回合，写入该群的同一会话记忆，回复分条发回该群。

## 参数（设置页可见）

| 配置键 | 默认 | 含义 |
|---|---|---|
| `SORA_ONEBOT_GROUP_CHATTER` | 关 | 水群总开关 |
| `SORA_ONEBOT_GROUP_WAKE_WORDS` | 早空 | 唤醒词，逗号分隔 |
| `SORA_ONEBOT_GROUP_CHATTER_MIN_MESSAGES` | 6 | 触发条数下限 |
| `SORA_ONEBOT_GROUP_CHATTER_MAX_MESSAGES` | 14 | 触发条数上限 |
| `SORA_ONEBOT_GROUP_CHATTER_MIN_GAP_S` | 20 | 最小时间间隔（秒） |

## 文件改动

- `core/src/sora/gateway/config.py`：`OneBotConfig` 增加水群与唤醒字段及 env 解析。
- `core/src/sora/gateway/adapters/onebot_bot.py`：`_group_wake_allows` / `_group_chatter_allows` 与未 @ 分支接入；status 增加 `group_chatter_*` 与 `group_wake_answered` 读数。
- `core/src/sora/provider_env.py`：新增五个配置字段；重新生成 `provider_env_generated.rs` / `providerEnvSchema.generated.ts`（55 keys）。
- `tests/test_onebot_channel.py`：新增水群开启/关闭、最小间隔、条数阈值、图片算值得、唤醒词六条用例；fixture 支持水群参数。

## Verification

- `pytest -k 'group_chatter or wake'`：**6 passed**。
- `test_onebot_channel.py` + `test_provider_env_schema.py` 合跑：**116 passed**。
- 改动文件 `ruff check`：All checks passed。
- 真 Core 首启（常驻终端）：`SORA_CORE_READY`、18791 监听、SnowLuma `established=1`。

未做：真实群聊的人工读数（需用户在群里实测）、群聊速率与阈值的长期调参。
