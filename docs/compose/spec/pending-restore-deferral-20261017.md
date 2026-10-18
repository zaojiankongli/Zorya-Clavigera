---
feature: pending-restore-deferral-is-branch-tested
status: 6 tests added, 4/4 mutations killed; no product change
updated: 2026-10-17
baseline: 未提交工作树
---

# 两个假设都被推翻；留下的是把"延后"与"丢弃"分开的那道锁

## 1. 起因

`privacy_restore_drill.py` 一直诚实地报 `PRIVACY_RESTORE_DRILL_FAIL`，两项红：

```text
[FAIL] live_db_is_encrypted      — state.db = PLAINTEXT
[FAIL] restore_deferred_while_sealed — marker consumed while sealed
```

第一项是第 22 轮就定位过的根因（开机顺序让密钥在需要时还不存在）。
但**第二项**看起来像**另一个**问题：用户排队了一个恢复，重启后请求被丢掉。
那是数据完整性问题，与"是否加密"无关。所以本轮查它。

## 2. 假设一：延迟逻辑查错了键的层级 —— **推翻**

`app.py:205` 读 `pending.get("deferred")`，而 `apply_pending_restore` 返回的
是 `{"request":…, "result":…, "cleaned":…}`。看起来 `deferred` 被放在 `result` 里、
调用方在顶层找不到，于是把"已延后"误报成"已应用"。

**实测否掉了**：返回值在 `backup.py:567` 就带了顶层 `"deferred": sealed`。

```text
top-level keys    : ['cleaned', 'deferred', 'request', 'result']
top-level deferred: False
```

**层级是对的**，`app.py` 的读法没错。假设一不成立。

## 3. 假设二：明文库让延迟分支永不触发 —— **现象对，但结论错**

`apply_pending_restore` 的判断是：

```python
sealed = not result.get("restored") and _live_db_needs_a_key_we_do_not_have(paths)
```

而 helper 对**明文库**返回 `False`（它自己的 docstring 写明：
"明文库配封存的 vault 否则会被误读成延迟"）。privacy 模式下活库**就是**明文，
所以 `sealed=False`、marker 被 `unlink`。

我造了复现，跑出来确实是"marker 没了"——**但 `restored: True`**。
**恢复成功了**，那么消费 marker 就是**正确**的，这个复现什么都没证明。
我又加了"非明文头"的对照，两条路**都成功**，仍然什么都没证明。

**我的复现没能制造出"应用失败"这个前提。** 而这正是关键。

## 4. 读代码读到答案：那两项红是**同一个**根因

`privacy_restore_drill.py` 自己写得很清楚（211–217 行）：

> A sealed vault is only meaningful if the live db is ACTUALLY encrypted.
> Measured 2026-10-17: with a privacy vault the db stays plaintext, so the
> restore **succeeds** at this boot instead of deferring

以及模块文档 26–31 行：`live_db_is_encrypted` 前提不成立时，
"sealed/deferred 步骤无法执行"，**它宁可报红也不肯报一个空洞的 OK**。

所以 `restore_deferred_while_sealed` 是**依赖**于 `live_db_is_encrypted` 的断言，
不是独立缺陷。**两个假设都不成立，产品代码没有 bug。** 本轮没有改任何产品代码。

## 5. 但这里有一个值得钉住的**耦合**

延迟分支要能触发，前提是**应用失败**。而它区分"封存/稍后重试"与"备份坏了"的依据，
是**活库的文件头**。于是第 22 轮那个缺陷有一个没人写下来的副作用：

**只要活库是明文，"延后"就会变成"已应用"。** 如果一个用户排队了恢复、
而这次应用**失败**，那么在明文库上 marker 会被**直接丢掉**——
`restart_required: true` 对用户的承诺（"重启后生效"）就落空了。

也就是说：**一个加密缺陷同时削弱了一个数据安全机制**。这值得一道锁。

## 6. 新增 6 项测试（`tests/test_pending_restore_deferral.py`）

把两条分支**都**钉住——它们此前都没有被直接测过：

| 场景 | 期望 |
|---|---|
| 应用失败 + 无密钥 + 非明文头（封存形状） | **保留** marker、`deferred=true` |
| 应用失败 + 明文库 | **消费** marker（真坏了，不能每次启动都重试） |
| 应用成功 | 消费 marker、`deferred=false` |
| 已有密钥 + 应用失败 | **不**延后（没有可等的解锁），消费 marker |
| `deferred` 在**顶层**且是 `bool` | `app.py` 依赖这个形状 |
| marker 载荷含 backup_id 与 confirm_overwrite | 没有 id 的恢复无法应用 |

**变异 4/4 全杀**：

```text
MUT1 永远消费 marker（删掉封存分支）        : killed
MUT2 永不消费（每次启动重试）               : killed（含两项）
MUT3 helper 把明文判成"需要密钥"（反转区分） : killed（含两项）
MUT4 helper 永远说需要密钥                  : killed
```

**MUT4 第一次是幸存的，而原因是我缺一个用例**：它改的是
`if _db_key() is not None: return False` 那一支，而**我原来的 5 项测试全都在"没有密钥"
的条件下跑**，那一支根本不执行，于是变异是**空操作**。补上"已有密钥 + 应用失败"
这一项后即被杀。——这正是"变异幸存有三种含义"里的第三种证据：
**先确认变异真的改变了被测行为，再解释它为什么活着。**

## 7. 未做与边界

- **没有改产品代码**（本轮是审计 + 测试）。
- **没有修第 22 轮的根因**（开机顺序 → 明文库）。这是**产品决策**
  （明文库→加密库的转换流程、`SORA_DB_KEY` 与 vault 的优先级），
  不是可以顺手改的：第 23 轮实测过一个"顺手改"，**会把安装弄坏**
  （明文库 + 密钥 → `file is not a database`）。
- **`privacy_restore_drill.py` 仍然是红的，而且应该继续红**，
  直到根因被修。本轮没有把它改成绿。
- 没有测"真实断电"、也没有测超时/多进程并发排队恢复。
