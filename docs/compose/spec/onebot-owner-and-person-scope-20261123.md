# QQ 渠道的身份与作用域：主人、朋友、群（2026-11-23）

## 1. 缺的是什么

通过 SnowLuma / OneBot 接入 QQ 之后，Core 只区分「群」和「私聊」，不区分「谁」：

- **群里 @ 她的回合写进了主人的记忆。** 只有水群回合（`turn_origin = group-chatter`）被挡在
  `_commit_user_turn` 外面；@ 触发的回合照样写证据、断言（主语 `user`）、情绪、关系信任、
  经历、意图、兴趣、敏感话题。群友一句「我叫小明」会变成主人的名字。
- **任何人私聊她都被当成主人。** 私聊恒为 `memory_scope="private"`，称呼取桌面端昵称，
  主人的私人记忆照常注入；陌生人说的话也写进主人的台账。
- **群里认人靠群名片。** 名片一改记忆就断，两个人同名片就串。

## 2. 这一片做了什么

### 2.1 三种对象，三种作用域

| 谁在说话 | 作用域 | 写什么 | 读什么 |
|---|---|---|---|
| 主人私聊 | `private` | 全部（与从前一致） | 主人记忆 + 公开知识 |
| 别人私聊她 | `person:onebot:<QQ号>` | 只写记忆库里这个人自己的作用域 | 这个人自己的记忆 + 公开知识 |
| 群（@、唤醒词、水群） | `group:<群号>` | 只写记忆库里本群的作用域 | 本群记忆 + 公开知识 |

判定点只有一个：`sora.memory.scope.is_owner_scope(scope)`，只有 `private` 为真。

### 2.2 主人的 QQ 号

新增 `SORA_ONEBOT_OWNER_ID`（逗号分隔，唯一声明在 `provider_env.py`）。

- 留空：沿用旧行为，所有私聊都按主人处理；读数 `owner_configured = false`。
- 填了：只有名单里的号是主人；别人私聊走 `person:onebot:<QQ号>`。
- 写错（非数字）：`invalid_owner_id` 可见错误，监听不打开——不能静默退回「所有人都是主人」。
- 主动开口只发给主人：别人私聊她不会成为 `_sessions` 里的收件人。

### 2.3 不是主人的回合（`public_turn`）

`RunController` 里 `owner_turn = is_owner_scope(scope) and turn_origin != group-chatter`。
不是主人的回合：

- 不写 `interaction_evidence`、`evidence_events`、断言、情绪、关系、经历、意图、文化、兴趣、
  敏感话题；不算关系冷却、熟悉度增长、回来问候；不抢占主动候选、不撤后台许可。
- 助手回复照常写消息行（会话自己的历史），但 `complete_run(record_evidence=False)` 不写
  `assistant_turn` 证据；她用到的梗不计数。
- 不进文本窗口、不进回复停放：停放补投（`flush_deferred`）不带作用域，补投出来会被当成
  主人的私聊。迟到回复的作用域在第三刀「送达」里补。
- 提示词只跑 `audience_scope="public"` 的贡献者，不读昵称，不跑 `_build_memory_context`；
  私聊补一段「对方不是主人，主人的事不要提」。对方名字经 `_safe_display_name` 去掉换行与书名号。
- 工具只剩 `PUBLIC_TURN_TOOLS = {"read_link"}`；模型点名别的工具也不执行，回
  `tool_not_available_in_this_chat`。

### 2.4 认人用账号

网关 `_Job.speaker_id = "<channel>:<sender_id>"`（如 `onebot:12345`），经 `runs.send(speaker_id=,
speaker_name=)` 传到记忆写入与注入。记忆条目的 `subject` 是账号，`narrative` 用对方当时的名字；
`extra.speaker_id` 留账号。群里「这个人自己的记忆」按账号召回；旧条目只有名字时退回名字。

### 2.5 访问判定

`AccessEngine` 新增 `scene="person"`：只放行 audience 含本人 `person:<id>` 的条目与公开知识；
`private`、`self`、别的朋友、群一律拒绝。反方向：主人场景与群场景读不到 `person:*` 条目
（已有规则天然拒绝，测试钉住）。`memory.search` IPC 接受 `scope=person:<id>`。

## 3. 文件

