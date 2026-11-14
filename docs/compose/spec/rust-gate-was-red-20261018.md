# Rust 门一直是红的，而 `--quick` 把它藏了整整一天

日期：2026-10-18（本目标第 36–37 回合）
本片性质：修一个**真的红着、但没人看见**的门，以及它背后两个独立缺陷
状态：已修、有对照、门现在真的绿了

## 1. 起因：`--quick` 跳过 19 个成员，其中一个是坏的

第 35 回合我第一次真跑冻结构建，发现「我修过但没真跑」这个问题。
这一回合对另一个被 `--quick` 跳过的成员做同样的事：**Rust 门的 `cargo test`**。

```text
test result: FAILED. 25 passed; 4 failed
CARGO_TEST_FAILED
```

**这个门一直是红的。** 而 `perf_all.py --quick` 跳过它（和全部 10 条 shell e2e、
冻结构建），所以每次 push 前的快照都是绿的，没人看见。

## 2. 缺陷一：4 个 Rust 用例假设环境临时根可写，而它不可写

4 个用例用 `std::env::temp_dir()` 建自己的目录：

```rust
let dir = std::env::temp_dir().join(format!("sora-provider-env-test-{}", std::process::id()));
```

失败信息是：

```text
write: "create config dir failed: 拒绝访问。 (os error 5)"
```

**我花了很久才确认这不是路径问题**，中间有几条**我自己写错的诊断**，都记在下面：

| 我的猜想 | 怎么否掉的 |
|---|---|
| `%TEMP%` 被 16000 个条目塞满了 | 换一个全新 TEMP 目录跑，**照样失败** |
| 是并行测试抢同一个 PID 目录 | `--test-threads=1` 跑，**照样失败** |
| 残留目录 ACL 坏了 | 目标目录根本不存在 |
| 沙箱身份不同 | `whoami /groups`，**与我的 shell 完全一致** |

真正的判别实验是**同一个程序、两种跑法**：

```text
rustc 单独编译运行、同样的代码、同样的 cwd → create_dir_all OK
cargo test 里的同一段代码                  → os error 5
```

再往下测出**能写和不能写的位置**：

```text
DIAG CWD          -> Ok
DIAG TEMP         -> Err(os error 5)
DIAG LOCALAPPDATA -> Err(os error 5)
DIAG C:\Windows\Temp -> Err(os error 5)
```

**能写当前目录、不能写任何系统临时根** —— 这是**写受限令牌**，属于这台机器的
测试进程环境，不是产品缺陷，也不是路径问题。

修法：加 `test_scratch_root(tag)`，优先用 `target/test-scratch/`（CWD 下、
已被 gitignore），失败再回退 `temp_dir()`。4 个调用点全部换掉。

## 3. 缺陷二（更值钱）：门脚本自己没有固定临时根，导致**链接器**失败

改完 4 个用例，`cargo test` 直接跑是 **29 passed**。但**门本身**还是红的：

```text
LINK : fatal error LNK1104: 无法打开文件 "...\lnk{...}.tmp"
cargo test failed with exit 101
CARGO_TEST_FAILED
```

**同一个 `cargo test`，PowerShell 里成功、从 Python 里 spawn 就失败。** 判别实验：

```text
Python subprocess 里跑 cargo test --no-run → exit 101，LNK1104 存在
PowerShell 里跑同一条命令                  → Finished，成功
```

原因链是清楚的，而且**这个项目早就知道它**：

1. 这台机器 `tempfile.gettempdir()` **回退到 `core/`**（`%TEMP%` 拒绝建文件）；
2. `run_bounded` 用 `tempfile.TemporaryDirectory()` 存子进程输出 → 落在 `core/`；
3. 它 spawn 的**编译器和链接器继承那个 TEMP**；
4. `link.exe` 在 `core/` 下建不了 `lnk{...}.tmp` → `LNK1104`。

**失败看起来像 Rust 构建错误，实际是临时根问题。** 修法一行：
`shell_cargo_test.py` 在 spawn 之前 `pin_scratch_root()`，跟其它 30 个门脚本一样。

### 为什么谓词门没拦住它

`tests/test_temp_root.py` 有两条门：
- 扫「自己建临时根又没固定」的脚本；
- `GATE_ENTRIES` 名单，列「自己**不建**临时根、但会 spawn 子进程」的编排脚本。

**`shell_cargo_test.py` 从来没进过第二个名单。** 它自己不建临时根（交给
`run_bounded`），第一条门看不见它；它又不是编排门，第二条门也没列它。
**两个名单之间有一个缝，它正好掉进去。**

已把它加进 `GATE_ENTRIES`，并在用例 docstring 里写清这条缝。

## Verification

| 项 | 命令 | 结果 |
|---|---|---|
| Rust 测试 | `cargo test --lib` | **29 passed, 0 failed** |
| cargo 门 | `uv run python scripts/shell_cargo_test.py` | **`CARGO_TEST_OK`，exit 0** |
| 临时根门 | `pytest ../tests/test_temp_root.py` | **13 passed** |
| lint | `ruff check src ../tests scripts ../scripts` | `All checks passed!` |
| 零检查保护 | `perf_all.py --quick --component shell` | **`PERF_ALL_NOTHING_RAN`**（正确拒绝把 0 步当通过） |

### 可证伪性（GREEN/RED/GREEN，实测）

把 `shell_cargo_test.py` 里的 `pin_scratch_root()` 注释掉：

```text
baseline (pin present) -> GREEN
pin removed            -> RED
restored               -> GREEN
```

所以那条用例**真的在约束这个脚本**，不是描述它。

## 4. 我这一回合自己写错的诊断（都记下来）

1. **「TEMP 塞满了」**——16000 个条目看着很像原因，换个空 TEMP 照样失败。
2. **「并行抢 PID 目录」**——`--test-threads=1` 照样失败。
3. **「沙箱令牌不同」**——`whoami /groups` 显示与我的 shell 完全一致
   （虽然最后发现确实是**写受限**，但不是我想的「不同身份」）。
4. **截断 Rust 源文件时用 `Set-Content`**，把行尾改了，`git diff` 报 7 行差异；
   用 `git checkout --` 还原才对。**又一次栽在「用写工具改别人格式的文件」上。**

**这一回合的教训和上一回合同一条**：我以为的因果，都得先测。

## 未做（写明）

- **没有修「测试进程是写受限令牌」这个环境条件本身**——它在机器/沙箱层面，
  不在仓库里。本片只是让用例不依赖它。
- **`--quick` 仍然跳过 19 个成员**（冻结构建、10 条 e2e、8 个测量脚本）。
  这是 hook 注释里写明的**有意取舍**，但这一回合证明了它的代价：
  **一个真的红着的门可以在里面躺一整天。**
- 没给 `perf_all.py` 加「全量最近跑过没有」的提醒。
- 两个历史挂起（第 3、32 回合）根因仍未知。
