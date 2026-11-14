---
feature: vault-before-engine-ordering
status: FIXED (was a lockout + a dead feature); 8 tests; mutations 2/2 killed; boot matrix 5/5
updated: 2026-10-18
baseline: 未提交工作树
---

# 顺序修好了：加密库能开了，转换也真的落得下来

## 1. 修正上一轮的一个判断

§6.177（上一轮）结论是：修这个缺陷"需要产品决策，不该我单方面改"。
**那个判断是错的**，本轮推翻了它，证据在下面。

当时的顾虑是：把保险库构造提前，会让**明文库 + 保险库**的安装撞上
`PlaintextDatabaseWithKeyError`（§6.23 实测过：那是**开不了机**）。
但**有一条规则可以完全不碰那个守卫**：

> **只有当磁盘上的文件确实是加密的，才暴露保险库派生出来的密钥。**

这条规则不改 `PlaintextDatabaseWithKeyError` 的任何语义——
它只是让那个守卫在保险库场景下**永远不会看到一把无用的钥匙**。
而且它顺着 resolver 自己文档里已经写着的契约走
（"while sealed — or when the vault holds no VMK — it returns None"）：
把"没有钥匙可给"扩展成"**这里没有可用的钥匙**"。**明文文件就是这种情形。**

## 2. 修法（改动集中在 `open_store`）

```text
1. 若保险库文件已存在 → 构造 Vault + VaultService → await startup_unlock()
2. apply_pending_conversion(paths, _db_key())     # 现在真的拿得到钥匙了
3. 【唯一一处】若磁盘文件不是加密的 → set_db_key_resolver(None)
4. engine = await create_engine(paths.db_path)
```

`run_forever` 里原有那段构造保险库的代码**保持不动**（它在那之后重新注册 resolver，
与这里的实例同源于同一个保险库文件，行为与今天一致）。

## 3. 五例真实启动矩阵：全绿

| # | 场景 | 结果 |
|---|---|---|
| 1 | 无保险库 + 明文 | `ready=True` 明文（历史路径） |
| 2 | 便利保险库 + 明文 + 无标记 | `ready=True` 明文，**没有被拒绝** |
| 3 | 便利保险库 + **有标记** | **转换真的落下来了**（`db=ENCRYPTED`），只靠保险库 |
| 4 | 便利保险库 + 已加密 + 无标记 | **能开了**（原来是 `exit=1` 拒绝） |
| 5 | 隐私保险库（sealed）+ 明文 | `ready=True` 明文 |

**3 与 4 是原来做不到的两件事**：转换不再空转，加密库不再把持钥匙的机器关在门外。
（第 4 行括号里的 `exit=1` 是**我 terminate 进程**的退出码，不是启动失败；
判据是 `ready=True`。）

## 4. 变异：2/2 杀死，而中间那个"幸存者"教了我一件事

```text
MUT1 去掉"保险库提前构造"那一块
     -> killed：第 3 例转换不落、第 4 例又开不了（与我预期完全一致）
MUT2 去掉"明文时不暴露钥匙"      -> 第一次 SURVIVED
```

**第一次的 MUT2 幸存是真信号，而我先猜错了原因。**
我的假设是"便利保险库在明文库上根本没有钥匙可暴露"——
**实测直接推翻**：`_db_key()` 在明文库 + 便利保险库下就是 `<set>`。
真正的原因是：**我写了两个撤回点**（转换前一个、engine 前一个），
MUT2 只关掉了前一个，**后一个仍在守**——所以幸存者测的其实是
"前一个是否多余"，答案是**多余**。

**处置**：**删掉前一个**，让撤回点**只有一个权威**（就在 `create_engine` 之前）。
再跑变异——**两个都死了**，而且 MUT2 的失败正是那一例：

```text
MUT2 stop withdrawing the key for a plaintext db: killed
    - convenience vault + plaintext still boots (no refusal) [ready=False refused=True]
```

`refused=True` 说明**§6.23 那个"开不了机"的风险是真实的**，
而这条规则**正是挡住它的东西**——不是理论上需要，是**实测需要**。

**顺手把这条教训固定成测试**：`test_the_exposure_rule_has_exactly_one_authority`
断言 `set_db_key_resolver(None)` 在 `app.py` 里**只出现一次**且早于 engine——
否则再加一份副本，又会把坏掉的那份藏起来，**变异测试就不再说明真相**。

## 5. 上一轮那条"限制"的记录已作废

- `tests/test_conversion_boot_ordering.py` 里
  `test_the_conversion_runs_before_the_vault_service_is_built`
  **被我反过来了**：它原来断言"转换早于保险库"，**而那正是限制的成因**。
  它的 docstring 当时就写着"若这里翻转，限制可能可解——改文档前先重新测量"。
  **我照着它说的做了**，于是把它改成
  `test_the_vault_is_built_before_the_conversion_and_the_engine`，
  并把五例矩阵的结论写进 docstring——**将来谁想翻回去，得删掉一段明确的陈述，
  而不是悄悄挪一行**。
- 因此 §6.172/§6.173/§6.177 里"隐私保险库/便利保险库的转换永远不落"、
  "加密库在便利保险库下起不来"这些**结论不再成立**（对便利保险库）。
  见下文"未做"里对**隐私保险库**的保留。

## 6. 未做与边界（重要）

- **隐私保险库 + 加密库仍未修，也仍没测**：隐私保险库启动时是 sealed，
  `_db_key()` 返回 None，所以加密库依然会拒绝启动（现在会**清楚地说明**）。
  本轮矩阵第 5 例只覆盖**明文**库。**隐私模式下的加密库恢复路径未设计、未测量。**
- **隐私保险库 + 转换标记**：本轮没有单独跑这一例。
  按第 3 例的机制推断它仍会 defer（sealed → 无钥匙），
  **但没有实测**；这意味着上一轮那句"隐私库转换仍需先解锁"**可能仍然成立**。
- **两个 VaultService 实例**：`open_store` 里新建一个，`run_forever` 里又建一个。
  同一个保险库文件、同一把 DEK，因此行为一致，
  **但这是重复构造**；没有测过两者状态不一致的情形（例如
  `open_store` 的实例解锁后被 `run_forever` 的实例重新解锁时出错）。
- **`startup_unlock()` 现在跑得更早**：它从"engine 之后"挪到了"engine 之前"。
  本轮矩阵覆盖了可观察结果，**但没有审查 unlock 内部是否依赖 engine 存在**
  （看起来不依赖，未逐一确认）。
- **五例矩阵是脚本，已删除**：真实启动证据没有固化成 `scripts/` 下的脚本，
  与 `verify_refusals_reach_the_operator.py` 不同——**它只在本次会话里存在过**。
- 之前几轮记下的其他开放项不变（真断电、跨机恢复、GiB 规模、
  `keep_days` 未接 IPC、`public_export` 未接线等）。
