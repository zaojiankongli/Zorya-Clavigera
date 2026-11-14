# 栅栏自己也没守住：`pin_scratch_root` 会把临时根固定回仓库里

日期：2026-10-18（本目标第 41 回合）
本片性质：审计「其它 tempfile 用法」时，抓到**栅栏实现本身的缺陷**
状态：已修、双向实测、两个控制都通过

## 1. 起因：上一片说了「没审计其它 tempfile 用法」

上一片末尾写的是「没有审计其它使用 `tempfile` 的库函数是否也该显式 `dir=`」。
这一回合做这件事。写了 AST 扫描（只看 `dir=` 有没有传），发现
`src/sora` 里只有 4 处，3 处在生产可达路径上：

```text
with dir=      : 1
WITHOUT dir=   : 3
  cognition/vector_eval.py:100   TemporaryDirectory()   (评估代码，AGENTS.md 排除)
  evaluation.py:2215             TemporaryDirectory()   (同上)
  runtime/soak.py:192            mkdtemp(prefix="sora-soak-")   ← 生产 runtime
```

`soak.py` 是**和 `run_bounded` 同一个形状**：不受控的临时根。

## 2. 缺陷一：`soak.py` 的 `mkdtemp` 会落进仓库

实测（敌意 TEMP，即本机真实状态）：

```text
ambient gettempdir: C:\...\core
mkdtemp(prefix='sora-soak-') -> C:\...\core\sora-soak-vs0986s3
inside repo? True
```

修法同 `run_bounded`：先 `pin_scratch_root()`，再显式传 `dir=`。

## 3. 缺陷二（更严重）：栅栏自己会把根固定回仓库

修完 `soak.py` 后验证，得到的读数是：

```text
pinned root : C:\...\core\sora-perf-scratch
inside repo?: True          ← 「修好了」的东西仍然在仓库里
```

**栅栏把自己固定进了它要保护的地方。** 原因是最初的实现直接信任环境变量：

```python
base = Path(os.environ.get("TEMP") or os.environ.get("TMP") or anchor)
```

当 `TEMP` **本来就在仓库里**（正是触发栅栏的那个条件，测试也会故意这么设），
`base` 就是仓库，于是它建出 `core/sora-perf-scratch/` 并**当作重定向返回**。

**这比没有栅栏更糟**：泄漏物顶着修复的名字，下一个人看到
`core/sora-perf-scratch/` 会以为栅栏在正常工作。

修法：每个候选基址都必须在仓库**外面**，且真的能建文件；
全部候选都不行时返回 `None`（诚实地说「这个环境我修不了」），
而不是返回一个仓库内的路径。

## Verification

### 双向实测

```text
敌意 TEMP（本机真实状态）：
  ambient gettempdir : C:\...\core
  pin                : C:\Users\...\AppData\Local\Temp\sora-perf-scratch
  mkdtemp            : ...\sora-perf-scratch\sora-soak-90a8nc0f
  inside repo?       : False          ← 修好了

健康环境（tempdir 在仓库外）：
  pin                : None           ← 正确的 no-op
```

### 用例

| 项 | 结果 |
|---|---|
| `pytest ../tests/test_temp_root.py` | **16 passed**（新增 2 条） |
| `+ test_soak / test_skill_files` | **63 passed** |
| 架构 / ADR 门 | 5 passed |
| lint | `All checks passed!` |

新增两条：
- `test_the_pin_never_redirects_into_the_worktree` —— 固定出来的路径不许在仓库内；
- `test_library_code_does_not_create_an_ambient_temp_root` —— AST 扫描 `src/sora`，
  评估模块（AGENTS.md 明确排除生产可达性）按**模块名**豁免并写明理由。

### 两个控制（都 GREEN/RED/GREEN）

| 控制 | 怎么破坏 | 结果 |
|---|---|---|
| 栅栏 | 删掉**两处** `_inside()` 检查 | **转红** ✓ |
| soak | 删掉 `dir=` | **转红** ✓ |

## 4. 这两个控制我各写错了一次，都是老毛病

**栅栏控制第一次不区分**（两臂都绿）。原因：`scratch.py` 里有**两处**
`_inside()` —— 一处跳过坏候选，一处拒绝成品。我只删了第一处，
第二处照样兜住。删两处才复现原 bug。**我的破坏不彻底，所以读数无意义。**

更早一版这个控制是**用 PowerShell 写的**，它的多行 anchor 因为缩进不匹配
**从未真正改到文件**，而 `assert broken != src` 比对的是被 PowerShell 规范化过的
字符串，所以断言也过了。**一个没生效的控制，它的「通过」是噪声。**
改成纯 Python 后才真跑。

**这也解释了为什么控制第一次是绿的**：不是测试太弱，是我的破坏太浅。

## 5. 一个必须写明的环境限制

本机部分进程是**写受限令牌**（第 36 回合已测：能写 CWD，不能写 `%TEMP%`、
`%LOCALAPPDATA%`、`C:\Windows\Temp`）。当所有候选基址都被拒时，
`pin_scratch_root()` 返回 `None`，**没有可用的仓库外位置**，
于是临时根只能留在仓库里。

**旧实现在这种情况下会直接抛 `PermissionError` 崩掉**（`mkdir` 没有 try）。
新实现返回 `None` 并让调用方继续 —— 这是改善，但也意味着：
**在这种环境下，工作区里出现 `sora-*` 是无法避免的**，不是栅栏失灵。

## 未做（写明）

- 没有解决「写受限令牌」这个环境条件本身。
- `evaluation.py` / `vector_eval.py` 两处 ambient `TemporaryDirectory` 按
  AGENTS.md 的「评估代码不可从 `__main__` 到达」豁免，**没有改**。
- 没有加「全量套件期间出现 `sora-*` 就判红」的硬门 —— 因为本机上
  **无法区分「栅栏失灵」和「环境不允许仓库外写」**，硬门会假红。
- 两个历史挂起（第 3、32 回合）根因仍未知。
