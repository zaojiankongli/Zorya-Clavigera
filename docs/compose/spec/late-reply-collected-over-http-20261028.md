---
feature: P-315 的主张在 HTTP 层被证明——而且证明过程中我差点误报一个缺陷
status: done（含两条负对照）；同时补跑了被 verify_tree 漏掉的 vault/gateway 面
updated: 2026-10-28
---

# P-327 桥接方真的能取回那句迟到的回复了吗

## 1. 起点：一个覆盖缺口

P-315 改了 `app.py` 的启动装配、`runs.py` 的交付路径、`gateway/store.py` 的表结构，
但它只被**单元测试**覆盖。

而 `verify_tree` 的 10 道门是：

```
ruff, pytest, doc_claims, shell_lint, shell_build,
e2e_inner_space, e2e_memory, e2e_ui, e2e_life_project, e2e_appearance
```

**没有 acceptance_smoke，没有 vault，没有 gateway。** 所以这一轮先把那些面补跑一遍：

| 面 | 读数 |
|---|---|
| `acceptance_smoke.py`（真实启动、HEALTH、AUTH、BAD_AUTH、STDIO） | **`ACCEPT_SMOKE_OK`** |
| `perf_all --quick --component vault` | 4 ok / 1 known failure / 2 quick-skip；**`verify_staged_conversion_boot` 92.2 s 通过** |
| `perf_all --component gateway` | **`verify_qq_channel` 3.1 s 通过**（正是我改的 gateway 路径） |
| `perf_all --only shell-vault-privacy-e2e` | 27.4 s 通过（明文警告 → 转换 → 密文） |

**P-315 没有破坏真实启动、QQ 渠道或隐私转换。**

## 2. 但「延迟回复」这个子路径仍然只有单元测试

`verify_qq_channel` 走的是普通回合，不经过停车。而 P-315 的**产品主张**是：

> 停车被交付后，桥接方**能取回那句迟到的回复**（此前它只能一直看到 202）。

所以这一轮写了一条**走真实 HTTP 应用**的集成测试。

## 3. 差点误报：410 是我的时序错误

第一版测试在 `flush_deferred()` 之后**立刻**重发同一条消息，得到：

```
{"status":"unavailable","error":{"code":"reply_unavailable"}}   HTTP 410
```

**这看起来像一个真缺陷**（关联修好了、正文却取不到）。我没有直接写进报告，先做了对照：

```
plain send keys: [assistant_message_id, conversation_id, run_id, user_message_id]
memory_context_state.revision: 0
  msg: 616a6a8a status= complete   mem_rev= 0 content= 普通一句
  msg: 2a1589ba status= streaming  mem_rev= 0 content= (empty)
```

**关键**：`send` 返回时助手消息还是 `streaming` —— 交付只是**启动**了一个回合，不阻塞到回复
出现。而 `mem_rev = 0` 与 `memory_context_state.revision = 0` **是匹配的**，所以正文那道闸门
没问题。**410 是我取早了的读数。**

修法：交付后等到这个会话没有在飞的回合（`active_run_for(cid) is None`）再取。

**教训（本会话第 N 次）**：一个读数看起来像缺陷时，先找到能证伪它的对照，再写结论。

## 4. 最终断言（HTTP 层）

```python
parked = await client.post("/v1/messages", json=envelope())
assert parked.status_code == 202
assert "reply_text" not in parked.json()      # 停车时没有答案

await life.clear_override()                    # 她回来了
delivered = await runs.flush_deferred()
assert delivered
... 等回合落地 ...

collected = await client.post("/v1/messages", json=envelope())   # 桥接方靠重发同一条来取
assert collected.status_code == 200
assert collected.json()["status"] == "completed"
assert collected.json()["reply_text"].strip()
```

驱动的是真实的 `create_gateway_app` + 真实 `LocalChannelGateway` + 真实 `RunController`，
**并且照 `app.py` 的方式调用 `runs.attach_gateway_store(gateway.store)`**。

```
1 passed  (test_gateway.py: 57 passed 全通过)
```

## 5. 负对照一：去掉晚绑定

```
AssertionError: {"status":"pending","duplicate":true}
assert 202 == 200
FAILED ::test_a_parked_bridge_request_can_collect_the_late_reply
```

**没有晚绑定，行永远停在 `deferred` —— 永远 202**，正是 P-315 之前的病。

这条负对照还有一个额外价值：它证明**这个测试不能在生产接线缺失时假装通过**
（gateway 是在 `RunController` 之后装配的，这正是 P-315 必须晚绑的原因）。

## 6. 负对照二（顺带得到的）：不等回合落地

不加 `active_run_for` 的等待，结果就是 §3 那个 410。这一条**已经写进测试的注释里**，
因为它解释了一个未来读者会重新踩的坑。

## 7. 边界

- **只覆盖「停车 → 交付 → 取回」这一条**：没有覆盖多条延迟消息成批交付（方法接受列表，
  测试仍只放一条）。
- **没有真的从 QQ 平台收到消息再回**：`verify_qq_channel` 是模拟入站，这条测试是 HTTP 直发。
  真实凭据仍是外部条件。
- **`verify_tree` 仍然不含 vault/gateway/acceptance**：那是刻意的分工（verify_tree 是廉价的一半，
  `perf_all` 是全量）。这一轮是**手动补跑**，不是把它们并进门里；**下次改 `app.py` 我不会自动想起
  这件事——这就是缺口本身。**
- **无真机**。