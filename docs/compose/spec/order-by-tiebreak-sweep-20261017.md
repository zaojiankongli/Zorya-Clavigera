---
feature: order-by-tiebreak-sweep
status: judgment turned into a gate; 2 tests added; no product change
updated: 2026-10-17
baseline: 未提交工作树
---

# 判了四轮，终于把"判断"变成了"门"

## 1. 起因：判例在脑子里，不在代码里

那条根因（**用与时间无关的第二键决定平局，赢家就是随机的**）已经查出并逐个判过四处：

```text
round 34  cognition/store.py:829    -> 防御性（写路径 upsert，永远一行）
round 37  capability/skills.py:301  -> 防御性（生产 re-point 同一行）
round 37  capability/skills.py:423  -> 防御性（只读查询）
round 37  capability/skills.py:466  -> 看过，两键同向
```

**但每一条结论都只活在散文和我脑子里。** 这类做法的后果是：
**第五处会静悄悄地来**，而且我下次还得从头查一遍。

**该把形状写成谓词**：*按时间列排序、再用一个与时间无关的列破平局*。
命中即"平局时赢家由随机量决定"。

## 2. 谓词扫出 6 处，其中一处我根本没看过

```text
core/src/sora/capability/skills.py:301   ORDER BY created_at, capability_id LIMIT 1
core/src/sora/capability/skills.py:423   ORDER BY c.created_at, c.capability_id LIMIT 1
core/src/sora/capability/skills.py:466   ORDER BY created_at DESC, trial_id DESC
core/src/sora/capability/skills.py:793   ORDER BY c.created_at, c.capability_id
core/src/sora/cognition/store.py:825     ORDER BY updated_at DESC, id ASC LIMIT 1
core/src/sora/presence/agenda.py:131     ORDER BY ns.updated_at, ns.next_step_id LIMIT :lim
```

**`presence/agenda.py:131` 是新的**——前几轮的手工扫描没抓到它。
它和前几处**形状不同**：`LIMIT :lim`（**有界列表**，不是挑一行），
`_VIEW_LIMIT = 50`。

**判定它**：`for row in steps:` ——**调用方按集合迭代，不按下标取**。
所以平局只决定 **50 条上限边界上哪几条同等有效的下一步进得来**，
**没有任何逻辑依赖位置**。**低严重性**（同 tick 的几条本就等价）。

## 3. 把严重性规则也写进谓词，而不是留在散文里

四轮下来，判定严重性**只问一件事**：

> **能不能有两行共用这个平局键，并且这条语句会不会对"它挑中的那行"动手？**

所以 6 处的**记录**（不是"反正没事"，各自带实测理由）：

| 站点 | 为何安全 |
|---|---|
| `skills.py:301` | 生产 re-point 同一行（实测 4 次存 → 1 行、同 id） |
| `skills.py:423` | 只读查询，一名一行 |
| `skills.py:466` | 两键同向（`DESC, DESC`），无争用 |
| `skills.py:793` | 全量列表、无 limit、不挑单行 |
| `store.py:825` | 写路径原地 upsert（实测 3 次写 → 1 行 active） |
| `agenda.py:131` | 有界列表、按迭代消费（本轮新增判定） |

## 4. 门自己也有洞——负对照抓出来的

写门时**第一版负对照就红了**，而且**红的原因正是它要防的那类洞**：

```text
E  AssertionError: predicate missed the concatenated form
```

**根因**：我的 `fold()` 只能折叠**单个节点**，而遍历又只从 `ast.Constant` 出发。
`"a" + "b" + "c"` 在 AST 里是 `BinOp(BinOp(a, b), c)`——**没有任何一个 `Constant`
能折叠出整条语句**，能折叠的是**外层 BinOp**。

**这与 round 31 那次是同型错误**：当时也是"只从 Constant 出发"，
于是在 `getattr` 的 BinOp 上漏掉。**修法**：遍历**所有**候选节点类型
（`Constant` / `BinOp` / `JoinedStr`），并把 `BinOp` 作为起点。

**诚实记录的边界**：`f"…{col}"`（运行期列名）**折叠不出来、故意不检测**——
测试里显式 `continue` 并写明原因，而不是假装覆盖了。

## 5. 门必须被证明有牙：种一个真违规

谓词"没找到未知站点"**在它坏掉时会真空通过**（round 31 的教训）。
所以**往真源码里种一个真违规**（`presence/agenda.py` 追加一段
`ORDER BY updated_at DESC, next_step_id ASC LIMIT 1`）：

```text
baseline clean                        : True
after planting an offender            : clean=False   (预期的红)
E  core/src/sora/presence/agenda.py:258
restored clean                        : True
file byte-identical after restore     : True
PLANTED_OFFENDER_CAUGHT
```

**我第一次自检也错了**：我硬编码了预期行号 `259`，实际是 `258`，
于是脚本误报"门很弱"。**改的是我的检查方式**（按文件与子句匹配，
不猜偏移），不是去迁就门。

## 6. 新增 2 项测试

`tests/test_order_by_tiebreak_sweep.py`：

1. **谓词能认出众多种写法**（负对照）：直接量、隐式拼接、**`+` 拼接链**；
   并且**不误报**：单调键（`rowid`）、无时间键、单键排序。
2. **全树扫，每个命中都必须在已知清单里且带理由**；
   同时**反向检查清单里的条目是否已消失**——防止清单烂成虚构。

**将来新增一处这种形状的站点，这道门会红**，逼着做同样的判定，
而不是默默混进堆积里。

## 7. 未做与边界

- **没有改产品代码**，只加了 2 项测试。
- **没有给任何表加唯一约束**：那是产品决策（会改生产写入语义）。
- **谓词是文本/静态的**：**运行期拼出来的 SQL 列名挡不住**（`f"…{col}"`），
  这条**明确记录**在测试注释里，不假装覆盖。
- **谓词的"安全清单"依赖实测理由**：若将来生产写入路径从"重指一行"
  改成"追加一行"，清单里的理由会过期，而**门不会自己发现**——
  真正的护栏仍是 §11.9 那条（每表一行不变量应由 schema 保证）。
- 前几轮开放项不变：明文库→加密库**转换流程**、`SORA_DB_KEY` 与 vault **优先级**、
  `public_export` 未接线、`keep_days` 未接 IPC、真 QQ 凭据验收未做。
