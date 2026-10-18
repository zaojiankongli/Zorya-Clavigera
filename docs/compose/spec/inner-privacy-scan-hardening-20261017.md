---
feature: inner-privacy-scan-cannot-be-defeated-by-assembly
status: guard hardened; 5/5 planted leaks caught; no product change
updated: 2026-10-17
baseline: 未提交工作树
---

# 一道静态门，它自己就是唯一的墙

## 1. 起因：一个"没有调用者"的闸门

§11.9 写着一句话：`public_export()` 是 inner 内容离开 inner 层的**唯一**路径。
而实测它在**整个生产树里没有任何调用者**（`grep` 只有定义）：

```text
core/src/sora/inner/inner_life.py:107:    async def public_export(...)
```

"没有人调用"意味着两件事：好消息是没有代码能从这条路漏出去；
坏消息是**也没有代码能经过它**，于是它的正确性只由测试保证。
真正该问的是：**如果将来有人要从别的层读 inner，他会不会绕过这道闸？**

## 2. 先把"谁在读"量清楚

`inner_thoughts` 全树只有 7 处，其中**只有一处读 `content`**
（`inner_life.py:121`，就在 `public_export` 内部）。也就是说
**结构上确实只有这一条读路径**——计划里那句"prompt/persona 层结构性读不到"
在**今天**成立。

## 3. 然后问：那道静态门挡得住什么？

`tests/test_inner_privacy.py` 的门是**字符串匹配**：

```python
if rel not in INNER_TABLE_ALLOWLIST:
    assert "inner_thoughts" not in source
if rel not in EXPORT_ALLOWLIST:
    assert "public_export" not in source
```

字符串匹配有众所周知的洞。我照着写了一个探针，**拿真谓词**去试五种绕法：

```text
MISSED  H1 运行期拼表名        "inner_" + "thoughts"        -> 过门
CAUGHT  H2 别名后再调用        fn = inner.public_export     -> 被抓
CAUGHT  H3 JOIN 别的表         "FROM inner_thoughts i JOIN…"  -> 被抓
MISSED  H4 getattr 间接调用    getattr(inner, "public_"+"export") -> 过门
CAUGHT  H5 SELECT *            "SELECT * FROM inner_thoughts" -> 被抓
```

**3/5 被抓，两个洞。**

## 4. 关键的一步：问严重性，而不是直接报缺陷

洞存在**不等于**有害。要先问：**这道静态门是不是唯一的墙？**
如果是，它的洞就是真问题；如果不是（比如引擎自己会挡），洞只是美观问题。

实测（从一个**非 inner 模块**、运行期拼表名）：

```text
stored a private thought: 7628259a...
H1 runtime-built name read 1 row(s) from another module
   secret leaked  : True
engine URL: sqlite+aiosqlite:///dist/_innersev/state.db
is the db per-layer: no - same state.db as everything else
```

**明文读到了。** 一个共享 `state.db`、没有视图、没有触发器、没有分层库——
**静态门就是唯一的墙**，所以它的洞是真问题。

**但同时**：我把全树扫了一遍，**今天零个**运行期拼表名的站点。
所以这是**面向未来的弱点**，不是**活的缺陷**。这两件事必须分开说。

## 5. 修法：把"完整名字"换成"折叠后匹配"

根因不是某一个字符串，是**匹配发生在折叠之前**：

```python
'content = await getattr(inner, "public_" + "export")(tid)'
    arg1: BinOp    fold='public_export'      <- 折叠后看得见
```

`getattr` 的第二个参数是 **BinOp 不是 Constant**，所以"只认 Constant"的谓词看不见它。
改成**先折叠、再匹配**。

**而这里我自己犯了一次错，并且是负对照抓出来的。** 我第一版的负对照**没过**：

```text
FAILED test_the_scan_predicate_actually_recognises_a_defeating_site
```

原因正是上面的 BinOp——**我写的谓词和我试图堵的洞是同一个形状**。
负对照在这里的价值就是：**它先红，而不是等用户来红。**

## 6. 光靠推理不够：把洞**种进真树**

谓词在干净的树上返回"无违规"——**这正是最容易空过的形状**。
所以我把 4 种漏法**真种进**一个非 inner 模块，要求测试变红：

```text
baseline: CLEAN
  CAUGHT  L1 拼接表名
  MISSED  L2 f-string 表名     <-- 新洞，推理没找到它
  CAUGHT  L3 getattr 拼接
  CAUGHT  L4 getattr 直接
```

**L2 是种出来的，不是想出来的。** `f"…inner_{t}"` 折叠后只剩常量部分
（`"…inner_"`），**完整名字永远不会出现**，于是完整名字匹配必然漏掉它。
同一个毛病还有 `.format`，而且**更隐蔽**：

```text
'inner_{}'.format(t)   ->  .format 调用在字符串上，
                          模板在 fn.value（接收者）里，不在参数里
```

我第一版只折叠了**参数**，所以 `.format` 也是漏的。

**修法**：f-string 只要**含占位符且字面量里出现 `inner_` 前缀**就算违规；
`.format` 折叠**接收者**而不是参数。

## 7. 结果

```text
CAUGHT  L1 拼接表名
CAUGHT  L2 f-string 表名
CAUGHT  L3 getattr 拼接
CAUGHT  L4 getattr 直接
CAUGHT  L5 .format 表名
PLANT_RESULT: all caught
baseline: CLEAN（种之前是干净的，种之后变红，拔掉又恢复）
```

**另一侧也要证**：谓词不能"见谁都报"。负对照里断言了
**正常代码不报**——直接调用 `inner.public_export(tid)`（归 allowlist 管）、
`SELECT * FROM messages`、`f"…WHERE id={i}"`、`"value={}".format(x)`、
变量名恰好叫 `inner_state`——**全都不报**。
种进真树后**全树仍绿**（`test_inner_privacy.py` 9 项 +
`test_architecture_layers.py` 3 项），即**零误报**。

## 8. 未做与边界

- **没有改产品代码**，只加了两道测试（`test_inner_privacy.py` 6→9 项）。
- **`public_export` 仍然没有调用者**，也就是说"分享一条内心想法"这个**功能**
  依然没有接线。本轮**没有**接线——那是产品决策（要在哪条路径上分享、
  壳上如何呈现同意），不是可以顺手加的。
- **静态门仍然只是静态门**：它现在挡住了"拼名字"和"间接调用"这两类，
  但**挡不住**动态 SQL 里的变量（如 `text(arbitrary_string)`）。
  真正的墙应当是运行期的（分层库/视图/列权限），那是架构改动，未立项。
- **没有测 `share_decisions` 的读路径**（只把它列进了护栏名单）。
- 前几轮的开放项不变：明文库→加密库**转换流程**、`SORA_DB_KEY` 与 vault
  **优先级**、`keep_days` 未接 IPC。
