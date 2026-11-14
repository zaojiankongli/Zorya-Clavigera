# `core/sora-run-*` 泄漏：修在源头，不是修在 13 个调用点

日期：2026-10-18（本目标第 40 回合）
本片性质：一个**字节级可复现**的仓库污染，修在库函数里
状态：已修、双向实测、有可证伪的回归用例

## 1. 起因：我自己的门抓到了一个我没见过的泄漏

回合开始时工作区里出现：

```text
core/sora-run-wkg33txr/
    stdout.txt  (0 bytes)
    stderr.txt  (0 bytes)
```

这个形状很明确：**子进程输出捕获目录**。而我的 `test_no_scratch_directory_...`
门**当场抓到它**：

```text
AssertionError: scratch directories are sitting in the worktree
(delete them, and pin the script that created them): ['core\\sora-run-wkg33txr']
```

**门本身是对的**——这一回合先确认了这一点，再去修源头。

## 2. 根因：一行没有 `dir=` 的 `TemporaryDirectory`

```python
# core/src/sora/subproc.py
with tempfile.TemporaryDirectory(
    prefix="sora-run-", ignore_cleanup_errors=True
) as raw:                                  # <- 没有 dir=
```

`dir=` 缺省时用 `tempfile.gettempdir()`，而本机它**回退到 `core/`**
（`%TEMP%` 拒绝建文件，这个条件项目里已有大量记录）。

后果有两层，第二层比第一层严重得多：

1. 每次 `run_bounded` 的捕获目录落在**仓库里**；
2. **子进程继承的 TEMP 就是这个目录**——上一回合 Rust 门里
   `link.exe` 报 `LNK1104: 无法打开文件 ...lnk{...}.tmp`，
   看起来像 Rust 构建错误，根子在这里。

## 3. 为什么修在函数里，而不是修 13 个调用点

`run_bounded` 有 **13 个调用者**。实测它们当中：

```text
PINNED   e2e_skills.py / perf_all.py / shell_cargo_test.py
UNPINNED e2e_appearance.py / e2e_copresence_shared.py / e2e_life_project.py
         e2e_memory.py / e2e_model_failure.py / e2e_qq_pairing.py
         e2e_ui.py / lint_scripts.py / protocol_drift.py / shell_build.py
```

**10 个没固定。** 上一回合我给 `shell_cargo_test.py` 补了 pin，但那只是补了
**当时遇到的那一个**。真正的问题是这条路径上的每个调用者都得自己记得，
而**记不住正是它们的共同特征**。

修法：`run_bounded` 自己在建捕获目录前调 `pin_scratch_root()`，并显式传 `dir=`。
`pin_scratch_root()` 是幂等的，环境正常时返回 `None`、不改变任何行为。

## Verification

### 双向实测（这是本片最硬的证据）

在**敌意环境**下（`TEMP` 指向 `core/`，即本机真实状态）：

```text
旧写法 tempfile.TemporaryDirectory(prefix="sora-run-") 不带 dir=
  -> C:\...\core\sora-run-ikpsfppc      inside core/? True    ← 泄漏

修好后的 run_bounded，同一个敌意 TEMP
  -> ambient gettempdir: C:\...\core
  -> sora-run-* left in core/: []
  -> FIXED
```

**同一个条件，两种写法，一个漏一个不漏。**

### 用例与门

| 项 | 结果 |
|---|---|
| `pytest ../tests/test_temp_root.py` | **14 passed**（新增 1 条） |
| 架构 / ADR / CoreContext 门 | 8 passed |
| lint | `All checks passed!` |

新增 `test_run_bounded_passes_an_explicit_dir_so_capture_stays_out_of_the_worktree`：
先做**负对照**（确认 monkeypatch 的敌意 TEMP 真的会让普通 `TemporaryDirectory`
落进仓库，否则用例看不见它要防的 bug），再断言 `run_bounded` 传了 `dir=`
且落在仓库外。

可证伪性实测（GREEN/RED/GREEN）：把 `dir=` 删掉 → **转红**；还原 → 转绿。

## 4. 这个控制我写错了三次（都记下来）

