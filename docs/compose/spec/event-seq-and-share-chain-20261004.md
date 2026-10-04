# B4 R7：广播 seq、缺口检测与分享链验证（2026-10-04）

两件事，都是我上一轮遗留清单里的：

1. **把 `Envelope.seq` 真正接上**（协议里存在，全项目无人写入）。
2. **验证 B4.7 的分享链是通的** —— 不是再写一层，而是把三段跑通给证据。

---

## 第一部分：seq 与缺口检测

### 问题

`seq` 字段在协议里躺着，每个事件的取值都是 **0**。
客户端因此**无法察觉自己漏了什么**——重连只能"重连然后祈祷"。

### 决定一：计数放在唯一的漏斗里，不放 40 个调用点

全项目有 40 处 `emit(...)` 调用。逐个加计数 = 迟早有人忘记加。
所以计数放在 `CoreContext.emit()`——所有广播必经的那一处。

```python
self._event_seq += 1
seq = self._event_seq
for emit in list(self._emitters):
    await emit(type_, payload, seq)
```

`EmitFn` 签名随之从 `(str, dict)` 变为 `(str, dict, int)`。
注册点只有一处（WS 的 `_push`），改动面因此是 2 而不是 42。

### 决定二：seq 是事件的属性，不是接收者的属性

**不是 per-connection。** 两个窗口看到同一个事件必须拿到同一个数字，
否则"谁落后了"这个问题无法回答——而多窗一致性（M1）要的正是这个。

### 决定三：没有监听者也推进

只在有人看着时才推进，等于**同一个事件在不同时间得到不同数字**
（取决于你恰好什么时候连着）。计数描述的是"这个进程发出了什么"，
不是"谁收到了"。

### 决定四：seq 落在 Envelope 上，不在 payload 里

payload 里再放一份就是两个可能不一致的副本。
`make_conversation_event(...)` 之后 `event.seq = seq`，
payload 保持干净（有测试专门断言 `payload` 里没有 `seq`）。

### 决定五：`boot_id` + `event_seq` 告诉你"重启"还是"落后"

进程内计数器重启会归零。客户端拿着"我上次看到 40"重连，
若新进程说"我现在到 3"，正确结论是**"Core 重启了，全部重查"**，
不是"我落后 40 个事件，补上"——后者要问的那些事件已经不存在了。

`hello.ack` 因此多了两个字段，`auth` 握手复用同一个 ack，所以窗口
连上来就知道自己面对的是哪种情况。

### 与补发的关系

**seq 是检测，watermark 是恢复。** 两者不能互相换算：
seq 数的是所有广播，`project.step.list` 只返回 step 这一类事件。
所以有缺口就调补发，没有缺口（boot_id 相同且 seq 连续）就不用调。
这条写进了 `list_recent()` 的 docstring，而不是只写在切片文档里。

---

## 第二部分：分享链的验证（B4.7）

Core 侧的 C4 门本来就有（`initiative.arbitrate` / `list` / `decide`），
所以这一片**没有新功能**——它证明的是三段各自都对、串起来也对。
这种"每段都对但链断了"的失效，单测任何一段都看不见。

跑通的链：自治完成一步 → 变成 `proposed` 候选 → shell `initiative.list` 看得到
→ `initiative.arbitrate` 给决定（既能给准也能否决）。

被钉住的性质仍是 B4.7 那句：**创建候选 ≠ 呈现给用户。**
全程没有任何东西自己弹出来；用户是因为自己问才知道她做了事。

## [S3] Scope / Out of Scope

**做**：`CoreContext` 计数器 + `boot_id`、`EmitFn` 签名、`hello.ack` 两字段、
`_push` 盖 seq、11 条 seq 测试 + 2 条分享链测试。

**不做**：seq 的持久化（跨重启靠 boot_id 判定"重查"，不做跨进程连续）；
按订阅的补发（仍是按查询）；UI 侧分页消费。

## [S4] Files

- `core/src/sora/ipc/server.py`：计数器、`boot_id`、`EmitFn`、两处
  `make_hello_ack`、`_push` 盖 seq；
- `core/src/sora/protocol/messages.py`：`HelloAckPayload` 两字段、
  `make_hello_ack` 参数；
- `core/src/sora/application/activity_execution.py`：`list_recent` docstring
  写清"检测 vs 恢复"；
- `tests/test_event_seq.py`（新，11 条）、`tests/test_share_decision_chain.py`（新，2 条）、
  `tests/test_gateway.py`、`tests/test_m1_tools.py`（适配 3 参签名）；
- `packages/protocol/*`：已重生成。

## [S7] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `test_event_seq.py` | **11 passed**：seq **从 1 开始**（0 正是修复前的值）；**无监听者也推进**；**两个窗口对同一事件拿到同一个 seq**；**漏掉的窗口能看见缺口**（重连时 ack 说 3，下一个事件是 4）；**seq 在 Envelope 上且 payload 里没有第二份**；hello 带 boot_id + 位置；**两个 Core 的 boot_id 与计数都不同**；**重启后能判定"重查"而非"落后 40 个"**；`hello` 命令也带同样两字段；**命令回复不推进广播计数**（否则两个窗口会看到假缺口）；检测+恢复合成一个完整流程 |
| `test_share_decision_chain.py` | **2 passed**：自治完成 → `initiative.list` 看得到 `autonomy_step_completed`（带 artifact_id、状态 `proposed`）→ `initiative.arbitrate` 给出 allowed；**C4 否决时产物仍在、候选仍在**，只是没说出来 |
| 大范围回归（B4 八组 + m1_tools/gateway/vault/对话/同意门） | **194 passed** |
| `acceptance_smoke.py` / `doc_claims.py` / `eval_shared_project_lifecycle.py` / `ruff` | OK / OK / 13/13 / 全绿 |
| 全量 `uv run pytest -q` | **1639 tests / 3 failed / 12 skipped**（junit 精确统计）。3 条失败仍是既有的 C1 评测问题（`expected 15 cases, parsed 8`） |

### 一个被测试数据出卖的性质

分享链测试第一版用 `BASE = 21:00 UTC` 造数据，被**正确地**以 `quiet_hours` 拒绝——
因为仲裁的免打扰时段是按**本地**墙钟算的，而本机是 UTC+8，21:00 UTC 是**次日 05:00**，
正落在默认的 23:00–07:00 里。

代码没问题，是我的时间戳选错了。已改成 06:00 UTC（= 本地 14:00），
并在测试里写明这个坑：**免打扰是本地时间，UTC 形状的测试数据会静默落进安静时段**。

## [S8] Limitations / not accepted

- **seq 不跨重启连续。** 这是有意的：`boot_id` 让客户端能区分"重启"与"落后"，
  代价是重启后要全量重查。要做成跨进程连续就得引入持久化序列，
  那是另一个权衡（换来一个 SQLite 单调列，代价是每次事件都要写库）。
- **补发仍是按查询**（可带 `project_id` 收窄），没有服务端订阅。
- **冷启动无 watermark 时返回最旧一页**，想要最近的得翻到最后一页。
- 抢占不取消网络请求；锁库三步只做第一步；自治开关与预算无 UI；
  被抢占的生成结果全丢（无 checkpoint）。
- 分享只到"被 C4 仲裁"，**呈现层（UI 消费 `initiative.state`）未做**。
- 真模型、干净机、原生双窗、签名照旧未验收。C1 评测的
  `expected 15 cases, parsed 8` 仍是接手前既有问题。
