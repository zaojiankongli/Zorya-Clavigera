---
feature: forget-completeness-vs-object-bytes
status: investigated; defect confirmed, fix intentionally NOT shipped (§5)
updated: 2026-10-17
baseline: 未提交工作树
---

# 「全域删除完成」这句话，盖不住磁盘上的那几百 KB

## 1. 起因：把机械扫描对准"有方法、没入口"

第 15–18 轮的问法是逐个文件问"这个方法有没有人来调"。本轮把它做成**机械扫描**：
对所有 application／store／cognition 的公开方法，找出"src 里没有任何调用者、
但有测试"的那些（第 15–18 轮的判据），再按测试调用点排序——
测试越多、越像"被认真实现过的能力"，却没人接。

137 个候选里绝大多数是**假阳性**（registry 的 `from_*`、端口的 `contains`、
`ctx.<attr>.<method>` 这种文本 grep 跟不到的路径）。但有三个连着同一个洞：

| 方法 | 生产调用者 | 作用 |
|---|---|---|
| `LocalObjectStore.delete_reference` | **0** | 软删一条引用 |
| `LocalObjectStore.try_collect_garbage` | **0** | 回收无引用的字节 |
| `Vault.rekey_password` | **0** | 改保险库密码 |

`try_collect_garbage` 是最扎眼的：**它是"回收"这件事的全套实现**
（连内容寻址去重都处理了，见 §3），而**没有任何东西调用它**。

## 2. 追链路：字节只进不出

顺着唯一写入点往上追：

```text
runs.py:537  _utterance_assets.store(base64 语音)
  -> app.py:113 AppObjectStore.store()          <- 唯一调用者
     -> LocalObjectStore.put_bytes()            <- 写入 + INSERT asset_references
```

而 `asset_references` 全仓**只被 INSERT 过一处**（`objects.py:167`），
`DELETE`／`UPDATE ... deleted_at` 只出现在 `delete_reference` 里——**没人调**。

实测（真库 + 真保险库）写一个对象：

```text
stored object: asset_id=95823131-... key=sha256e:0734ecc4...
asset_references: [('95823131-...', 'message', 'utterance', None)]   <- deleted_at = NULL
assets          : [('95823131-...', 'sha256e:0734ecc4...', 'active')]
```

**语音字节进了磁盘，此后没有任何路径能让它离开。**

## 3. 这不是"忘了实现"，而是"实现了但没接上"

必须说清楚，否则会低估它：`try_collect_garbage`（`objects.py:236`）**写得很完整**——
它筛"active 且没有任何存活引用"的资产，并且**正确保留内容寻址下被兄弟资产共享的字节**
（第 257–277 行）。`delete_reference` 也带 `deleted_at IS NULL` 的条件更新。

**该有的零件都在，缺的只是接线。** 这类缺陷比"没写"更值得修，
因为它证明设计时是想过的、只是最后一段路没人走完。

## 4. 真正的严重性：一句被写进代码的承诺，盖不住 `asset`

`sources.py` 有一套"**fail-closed completeness**"检查：

```python
KNOWN_UNCOVERED_PROPAGATION: dict[str, str] = {}
# Owners known NOT to propagate today. Entries here are the auditable
# "未接入" list the roadmap requires before anyone may claim 全域删除完成.
# Empty since entity closed (2026-10-09): every commit owner now has a rule,
# a stateless declaration, or a source-column closure path.
```

实测这份"完备"的覆盖集是：

```text
covered owners: ['care','culture','emotion','episode','inner','intention',
                 'memory','relationship','world']
known-uncovered : {}          <- 空
table kinds     : ['assertion','episode','evidence','initiative','project_artifact',
                   'project_contribution','project_decision','project_next_step',
                   'project_question','reflection','shared_project']
'asset' in _KIND_TABLES     : False
'message' in _KIND_TABLES   : False
'utterance' in _KIND_TABLES : False
```

**注意第 264 行那句话的措辞是"every commit owner"——它是对的，也正是问题所在。**
检查只遍历 *commit owner*；`asset_references` 不是 commit owner，
`asset` 连 `SourceRef` 都表达不出来（`SourceRef.parse` 要求 kind 在 `_KIND_TABLES` 里）。

于是出现一个**两句话都真、合起来是假**的状态：

