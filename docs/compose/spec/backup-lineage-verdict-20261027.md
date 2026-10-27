---
feature: 备份的血缘判定：恢复前最后一个问题「这是不是我这条分支」
status: done
updated: 2026-10-27
---

# P-294 备份的血缘判定

## 1. 起点是上一片自己写的边界

P-293 的边界里有一句：

> **不显示 lineage 差异** ✗（`open_backup_read_only` 也返回 `lineage` 但没渲染 ✓——
> 恢复前「这个备份是不是另一条分支的」是有用的问题 ✓，这一片没答 ✓）。

这一片把那句划掉。

## 2. 恢复前，用户其实有三个问题

| 问题 | 谁回答 | 之前 |
|---|---|---|
| 它完整吗？ | `backup.verify` 哈希 | 有（「校验：ok=true」） |
| 里面有什么？ | `backup.inspect` 的 counts | **没有**（P-293 补上） |
| **是不是我这条分支？** | `lineage` 身份对比 | **没有**（本片补上） |

前两个是「这份数据本身」，第三个是「它和我的关系」。恢复一份**别的分支**的备份，
不是恢复，是把两段历史焊在一起——而界面上此前对此一个字都没有。

## 3. 不重新发明规则

Core 早就定义了判定（`continuity/lineage.py:119` 的 `compare_states`）：

```
lineage_id 不同        -> unrelated
branch_id 不同         -> potential_fork（同 lineage 不同分支）
writer_epoch 不同      -> potential_fork（同分支不同世代）
state_digest 不同      -> potential_fork（同分支不同内容）
都相同                 -> identical
```

壳侧只做**身份那三层**（lineage → branch → epoch），**不在界面重算 state_digest**：
那是 Core 的性质，复制到前台就是第二处真相。四种回答：

- 「**就是这条分支**——lineage 与分支都对得上，epoch 也一致」
- 「**另一条分支**——同 lineage、不同分支：恢复会让两条分支的历史混在一起」
- 「**别的实例**——这个备份来自另一条 lineage，恢复等于把别人的历史搬进来」
- 「**同分支、不同 epoch**——同一分支但写入世代不同，恢复前确认它是你要的那份」

后三种用错误色（它们真的该让人停下来）；第一种用灰字。

## 4. 一个自己撞上的坑

第一版渲染不出来。原因不是判定写错，而是 **`lineage` 还没读**——壳只在「读取身份」
按钮被点过之后才有当前身份，于是 `backupRelation()` 返回 `null`，整行不渲染，
e2e 等 20 秒超时。

修法不是在 e2e 里先点一次「读取身份」（那是让测试绕开缺陷），而是让 `inspectBackup`
**自己**先确保有当前身份：

```
if (!lineage.value) await loadLineage();
```

**理由**：用户点「看看里面有什么」，要的就是这一整段；摘要悄悄少掉一行
「你问的那件事」，和一条什么都没量到的断言是同一种形状。

## Verification（实跑）

| 命令 | 读数 |
|---|---|
| `scripts/shell_lint.py` | `SHELL_LINT_OK` |
| `scripts/shell_build.py` | `SHELL_BUILD_OK` |
| `e2e_ui.py`（第一版） | **红**：`waiting for getByTestId('backup-relation') to be visible` 超时 20s |
| `e2e_ui.py`（最终） | `SHELL_UI_E2E_OK`，新增 `PASS settings: backup inspect says whose branch it is` |
| 渲染读数 | `血缘：就是这条分支——lineage 与分支都对得上，epoch 也一致` |
| `verify_tree.py` | 见账本行 |

## 5. 边界（这一片**没有**做到的）

- **只测到了「相同」这一种**：e2e 造的是本实例刚建的备份，所以只验证了 identical。
  另外三种（另一条分支 / 别的实例 / 不同 epoch）**有代码无实测**——要造它们得改 `app_meta`
  或拿两个实例，本片没做。**这是这一片最大的空缺**：三种「该让人停下来」的路径
  没有一条被真实触发过。
- **不比较 state_digest**：界面因此不会说「同分支但内容不同」。这是有意的（不复制
  Core 的性质），但也意味着**内容差异靠用户自己从 counts 看出来**。
- **不阻止恢复**：判定只是显示，用户仍可恢复别的分支的备份。是否该硬拦是产品决策。
- **不覆盖 `fork.detect` 的更强判定**：那条命令还在 `NO_UI_MAINTENANCE` 里，它做的事
  比这里多（读备份库算 digest），本片没接。