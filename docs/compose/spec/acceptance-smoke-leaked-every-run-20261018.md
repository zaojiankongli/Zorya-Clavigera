# `acceptance_smoke.py` 每次运行都往仓库里扔一个目录 —— 而它自称会固定 scratch 根

日期：2026-10-18（本目标第 71 回合）
本片性质：追查工作区里来历不明的 scratch 目录，定位到一个真实的泄漏
状态：修好并双向验证

## 1. 起点：一个「归属模糊」的目录

第 70 回合我报告说：`core/` 里有两个零字节 `tmp*` 和若干 `sora-*` 目录，
**归属模糊，按规则不删**。

本片继续查。先看活进程：两个 `pytest -q`（别的 agent 的全量）。
再看那个 `tmp*` 的 mtime —— **20:34:18，晚于我自己的全量结束（20:32）**，
说明有活进程正在用它。**「不删」是对的，而且现在有证据。**

然后跑了**我自己的**一小段 pytest，前后对比裸 `tmp*` 清单：
**没有新增** —— 守卫对我的运行有效。但这次运行**红了**，点名
`core\sora-accept-aw206574`。

`sora-accept-` 是 **`acceptance_smoke.py`** 的前缀。**我本轮开头刚跑过它。**

## 2. 定位：两处缺陷，一处机制

**（一）`acceptance_smoke.py` 根本没有清理。**
`main()` 的 `finally` 只 kill 子进程、读 stderr，**没有删临时目录**。
所以每次运行都留下一个 `sora-accept-<后缀>/`。

**（二）为什么落在 `core/` 而不是 `%TEMP%`。**
逐候选实测（这就是为什么要实测而不是推断）：

```text
candidate      inside(base)  root inside repo  root writable
TEMP           False         False             NO (PermissionError)
TMP            False         False             NO (PermissionError)
USERPROFILE    False         False             NO (PermissionError)
Path.home()    False         False             NO (PermissionError)
drive anchor   False         False             NO (PermissionError)
```

**所有候选都不可写** —— 于是 `tempfile.gettempdir()` 回退到 `os.curdir` = `core/`，
`pin_scratch_root` 找不到合格基址、返回 None，`mkdtemp` 就写进了仓库。

**我先前猜的「`USERPROFILE` 因为包含仓库被跳过」是错的** —— `_inside(base)` 问的是
「基址是否在仓库里」，不是「是否包含仓库」。是实测纠正了这个猜测。

### 更正（第 72 回合）：「仓库外没有任何可写位置」是错的

上表最初被读成「这个沙箱在仓库外**没有任何可写位置**」。**这是错的**，
而且这个错误结论会误导人（最坏情况：得出「pin 没用，删掉它」）。

第 72 回合做了决定性对照 —— **同一个探针，放进项目自己的 pytest 进程里跑**：

| 进程 | `TEMP/sora-perf-scratch` | `TEMP/sora-test-scratch` | 全新名字 |
|---|---|---|---|
| 我手工起的 `uv run python` | PermissionError | PermissionError | PermissionError |
| **项目自己的 pytest 子进程** | **WRITABLE** | **WRITABLE** | **WRITABLE** |

再遍历 `%TEMP%`：**78 个目录可写**（含 conftest 的 `sora-test-scratch`、
一批 `sora-*-e2e-*`、`playwright-artifacts-*`）。

**真实机制**：**手工启动的 python 子进程拿到的沙箱令牌更窄**，
项目自己的 pytest 子进程权限更宽。不是「机器上没有可写位置」，
而是「**那个 ad-hoc 子进程**没有」。

这也解释了这次泄漏：我是用 `uv run python scripts/acceptance_smoke.py`
**手工**跑的它 —— 正是那条窄令牌路径。

**这个区别为什么重要**：按错误读数，pin 在仓库外永远不可能成功、看起来像死代码；
按正确读数，pin 在项目自己的运行里是有效的，只在 ad-hoc 路径上会失败 ——
所以**该保留 pin、并让失败可见**（本片的 WARNING），而不是删掉它。
`scratch.py` 的 docstring 已同步更正。

**（三）`pin_scratch_root` 的 docstring 在说假话。**
它写着：

> Returns None if every candidate is inside the repository, **so a caller can
> tell "already fine" from "could not fix".**

**但 `None` 在两种情况下都会返回**，调用方无法区分 —— 而这句话正是让我以为
「返回 None 就等于没问题」的依据。这正是本会话反复出现的病：
**只活在散文里、没有任何机制核对的声明。**

## 3. 修法

**（一）无条件清理**：`finally` 里加 `shutil.rmtree(tmp, ignore_errors=True)`。
用 `ignore_errors` 是因为**泄漏的目录不该让一次通过的烟测变成失败** ——
工作区门会报告残留。

**（二）把「固定不住」变成可见**：新增 `sora.scratch.scratch_root_is_worktree()`，
`pin_scratch_root` 复用它；`acceptance_smoke.py` 在固定不住时往 stderr 打一行
WARNING。**不是致命错误** —— 烟测的职责是验证二进制，临时根是环境的问题 ——
但操作者能看见「这次会往仓库里写」。

刻意**没有**新增一个没人调用的 API：谓词的调用方就是那个警告。

## Verification

| 项 | 结果 |
|---|---|
| 清理行删除 → 实跑 | 残留 `sora-accept-95i4e900` |
| 清理行在位 → 实跑 | **无残留**，`ACCEPT_SMOKE_OK` |
| 还原后复跑 | 无残留 |
| `scratch_root_is_worktree`（本机） | `True`（与实测环境一致） |
| 警告是否真的打印 | 是（stderr：`WARNING scratch root is still inside the worktree...`） |
| 我自己的 pytest 是否泄漏裸 `tmp*` | **否**（前后清单对比，守卫有效） |
| `test_temp_root` | 19 passed（17→19） |
| ruff / lint_scripts / doc_claims | 全绿 |

### 可证伪性

**清理是承重的**（GREEN/RED/GREEN）：
```text
有清理        -> exit 0, leftover=none
删掉清理行    -> exit 0, leftover=['sora-accept-95i4e900']
还原          -> exit 0, leftover=none
```

**结构测试按「名字」绑定，不是文本搜索**（GREEN/RED/RED/GREEN）：
```text
基线            -> GREEN
删掉 rmtree     -> RED
rmtree 指向别的变量 -> RED   <- 文本搜索会漏掉这一臂
还原            -> GREEN
```

第二条控制是刻意加的：如果测试只是 grep `"rmtree"`，**删对了调用却改错了变量**
仍然会绿。

顺带修掉自己写的一个小错：结构测试第一版只检查 `node.value.func.attr`，
于是漏掉了 `tmp = Path(tempfile.mkdtemp(...))` 这种 `Path(...)` 包裹，
对着一个明明在创建临时目录的脚本报「不再创建临时目录」。

## 未做（写明）

- **没有让脚本在固定不住时失败**。这是有意的：在该沙箱里「仓库外不可写」是环境的
  事实，不是这次运行的缺陷；让它失败会把每个脚本都变成红的。泄漏由**清理**消除，
  可见性由**警告**提供。
- `conftest.py` 里 `_scratch_root_is_worktree()` 是**同一逻辑的第二份拷贝**，
  本片没有合并（conftest 要在导入 sora 之前工作，改动它的风险大于收益）。
  **这份重复写在文档里，而不是留给下一个人去发现。**
- 那两个 `tmp*` 文件仍是别人的（mtime 晚于我的运行），**照旧不删**。