1. "每个 commit owner 都有闭合路径" —— **真**
2. "`KNOWN_UNCOVERED_PROPAGATION` 为空，所以没有已知漏项" —— **真**
3. "用户的语音附件在遗忘后不会留在磁盘上" —— **假**

**这是本轮最值得记的一点**：完备性检查可以让一份真实的遗漏**看不见**，
因为它把"完备"定义在一个**比用户以为的范围更小的集合**上。
空列表给人的信号是"都覆盖了"，而实际是"**问的问题不够大**"。

## 5. 为什么本轮**不改**（重要的克制）

发现是真缺陷，但本轮**故意不动**它，理由三条：

1. **它会触碰隐私承诺的语义，属于产品决策，不是我能单方面决定的修改。**
   语音附件要不要跟着记忆一起删、还是按独立保留策略保留，是产品问题。
   `AGENTS.md` 写明"记忆/情绪/关系状态不得由 UI 或 Provider 私自拥有"，
   而对象仓的删除时机同样牵涉 ADR（`docs/spec/companion-architecture-v2.md`）。
2. **`sources.py` 的空列表是一份"可审计声明"。** 正确地扩大覆盖面，
   需要同时改 `_KIND_TABLES`／传播规则／`STATELESS_PROPAGATION_OWNERS` 的措辞，
   并在**全新迁移出的库**上双向核对（`tests/test_adr_tables.py` 的做法）。
   仓促改会把这套 fail-closed 机制本身弄坏——那比原缺陷更糟。
3. **本轮的价值是把问题变成可验证的事实**：链路、实测数据、"两句话都真"的结构，
   都已固定下来。下一个人可以直接从 §3 的接线断点动手，不需要重查一遍。

**因此本轮不改代码，只交事实。** 这不是"未做"，而是"已查明并明确交还决策权"。

## 6. 验证

- 真库 + 真保险库写入对象：字节写入、`asset_references.deleted_at IS NULL`、
  `assets.status='active'`（§2 读数）。
- 覆盖率检查实跑：9 个 covered owner、`KNOWN_UNCOVERED_PROPAGATION` 为空、
  三个相关 kind 均不在 `_KIND_TABLES`（§4 读数）。
- 调用者清点：`delete_reference`／`try_collect_garbage`／`rekey_password`
  在 `core/src` 与 `core/scripts` 内**零生产调用者**（文本扫描 + 人工核对
  `ipc/handlers` 与动态派发后确认）。

**本轮无代码改动**，故无新测试、无变异、全量 pytest 沿用第 18 轮读数
（**2829 passed, 9 skipped, 3 xfailed**）。这是有意的：
**没有改动的轮次不应该声称有验证增益。**

## 7. 未做与边界

- **没修**（见 §5），所以**用户的语音附件在遗忘后仍留在磁盘上**。这是当前真实行为。
- 没有量**语音附件的实际体积占比**（要说清"多少 MB 被留住"需要真跑语音，
  属 §11.7 手动清单）。因此本轮**不声称**它大到值得优先处理，只声称它不会消失。
- `Vault.rekey_password` 零调用者**另案**：改密码没有入口是产品缺口，
  但与本次的"字节不回收"不是同一个洞，没有合并处理。
- 没有检查 `objects/` 目录之外是否还有别的字节存放处（如导出、缓存）。

## 8. 相关缺口（2026-11-15 复核）：来源消息原文不能被一并删除

产品规格 §3.1 写了两件事：「忘记」默认从后续上下文排除相关历史片段；**用户可另选一并删除来源原文**。
第一件已实现：`cognition/lifecycle.py::forget_assertion` 把断言墓碑化、清掉 working_memory／attention／
confidence_claims／retrieval traces，并把 `memory_context_state.revision` 抬一格——之后模型上下文不再取用那批
证据（该函数的 docstring 明说「raw ledger remains available for management, never for encoding again」）。

第二件**没有入口**：`memory.forget` 只有一个 `assertion_id` 参数，全仓不存在 `delete_source`／`purge_source`
之类的开关或路径，`messages` 里的原文在遗忘之后仍然原样留着。

按 §5 的同一条理由，本轮**不改**：删除来源原文会让历史不再连续，抹正文还是删整行是产品语义选择，
不该由实现单方面决定。这里把它记成可审计的未实现项，三个候选做法并列在此：抹掉正文、保留行；删除整行；
先不做。等隐私面板那一片一起定。
