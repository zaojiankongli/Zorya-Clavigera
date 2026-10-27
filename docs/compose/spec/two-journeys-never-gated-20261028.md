---
feature: 两条旅程从来没进过门；以及「隐私库不加密」其实早就有用户出路
status: done
updated: 2026-10-28
---

# P-305 我一直在说「等你决定」，而界面上早就给了用户选择

## 1. 这一轮先纠正一个我自己的错误判断

连续几轮我都在报告：

> **设置隐私库的那一刻，是否应该立即开始加密数据库？**……这个决定不做，那条缺陷就只能一直挂着。

这一轮去读 `VaultPanel.vue`，发现**这个说法是错的**。界面上早就做了三件事：

```html
<div v-if="status.db_encrypted === false" data-testid="vault-db-plaintext">
  <span>数据库</span>
  <span class="vault-db-warning">未加密（明文文件）</span>
</div>
<p v-if="status.db_encrypted === false" role="note">
  保险库已解锁，但数据本身仍以明文存放在磁盘上，因此锁定保险库不会使这段数据不可读。
</p>
<div v-if="status.db_encrypted === false" class="vault-convert">   <!-- 转换按钮 -->
```

**它如实说出缺陷、说清后果、并且把「修」的按钮放在了同一屏**（`vault.stage_conversion`；
重启后落地）。`conversion_supported` 与 `conversion_needs_unlock` 是分开报的两件事，
注释还解释了为什么不能合并：一个回答「能不能落」，一个回答「下次启动要付什么代价」。

**所以「隐私库不加密」不是悬而未决的缺陷，而是已经在界面上给了用户出路的状态。**
我前几轮把它当成需要产品拍板的阻塞项，是**读代码不够**导致误判。

## 2. 端到端验证那条出路真的能走通

读代码只能说明「有按钮」。跑旅程才能说明「点了真的有效」：

```
$ uv run python scripts/e2e_vault_privacy.py
   PASS  the conversion block is gone once the database is encrypted
   PASS  the database stays plaintext while the request defers — 数据库 未加密（明文文件）
   PASS  a legacy deferral is not ALSO reported as a failure — failed=0 deferred=1
   VAULT_PRIVACY_E2E_OK
$ uv run python scripts/perf_all.py --only shell-vault-privacy-e2e
[  ok  ] e2e_vault_privacy.py ... (33.2s)
```

**明文警告 → 点转换 → 重启 → 密文 → 转换块消失**，这条链是通的。

## 3. 然后发现了真正的缺口：这两条旅程从来没进过门

`performance.py` 的注册表里，shell 组件那条断言上方的注释写着：

> **Every browser journey and the Rust crate are members now**, so the component list
> is pinned, not remembered.

**这句话是假的。** 实测 14 条 `e2e_*.py` 旅程里，**12 条进门、2 条没进**：

| 旅程 | 状态 |
|---|---|
| `e2e_goal.py` | **未注册** |
| `e2e_vault_privacy.py` | **未注册**——而它是「明文警告 → 转换 → 密文」唯一端到端证明 |
| 其余 12 条 | 已注册 |

这意味着：**任何人改坏目标卡片，或改坏隐私面板那段警告与转换入口，没有任何机器门会发现。**

而这两条恰好都护着「用户能不能看懂并处理自己的数据状态」——最不该只靠人记得跑的东西。

## 4. 注册进门

```
PerformanceSpec("shell-goal-e2e",         "e2e_goal.py", ...)
PerformanceSpec("shell-vault-privacy-e2e", "e2e_vault_privacy.py", ... timeout_s=900)
```

实测耗时 **11.1s** 与 **33.2s**，都进 `--quick`。注册后：

```
$ uv run python scripts/perf_all.py --only shell-goal-e2e
[  ok  ] e2e_goal.py  ...  (11.1s)   PERF_ALL_OK
$ uv run python scripts/perf_all.py --only shell-vault-privacy-e2e
[  ok  ] e2e_vault_privacy.py  ...  (33.2s)   PERF_ALL_OK
```

成员数 42→**44**；`test_performance_catalog.py` 的三处列表（总数、shell、vault）同步更新，
18 passed。

## 5. 这一片真正的方法教训

**判定「哪些旅程没进门」，唯一可靠的做法是拿注册表的 `script=` 字段与实际
`core/scripts/e2e_*.py` 对撞**，而不是读注释、也不是读旅程文件。

上一片（P-304）我两次用文本 grep 判断覆盖面，两次都错。这一次用结构化对撞（注册表字段 vs
文件系统），一次就对——而且立刻抓出**一条写着「全部都是成员」的注释本身是假的**。

## 6. 边界

- **没有修「隐私库设密码后不自动加密」**：界面上已有用户自主入口，是否还要自动做是产品决定；
  但这一片纠正了「它没有出路」这个错误前提。
- **只补了两条旅程**：`probe_*`、`*_drill.py` 仍有一批没进门（P-296~P-298 处理了 3 个，
  其余未逐个判断）。
- **「进门」不等于「覆盖充分」**：旅程在门里，只说明它会被跑；它的断言够不够，是另一件事。
- **`--quick` 又慢 44.3s**。
- **无真机**：全部 headless Chromium + 真 Core。