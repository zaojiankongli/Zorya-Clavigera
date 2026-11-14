# 测试套件自己「永不返回」这个失败方式，现在没有了

日期：2026-10-17（本目标第 34 回合）
本片性质：把一个**已经存在但只做了一半**的门补齐
状态：已实现、有进程级用例、有可证伪性实测

## 1. 起因：AGENTS.md 有一条硬规矩，而它没被满足

> **门自己不能有"永不返回"这个失败方式**

套件**真的挂过两次**（第 3 回合、第 32 回合）：进程活着、CPU 冻住、没有输出，
**每次都是有人手动杀掉，大约一小时后**。

`tests/conftest.py` 里已经有一个 watchdog，用 `faulthandler` 在 N 秒后
把每个线程的栈 dump 到文件。**它是对的，而且我实测确认它真的会写、真的会点名。**

**但它只 dump，不停。** 也就是说：

- 「这次运行挂了」这件事，仍然要**等人发现**；
- 发现了还要**手动 kill**；
- 而 AGENTS.md 明确说这个失败方式不允许存在。

所以这一片不是加新东西，是**把已有的那半截补完**。

## 2. 做了什么：两级，而不是一级

| 级别 | 时刻 | 作用 |
|---|---|---|
| 1 | N 秒 | `faulthandler` dump 全线程栈到文件 → **说清楚卡在哪一行** |
| 2 | 2N 秒 | `os._exit(99)` → **说清楚这次运行没跑完** |

**为什么是 2N 而不是 N**：dump 必须先写出。顺序反过来的话，
文件可能是空的，而「退出码 + 空文件」等于**一次没有任何解释的失败** ——
那正是本片要消灭的东西。

**退出码 99** 是特意选的：pytest 自己用 0/1/2/3/4/5，
99 不在其中，所以外层脚本能区分「套件失败」和「套件没跑完」。

## Verification

| 项 | 命令 | 结果 |
|---|---|---|
| 新增进程级用例 | `pytest ../tests/test_test_watchdog.py` | **5 passed** |
| lint | `ruff check src ../tests scripts ../scripts` | 见下 |

### 实测行为（不是推断）

用一个 sleep 30 秒的探针，预算设 2 秒：

```text
exit: 99            <- 期望 99，实际 99
elapsed: 4.9s       <- 期望 ~4s；如果是 30s 说明 deadline 没生效
dump names the probe: True
dump has HARD DEADLINE marker: True
```

dump 里真正命中的两行（这才是「卡在哪」）：

```text
Timeout (0:00:02)!
  File "...\tests\test_zz_watchdog_probe.py", line 6 in test_hangs_forever
# HARD DEADLINE after 4s in ::test_hangs_forever
```

**5 条用例**分别固定住：退出码是 99 且用时远小于探针的 sleep；
dump 点名了测试**和行号**；dump 在退出**之前**落地；正常测试不会误触发；
`SORA_TEST_WATCHDOG_S=0` 能整体关掉。

### 可证伪性（GREEN/RED/GREEN，实测）

把 `timer.start()` 去掉（回到「只 dump 不停」的旧行为）：

```text
baseline (deadline armed) -> GREEN
deadline disarmed        -> RED
restored                 -> GREEN
```

所以那 5 条用例**真的在测 deadline**，不是碰巧绿。

## 3. 两个我自己写错、被实测抓出来的地方

**① 我断言 dump 里应该有源码文本 `sleep`。错了。**
`faulthandler` 打印的是 `File "...", line N in <function>`，
**从来不打印源码**。所以「找不到 sleep」是我断言写错，不是 watchdog 坏了。
改成断言 `line N in <test name>` 之后才真的验到。

**② 我往 `sys.stderr` 写超时消息，什么都没写出来。**
pytest 把 `sys.stderr` 换成了捕获对象，而 `os._exit` **不 flush**。
我先改成 `os.write(2, ...)`（绕过 Python 层对象）——**还是空的**，
因为 pytest 在 OS 层也重定向了 fd 2。最后认清：**文件才是唯一可靠通道**，
这也正是本模块一开始就把 dump 写文件的原因。
现在文件里同时有 `HARD DEADLINE` 标记和栈，终端的 `os.write` 只是尽力而为。

**这两条都属于同一类错误：我以为某个通道能用，没有先测。**
本片前几回合已经在这上面栽过（`--collect-only` 不触发 `tmp_path`）。

## 4. 边界与代价

- **`os._exit` 很粗暴**：跳过 teardown、不 flush、不写 pytest 的最终报告。
  这是有意的取舍——另一种失败方式是 CI 永远不结束，而 dump 已经写出了。
- **2N 秒的判定是「整个测试」，不是「单个语句」**。一个合法的慢测试
  （接近 120 秒）会被 dump 但不被杀（杀在 240 秒）。
- **只在 pytest 里生效**。直接跑的脚本有各自的 `run_bounded`（见 AGENTS.md），
  是另一套机制，本片没有改动它们。
- **没有引入 `pytest-timeout`**：那是新运行依赖，要同步
  `companion-architecture-v2.md` §3.1，而且 AGENTS.md 记着 `uv sync`
  会剪掉按需安装。标准库的 `faulthandler` + `threading.Timer` 够用。

## 未做（写明）

- **没有给全量套件设总时限**。本片管的是「单个测试卡住」，不是「3000 个测试
  每个都慢 1 秒」。后者需要的是总预算，那是另一个机制。
- **dump 文件会跨运行累积**（每次运行 truncate 一次，但同一次运行里多次 dump 会追加）。
- 两个历史挂起（第 3、32 回合）**根因仍然未知**，本片只保证下次挂起时
  能立刻知道是哪个测试、卡在哪一行。
