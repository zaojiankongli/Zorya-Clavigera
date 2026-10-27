---
feature: 备份里到底有什么：一个 Core 早就实现、壳从未调用过的能力
status: done
updated: 2026-10-27
---

# P-293 「看看里面有什么」——把 backup.inspect 接到界面上

## 1. 它是怎么被找到的

上一片（P-292）核完路线图抽样后，我换了个问法：**不是「文档说没做什么」，而是
「Core 实现了什么、壳从没调用过什么」。**

做法是静态对撞：把 `protocol/messages.py` 里的 251 个命令字面量，分别去
`core/src/sora/ipc/handlers/` 与 `shell/src/` 里搜。Core 有、壳里一个字面量都没有的，
筛出 **56 个**。

这 56 个里大部分是**她自己的内在状态**（`needs.get` / `energy.get` / `mood.get` /
`agenda.view` / `presence.status`…），不接到界面上可能是刻意的产品选择，我不动它们。

但其中有一个不属于这一类：**`backup.inspect`**。

## 2. 缺陷的形状

`ipc/handlers/continuity.py:273` 有完整实现，`store/backup.py:905` 的
`open_backup_read_only` 用**只读 URI** 打开备份库，回报 `counts`（messages / events /
episodes / assertions）、`migrations`、`lineage`、`hash_ok`。docstring 自己写着
「returns counts and lineage identity for **review UIs**」——**review UI 从来没被写出来**。

于是界面上是这样：用户能创建备份 ✓、能**校验哈希** ✓（「校验：ok=true」）、能恢复 ✓，
**但没有任何地方能回答「里面有什么」**。

`校验` 回答的是「它完整吗」；用户恢复前真正问的是「**我会拿回什么**」。
这是两件事，工程上一件做了，产品上另一件没做。

## 3. 这一片做了什么

- `SettingsPanel.vue`：每行备份加「**看看里面有什么**」按钮（`data-testid="backup-inspect"`）；
- 结果渲染成**句子**而不是字段堆：

      「20261027T125059Z 里现在有：消息 3 条、事件 0 条、片段 0 个、记忆 1 条；
        迁移版本 61 步。哈希与清单一致；读的是只读副本，没有改动任何数据。」

- 哈希对不上时**说人话**：「这个备份的哈希对不上清单——先别恢复，它可能已经损坏」；
- 读不出时不再假装：「读不出这个备份：backup unreadable: …」。

## 4. 两个只有看渲染才发现的缺陷

写完 e2e 全绿，我去看截图，发现两处：

| # | 看到的 | 根因 |
|---|---|---|
| 1 | `20261027T124 里现在有：…` | 我把 id 截到 12 字符，**正好切在时间戳中间**，读起来像一个坏掉的标识符；而上方那一行印着完整的 `20261027T124839Z` |
| 2 | `片段 0 个` 写成了 `片断` | 仓库既有译法是「片段」（`ProjectPanel.vue:355`），我凭空造了同义词 |

两处都已修，并**各加了一条断言**：summary 里必须包含**完整的** id；出现「片断」即判红。

第 1 条值得记：**e2e 全绿，但界面是错的**。断言量的是「有没有数字、有没有那句话」，
而「这个标识符看起来像坏的」只有眼睛能判。

## Verification（实跑）

| 命令 | 读数 |
|---|---|
| `scripts/shell_lint.py` | `SHELL_LINT_OK` |
| `scripts/shell_build.py` | `SHELL_BUILD_OK`，22 bundle |
| `e2e_ui.py` | `SHELL_UI_E2E_OK`；新增一步 `PASS settings: backup inspect shows what is inside` |
| 渲染读数（修前 / 修后） | `20261027T124 里…片断 0 个` → `20261027T125059Z 里…片段 0 个` |
| `verify_tree.py` | 见账本行 |

## 5. 边界（这一片**没有**做到的）

- **只接了这一个命令**。另外 55 个 Core-only 命令**没有逐个判断**是「产品刻意不做」
  还是「同样是漏接」——这是一个**已知的、未清的清单**，我只证明了 `backup.inspect` 属于后者。
- **没有备份列表之外的入口**：inspect 只能从已有备份行点，不能输入一个 id 去查。
- **不显示 lineine 差异**：`open_backup_read_only` 也返回 `lineage`，我没有渲染它——
  恢复前「这个备份是不是另一条分支的」是有用的问题，这一片没答。
- **不显示比当前新还是旧**：那需要和活库对比，inspect 只读备份本身。
- **只测了「刚建的备份」**：3 条消息的库。大库的响应时间、以及旧 schema 备份的
  错误路径（`backup unreadable`）没有真实样本。
- **无真机目视**：截图是 headless Chromium。

## 6. 两道既有的护栏检查拦住我（这是这一片最有价值的部分）

接完按钮、lint 与 build 全绿、ui e2e 也全绿之后，跑整棵树：

    VERIFY_TREE_FAIL pytest
    2 failed, 3966 passed, 9 skipped

| 失败的保护检查 | 它报告什么 | 为什么这是好事 |
|---|---|---|
| `test_command_surface_inventory.py::test_every_command_is_either_reachable_or_classified` | `these have a surface AND are classified as no-UI/gap -- the entry is stale: ['backup.inspect']` | 仓库早有一张「每条命令的归宿」表，`backup.inspect` 被归在 `NO_UI_MAINTENANCE`。我把它接上了界面，那张表就过期了。 |
| `test_shell_testid_inventory.py::test_the_document_quotes_these_numbers` | `assert '钩子总数：289 条' in doc` | 我加了两个 `data-testid`，文档里的 287 就对不上了。 |

**最容易做的错事**是把 `backup.inspect` 挪进 `USER_FACING_GAP`（「用户能力、今天点不到」），
让测试变绿——但那是在**为绿灯改别人的账**。正确做法是承认它从来不该在那个桶里：
`NO_UI_MAINTENANCE` 的定义是「运维/CLI/诊断，本来就不该有界面」，而
`backup.inspect` 是**读用户自己的数据**，和一直有按钮的 `backup.verify` 是同一个形状。

所以改的是分类（把条目移出该桶）并把理由写进测试文件的注释，不是把断言放松。
两个数字跟着真实值走：壳引用 137→**138**、没有界面 41→**40**、
钩子总数 287→**289**、被旅程引用 198→**200**、待覆盖不变。

**如果只看 e2e**，这一片会停在「按钮能点、数字能读」，而仓库的账继续错着。
护栏的价值就在这里：它不让我用一个新的绿灯去盖住一条旧账。
