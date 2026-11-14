---
feature: qq-channel
status: 渠道端到端打通（本地替身）+ 真实渠道的开启步骤已成文；真实 QQ 收发仍需真人凭据
updated: 2026-07-20
baseline: HEAD d4346cd + 本片改动
sources: core/scripts/verify_qq_channel.py（新）；core/src/sora/gateway/adapters/qq_bot.py；tests/qq_fake_server.py
---

# QQ 渠道：把「能通」这件事测出来，并把真人开启步骤写下来

## 1. 这条渠道的方向（先说清楚，因为容易搞反）

QQ 官方机器人是**出站**的：**QQ 把事件推到我们的 WebSocket 上，我们用 REST 把回复发回去**。
所以它跟桌面那条 loopback 入口是反的：不是「我们监听一个端口等 QQ 来敲门」，而是「我们主动连 QQ 的网关」。

这带来一个后果，也是本片要补的洞：

- 适配器本身测得很厚（`tests/test_qq_adapter.py` 约 1300 行，`tests/qq_fake_server.py` 是一个
  完整的假 QQ 服务：token 主机、业务主机、WS 事件、REST 收件都分开，**连「token 打错主机」
  这种历史 bug 都有专门的哨兵路由**）；
- 但那些用例**都只驱动适配器本身**。「适配器 → 网关 → 认领 → 对话轮 → 回复 → REST」这一整条
  链路，**从来没有被一个真 Core 走过**。适配器自己的 docstring 就写着：
  「**真实 QQ 号收发仍未验收：全部用例只打本地假服务**」。

## 2. 这一片补的就是那条链路

新脚本 `core/scripts/verify_qq_channel.py`（已进 `perf_all`，成员 id `qq-channel`，component `gateway`）：

1. 起一个**本地替身**（复用 `tests/qq_fake_server.py`，所以不需要真凭据，也绝不连真 QQ）；
2. 起一个**真 Core**（`python -m sora`），把 `SORA_QQ_APP_ID/SECRET`、`SORA_QQ_API_BASE`、
   `SORA_QQ_TOKEN_BASE_URL`、`SORA_QQ_ALLOWED_SENDERS` 指向替身；
3. 等适配器连上来并完成 Identify（token 往返是真的 HTTP，intents = 33554432 = 1<<25）；
4. 从一个**被允许的 openid** 推一条 C2C 私聊事件（内容「在吗？」）；
5. Core 回答，回复经 REST 回到**同一个 openid**（kind=c2c、msg_type=0、有内容），并检查
   token 没有被打到业务主机、业务流量没有打到 token 主机（那正是历史 bug 的形状）。

实测（2026-07-20）：`[drill] connected; identify intents=33554432`、
`[drill] replied kind=c2c target=openid-drill-sender-0001 chars=61 msg_type=0`，
`perf_all --only qq-channel` → **ok 2.8s / PERF_ALL_OK**。

## 3. 真人怎么把真 QQ 打开（这是「走通」剩下的那一半）

产品侧其实**已经齐了**，缺的是这一步操作说明：

| 步骤 | 在哪里 | 说明 |
| --- | --- | --- |
| 1 | QQ 开放平台 | 注册机器人，拿到 **AppID** 与 **AppSecret**（不是 QQ 号密码） |
| 2 | 早空 Sora → 设置 → 模型与声音 → QQ 官方机器人 | 填入 AppID / AppSecret（密钥由 DPAPI 本机加密后写入磁盘，不进注册表、不进日志） |
| 3 | 同上 | 打开**配对窗口**（`SORA_QQ_PAIRING=1`）：此时陌生人消息**不会**进入她、也不会写进记忆，只把对方 openid 记下来 |
| 4 | 用**你自己的 QQ** 给机器人发一条私聊 | 这一步是必须的：你的 openid 只有收到消息才会被知道 |
| 5 | 早空 Sora → 设置 → 渠道 → QQ 身份配对 | 看到自己那个 openid，点「采纳」→ 写入允许名单并**关掉配对窗口**（这一步会重启 Core，因为允许名单只在启动时读一次） |
| 6 | 早空 Sora → 设置 → 渠道 | QQ 那一行应显示「已连接 · 已收 N 条 · 已回 M 条」 |

配对窗口的意义要说清楚：**没有它，第一条私聊永远进不来**（严格规则要求先有允许名单，
而你的 openid 只能从第一条消息里学到）；**有了它，未知的人进不来**（只进候选列表，
等你点确认）。这是「第一封信」与「陌生人」之间唯一的调和方式。

## 4. 还没被证明的（诚实边界）

- **真实 QQ 收发仍未验收**：需要真凭据、真网络、真机器人。替身只证明我们的那一侧是通的。
- 官方**被动回复窗口**有次数上限（单聊 4 次 / 群聊 5 次）——适配器按「同一 msg_id + 递增
  msg_seq」补发，但真实平台是否照单全收要等真机。
- 群聊路径（`GROUP_AT_MESSAGE_CREATE`）在替身里也有事件构造器，但本片只走了单聊这一条。
- 「用真实 QQ 号」这一项在路线图 §11.10 的发布验收里仍然是开放项。

## 5. Verification

```text
uv run python scripts/verify_qq_channel.py      # QQ_CHANNEL_E2E_OK
uv run python scripts/perf_all.py --only qq-channel   # ok 2.8s / PERF_ALL_OK
uv run pytest -q -o asyncio_mode=auto ../tests/test_performance_catalog.py  # 34 个成员 + gateway 组件
```

全量 pytest 读数见 `progress-consolidation-20261019.md` §1.6。
