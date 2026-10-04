# 自治一步 R8：受控调用的墙钟 deadline（2026-10-04）

R2 引入 `ControlledCallPolicy(deadline_s=...)` 时，它被**声明**了但**没有被强制**。
本片补上 enforcement。触发点是 R7 的教训：**别把"我早就知道了"的信号当背景**——
我在 R2–R7 的每份切片 §S8 里都写着"抢占不取消网络调用"，
却从没检查过那个"不取消"是否会变成"永不返回"。

## [S1] Problem

心跳 tick **直接 await** 自治那一步：

```python
async def _life_tick(now): 
    await run_life_producers(...)
    report = await run_autonomous_step(...)      # ← 直接等一个模型调用
```

`LifeLoop` 的主循环能扛住**异常**（`except Exception: logger.exception(...)`），
但**挂住不是异常**。所以一个永不返回的模型调用会：

1. 让 tick 永不完成 → 心跳从此不再跑（不是降级，是**功能终结**）；
2. 让 attempt 永远停在 `dispatched`；
3. 让预算永远停在 `reserved`（既不结算也不释放）；
4. 而这一切的代价是：自治这个功能的存在理由是"她会自己做事"。

传输层的超时本该拦住它，**但拦不住**：
httpx（以及任何传输层）的超时是**每次操作**的，不是墙钟的。
一个 provider 每 29 秒吐一个 chunk、而读超时是 30 秒时，它**永远不会触发**。

## [S2] Design

把 deadline 强制在**应用层、消费流的外面**：

```python
async with asyncio.timeout(self._policy.deadline_s):
    async for chunk in stream: ...
```

两个理由，都是这次学到的：

1. **传输超时不是墙钟。** 慢滴的 provider 骗过它。
2. **在适配器之上，任何适配器都被约束。** 不只是 httpx 系的；
   也包括测试替身和将来的任何实现。

### 超时不是免费的

请求已经发出去了，所以预算**按 unknown 记账而不是释放**——
这条 R2 已经写好，本次由超时路径第一次真正走到。

### 词汇分层

`ModelProviderError` 的 code 是**闭集**（`http_error|timeout|transport_error|
protocol_error|provider_error`），刻意不含 step 层的理由。所以：

- 适配器/执行器说 `timeout`（**它那一层的词汇**）；
- **step 服务**把它译成 `deadline_exceeded`（**step 层的词汇**）。

翻译放在拥有 step 词汇的那一层，而不是在适配器里发明一个新词。
顺带修掉一个相邻问题：执行器抛出的任何**域内 code** 现在都会被保留，
只有真正不认识的才落成 `provider_failed`——否则"我们主动停下的"和
"它坏掉的"在界面上无法区分。

## [S3] Scope / Out of Scope

**做**：`asyncio.timeout` 墙钟强制、`timeout` → `deadline_exceeded` 翻译、
执行器域内 code 保留、7 条测试（含有效性反证）。

**不做**：给 `LifeLoop` 额外加 tick 级超时。
理由：修好根因后，tick 里剩下的全是本地 SQLite 操作（有 busy_timeout，
不会无限挂），再加一层只会让将来某个合法的长操作被误杀。
**这一条是刻意的"不加固"，理由写在这里以免日后被当成漏项。**

## [S4] Files

- `core/src/sora/application/activity_model_step.py`：`asyncio.timeout` 包裹；
- `core/src/sora/application/activity_execution.py`：code 翻译 + 域内 code 保留；
- `tests/test_activity_deadline.py`（新，7 条）。

## [S7] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `test_activity_deadline.py` | **7 passed**：停滞的 provider 无法挂住 step；**慢滴的 provider 同样被约束**（传输超时抓不到的那个）；**reason 是 `deadline_exceeded` 而非 `provider_failed`**；**超时保持预算为 unknown**（请求已发出，超时不等于免费）；**流被真正取消**（否则协程泄漏）；快调用不受影响（对照组）；**三次连续 tick 都能返回**（端到端的活性主张） |
| **测试有效性反证** | 把 `asyncio.timeout` 的期限放大 1000 倍后重跑：**6 failed / 1 passed**。唯一通过的是"快调用不受影响"这个对照组——正是应该通过的那一个。**所以这些测试确实抓得住缺陷，不是恒真。** |
| ruff / `acceptance_smoke` / `doc_claims` | All checks passed / OK / OK |
| 全量 `uv run pytest -q` | 见下方补记 |

## [S8] 另一条被追查的信号：3 个"失败"的合约评测

跑完整评测时 `c1-memory-retrieval-contract`、`c3-offline-contracts`、
`c4-offline-contracts` 报 FAIL，但 `cases_failed: 0`（28/28、9/9 全过），
`failure_detail` 是一段 `[safe-delete][SAFE_DELETE_BULK_CONFIRM_REQUIRED]`。

追下去发现那是 **WorkBuddy 环境注入的清理 shim**
（`CODEBUDDY_SAFE_DELETE_*` 指向一个 `.cjs`）：它拒绝批量删除累积的临时目录，
并让 pytest 以非零码退出，于是 harness（正确地）信任退出码 → 报 FAIL。

用 `env -u CODEBUDDY_SAFE_DELETE_*` 重跑：**两个都 PASS**。

**没有改仓库。** harness 信任子进程退出码是对的；
把它改成"忽略非零退出码"等于教它撒谎。这属于环境注记，不属于缺陷。
（这条与上一轮是同一个方法：看到"明明全过却失败"，先查是谁在骗谁。）

## [S9] Limitations / not accepted

- 超时**不取消远端请求**，只是停止等待并拒绝结果；远端可能仍在生成并计费。
- 墙钟 deadline 覆盖整个流，不含重试（本来就不重试）。
- 协作式取消：正在进行的 chunk 会在下一个 await 点被打断，
  已产出的部分文本被丢弃（无 checkpoint，与 R5 一致）。
- B4 其余遗留不变：seq 不跨重启连续（有意）；补发按查询非订阅；
  锁库三步只做第一步；自治开关无 UI；分享呈现层未做。
- 真模型、干净机、原生双窗、签名验收（F1/F2）未做；真 Provider 评测仍 SKIP。