| 第几次 | 怎么错的 | 为什么读数是假的 |
|---|---|---|
| 1 | 跑一个门到**正常结束** | `TemporaryDirectory` **正常退出时会自删**，两臂都干净 |
| 2 | 杀掉父进程，但只盯 `core/` | 修好之后目录**根本不在 `core/`**，两臂还是都干净 |
| 3 | `run_bounded([...], timeout_s=...)` | 漏了必需的 `cwd=`，worker 抛 `TypeError`，**两臂都没跑到被测代码** |

第 3 次尤其是老毛病：**我写的探针自己坏了，而坏掉的探针「通过」了。**

最后靠的是最笨也最可靠的办法：**直接打印两种写法各自把目录放在哪**。

## 未做（写明）

- **没有改 `%TEMP%` 拒绝建文件这个环境条件**——在机器/沙箱层面。
- **`--quick` 仍然跳过 19 个门成员**；这一回合的泄漏是**全量套件**才暴露的。
- 没有审计其它使用 `tempfile` 的库函数是否也该显式 `dir=`；本片只修了
  `run_bounded` 这条**已证实**在泄漏的路径。
- 两个历史挂起（第 3、32 回合）根因仍未知。

---

# 附：全量套件抓出的第二个缺陷 —— 连续失败次数按随机 UUID 排序

日期：2026-10-18（同一回合，全量套件跑出来的）

## 5. 现象：一个「单跑通过、全量失败」的用例

```text
FAILED test_skill_files.py::test_consecutive_failures_suspend_an_enabled_capability
1 failed, 2934 passed
```

**单跑这条是绿的**，全量才红。这正是「看起来稳定、其实错的顺序」从外面看的样子。

## 6. 根因：时间戳相同，用随机 UUID 做 tiebreak

```sql
ORDER BY created_at DESC, trial_id DESC
```

`_utc_now()` **背靠背调用返回同一个值**（实测：5 次调用 1 个不同值），
所以快速连续记录的 trial 共享 `created_at`。此时 tiebreak 是 `trial_id`，
而它是**随机 UUID** —— 「按时间倒序」变成了「按随机字符串倒序」。

### 这个 bug 让技能早一次失败就被停用

插入顺序 `fail, success, fail`，真实连续失败次数是 **1**：

```text
插入顺序        : ['b9f2', '0a17', 'e4c8']   (fail, success, fail)
trial_id DESC   -> ['e4c8', 'b9f2', '0a17']   streak 2   <- 错的
rowid    DESC   -> ['e4c8', '0a17', 'b9f2']   streak 1   <- 对的
```

**2000 次随机 UUID 抽样里，旧写法有 1310 次（65.5%）算错。**
不是罕见边界，是大多数情况。

## 7. 修法与一个重要的方法论

改成 `ORDER BY created_at DESC, rowid DESC`。`skill_trials` 是普通 rowid 表
（`trial_id TEXT PRIMARY KEY`，不是 `WITHOUT ROWID`），rowid 单调递增，
正好等于插入顺序。

**我的第一版用例错了，而且错的方式值得记：**
我用 `record_trial` 驱动真实的 ledger，跑出来是绿的——因为 store 自己生成
UUID，**碰巧**没有排成坏顺序。拿它去跑旧代码，**也是绿的**，
所以那条用例什么也没证明。

改成**直接按真实 schema 插入指定的对抗性 id**（`b9f2, 0a17, e4c8`），
让「按字典序倒排」必然把第一次的 fail 排到第二次，才真正固定住这个 bug。
用例里还加了一条**前提断言**：三行的 `created_at` 必须只有 1 个不同值，
否则 tiebreak 根本不会触发，用例会因为别的原因通过。

可证伪性实测（GREEN/RED/GREEN）：把 `rowid` 换回 `trial_id` → **转红**；还原 → 转绿。

## 8. 另一片已经看过这一行，结论是错的

`docs/compose/spec/order-by-tiebreak-sweep-20261017.md` 里记着：

```text
| skills.py:466 | 两键同向（DESC, DESC），无争用 |
```

**「两键同向」不等于确定性。** `created_at` 相同时，`trial_id DESC` 决定顺序，
而那是个随机值。这一片只改了这一条 SQL 并加了用例；那份 sweep 文档我没动，
因为它属于另一片的范围——但这一行的结论需要被更正。
