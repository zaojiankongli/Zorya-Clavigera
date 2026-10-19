---
feature: source-mutation-left-in-worktree
status: 已修复（cargo test 53 passed / 0 failed；新增源码卫生栅栏 3 passed；全量 pytest 复跑中）
updated: 2026-10-19
baseline: HEAD af9f2f0 + 未提交工作树（多会话共享）
---

# 工作树里留着一条没还原的变异：WebView2 回退被整行删掉

## 0. 一句话

2026-10-19 的 WebView2 档案目录验收里，为了证明「接线删掉后门禁看不见」做过一次**单行变异**；
变异**没有还原**。工作树里 `run()` 只剩注释：

```rust
let root = data_root();
// MUTATION: call removed
let core = core_dir();
```

`apply_webview_data_dir_override(&root)` 不见了。探针、复核与时序都记录了「还原后 53 passed」，
但**当前字节不是那一版**；如果按原计划直接提交，这一片修好的东西会被提交成一堆死代码。

## 1. 怎么发现的（不是猜的）

本轮接手先跑仓库门禁，而不是先信切片文档：

```text
cargo test（shell/src-tauri）
  running 53 tests
  test webview_data_dir_wiring_tests::run_actually_calls_the_webview_data_dir_override ... FAILED
  run() must call apply_webview_data_dir_override BEFORE tauri::Builder -- a webview
  built without it is the very failure this slice fixes
  test result: FAILED. 52 passed; 1 failed
```

同一份构建还带着一条提示性警告：

```text
warning: function `known_local_app_data` is never used
  --> src\lib.rs:1349
```

——这正是「接线断了」的形状：纯函数与单测都还在，只有调用点没了，所以
`default_webview_profile_dir` 整条调用链变成死代码。

**抓住它的是 S4 复核时补的那条源码断言**（`mod webview_data_dir_wiring_tests`），
它的存在理由就是「单测只测纯函数，接线没人看」。这次它第一次真正替产品挡了一次。

## 2. 同一个文件里的第二个问题：字面量 NUL 字节

`lib.rs` 偏移 50054 处有一个**裸 NUL 字节**，位于：

```rust
let class_name: Vec<u16> = "SoraVaultWatch<NUL>".encode_utf16().collect();
```

Rust 允许字符串字面量里出现 U+0000，所以它编译得过；但任何按字节嗅探的工具都会把
`lib.rs` 当二进制——本仓库的编辑工具对它报 `binary file`，拒绝编辑。这不是行为缺陷，
是**工具链缺陷**：下一个 agent 无法用正常方式改这个文件。

修法是等价的显式转义 `"SoraVaultWatch\u{0}"`：编码成 UTF-16 后同样是「带终止符的宽字符串」。

## 3. 修法与验证

1. 恢复调用，并写明时序理由（必须在任何 webview 创建之前）：

   ```rust
   let root = data_root();
   // Must run before ANY webview is built: WEBVIEW2_USER_DATA_FOLDER is read by
   // WebView2 when it creates the profile, and Tauri creates its windows in
   // setup() -- i.e. after Builder::default(). ...
   apply_webview_data_dir_override(&root);
   ```

2. NUL → `\u{0}` 转义；修完文件 NUL 计数为 **0**，大小 104,745 → 105,145 字节（多出的是
   调用与注释，不是乱码）。

3. 真实读数：

   ```text
   cargo test       53 passed; 0 failed
   uv run ruff check src ../tests scripts ../scripts   All checks passed
   ```

   死代码警告随调用恢复一起消失。

## 4. 新增栅栏：`tests/test_source_hygiene.py`（3 项）

两类「探针残渣」都做成静态门，扫描产品源码（`core/src/sora`、`shell/src`、
`shell/src-tauri/src`，按扩展名白名单）：

- 不得残留精确 token `MUTATION:`；
- 文本源码不得含 NUL 字节。

**防呆**：先断言扫描到的文件数 > 50（路径写错时不会静默变成 no-op），
并有一个在 `tmp_path` 造出两种形状的**正对照**，证明扫描器真的会命中。
文档与 `dist/` 不在范围内（它们本来就该叙述变异）。

**诚实边界**：这条栅栏只认字面 token，不认「把代码改坏但没有写 MUTATION」的变异；
后者仍靠各自的源码断言/真启动判据。真启动可见性**今天仍不在任何自动门禁里**
（`core/scripts/verify_shell_visibility.py` 要人工跑）——这是本片未关闭的缺口，不是本片引入的。

## 5. 教训（写给下一位）

1. **变异测试的还原必须是字节级且被验证的**：`git diff` 里出现 `MUTATION` 就是红；
   文档写「已还原」不算证据，`cargo test`/哈希才算。
2. **验收文档绑定的是某一版字节**：`webview-data-dir-verification` 冻结在 `88C7174E…`，
   而工作树后来又被改过两次（补接线断言、这次变异）。读文档时必须同时核对当前文件，
   否则「复核通过」会被当成对任意后续版本的保证。
3. **先跑门禁再信文档**：本轮 pytest/ruff 之外，cargo test 是唯一抓到这条的。

## 6. 真启动读数（修后补跑，已闭合）

`cd core; uv run python scripts/verify_shell_visibility.py` 退出 0：

```text
{
  "visible_samples": 33,
  "samples": 40,
  "dialog_samples": 0,
  "webview_children": 1,
  "fallback_dir_files": 254,
  "override_line": "[shell] webview-data-dir default=... writable=false fallback=<repo>\output\appdata\Sora\webview（已切换）",
  "gui_failure_lines": 0
}
SHELL_VISIBILITY_OK
```

即：恢复的那行调用真的在运行时生效（override line 存在、回退目录被写入 254 个文件、
1 个 msedgewebview2 子进程、主窗 33/40 次采样可见、0 个 `#32770` 失败弹窗）。
第二次同口径复跑（把临时目录改成 `mkdtemp` + `remove_leftover` 之后）：
**35/40 可见、0 弹窗、1 个 webview、254 个回退文件、`SHELL_VISIBILITY_OK`**。

**同一次运行暴露并修掉的第二个问题**：第一次跑完时 `core/tmpqho9rlmw` 留在了工作树里
（`shell-err.log` / `shell-out.log`），被全量套件的 `test_temp_root.py` 抓到（当时它还报告
"2 个 pytest/eval/perf 进程活着，可能是并发运行的临时目录"）。原因：这个 ad-hoc 子进程里
`pin_scratch_root()` 所有候选基址都拒绝探针写入，`tempfile` 回落到 `os.curdir`（`core/`），
而 `TemporaryDirectory(ignore_cleanup_errors=True)` 在壳的句柄晚于 taskkill 释放时**静默留下目录**。
修法（`sora.scratch` 的既有模式）：`mkdtemp(prefix="sora-shell-visibility-")` + `finally: remove_leftover(tmp)`，
并在 pin 失败时打印 `SCRATCH_ROOT_IN_WORKTREE`；前缀改成可被 `test_temp_root` 识别的形状。
修后复跑：无残留、`test_temp_root.py` 单跑 **19 passed**。

**仍未做**：这条判据依旧不在任何自动门禁里（P-01 后半），本次是人工跑。
- 全量 `pytest` 与 `pnpm build` 本轮在跑/已跑（见汇总文档的对应小节），不是本片结论。