| 文件 | 改动 |
|---|---|
| `core/src/sora/memory/scope.py` | `is_owner_scope` / `is_person_scope` / `is_group_scope`；`person:` 受众与 `scope_from_short`；`scene="person"` 判定 |
| `core/src/sora/memory/social.py` | 私聊朋友也登记为人物（relation=`friend`） |
| `core/src/sora/memory/providers/independent/provider.py` | 校验接受 `person:` 作用域 |
| `core/src/sora/runtime/runs.py` | `owner_turn` / `public_turn` 守卫；`speaker_id` / `speaker_name` 贯穿；工具收窄；注入按场景 |
| `core/src/sora/application/conversation.py` | `complete_run(record_evidence=)` |
| `core/src/sora/application/share_learning.py` | 只有主人私聊算 `private` 来源 |
| `core/src/sora/gateway/service.py` | `_Job.speaker_id`，非主人回合把身份交给 `runs.send` |
| `core/src/sora/gateway/config.py` | `OneBotConfig.owner_ids`、`invalid_owner_id` |
| `core/src/sora/gateway/adapters/onebot_bot.py` | `_is_owner`、`_memory_scope_for`；读数 `owner_configured`、`private_friend_turns` |
| `core/src/sora/ipc/handlers/memory.py` | `memory.search` 接受 `person:<id>` |
| `core/src/sora/provider_env.py` + 两个生成物 | `SORA_ONEBOT_OWNER_ID` |
| `shell/src/lib/gatewayErrorText.ts` | `invalid_owner_id` 中文句 |
| `tests/test_onebot_channel.py` | 主人号解析、朋友私聊单独作用域、主人私聊不变、未配置时旧行为、群 @ 不写主人台账 |
| `tests/test_memory_person_scope.py` | 访问矩阵、朋友回合写入/不写主人、朋友读不到主人、两个朋友互不可见 |

## 4. Verification

2026-11-24 在项目外的虚拟环境 `C:\sora-venv` 里执行（`UV_PROJECT_ENVIRONMENT=C:\sora-venv`）。

```
cd core
uv run python scripts/generate_provider_env.py
  -> PROVIDER_ENV_GEN_OK（写出 58 keys / 6 groups）

uv run pytest -c pytest.ini -q --tb=short -rfE <21 个门禁文件>
  -> 348 passed, 2 warnings in 165.71s
  （含 test_onebot_channel.py、test_memory_person_scope.py 及第一刀其余相关文件）

uv run pytest -c pytest.ini -q --tb=short -rfE <6 个结构门禁文件>
  -> 40 passed in 6.55s

uv run ruff check --no-cache src ../tests scripts ../scripts
  -> All checks passed!
  （项目目录 ACL 让 ruff 无法直接读文件；把同样的源码树复制到项目外运行，
    复制品与原件逐字节一致；ruff 0.16.8）

uv run python scripts/doc_claims.py
  -> DOC_CLAIMS_OK（handoff 文档：32 索引 / 73 迁移 / 60 脚本 / 111 测试文件）

uv run python scripts/verify_onebot_channel.py
  -> ONEBOT_CHANNEL_E2E_OK

uv run pytest -c pytest.ini -q --tb=short -rfE（全量）
  -> 25 failed, 5393 passed, 115 skipped, 2 warnings, 3 errors in 1699.54s
  （三刀共用同一次全量；失败均属环境问题，详见第三刀 Verification 与
   output/gates/full-latest.log）
```

真机：SnowLuma 已登录；需要在设置页填「主人的 QQ 号」后重启 Core，再分别用主人号与另一个号私聊、
在群里 @ 她，核对读数 `private_friend_turns` 与记忆页 `person:` / `group:` 作用域的条目。真机操作未做。

## 5. 限制与未做

- 群里没 @ 她的消息仍不进群会话历史；引用、@别人、表情段仍被丢弃（第二刀「群聊上下文」）。
- 不是主人的回合不停放、不进文本窗口；适配器 30 秒超时后迟到的回复仍会丢（第三刀「送达」）。
- 旧数据不迁移：此前群 @ 回合写进主人台账的断言与证据仍在，需要人工在记忆页清理。
- `person:` 作用域没有保留期策略，与 `group:` 一样永久保留，待保留策略切片决定。
- 别人私聊她的情绪、关系没有单独的状态（不写主人的，也不另建），朋友关系的「熟悉度」暂缺。
