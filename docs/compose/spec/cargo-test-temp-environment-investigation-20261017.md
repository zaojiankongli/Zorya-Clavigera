---
feature: cargo-test-temp-environment-investigation
status: investigated; conclusion recorded, no product change
updated: 2026-10-17
baseline: 未提交工作树
---

# 调查：`cargo test` 两个失败是**本会话沙箱的产物**，不是产品缺陷

## 结论先行

`shell/src-tauri` 的 `cargo test` 在本会话有 **2 项失败**：

```text
test core_process::tests::provider_env_roundtrip_and_missing_file ... FAILED
test core_process::tests::secrets_are_encrypted_at_rest_and_roundtrip ... FAILED
write: "create config dir failed: 拒绝访问。 (os error 5)"
test result: FAILED. 19 passed; 2 failed
```

**这不是产品缺陷，也不是"预先存在的仓库问题"**，而是**本会话的 DSH 文件沙箱**
不允许那个 cargo 子进程在 `%TEMP%` 下建目录。判据如下。

## 判据链（每条都实测过，不是推断）

1. **同样的路径在非沙箱进程里可写**：PowerShell 与 Python 在 `%TEMP%` 下
   `mkdir`（含 `config/` 嵌套形状）都成功。
2. **失败点确定**：`core_process.rs:713` / `:824` 的 `write_provider_env(...).expect("write")`，
   内部是 `core_process.rs:256` 的 `std::fs::create_dir_all(parent)`。
3. **同一台机器、同一份代码，换个 TEMP 就通过**：把 `TEMP`/`TMP` 指到
   `%TEMP%\sora-perf-scratch` 后跑同一个 gate 脚本，得到
   **`cargo test: 21 passed` / `CARGO_TEST_OK` / returncode 0**。
   → 19→21 正是那 2 项。**代码没变，只是子进程能不能写**。
4. **`perf_all` 走的正是第 3 条那条路**，所以它报 `ok`；
   而我在 shell 里裸跑 `cargo test` 走的是第 1 条那条路，于是红。
   两者**互不矛盾**，是同一件事在两个环境下的两个读数。

## 一个值得单独记的坑：`tempfile.gettempdir()` 在这里**不是** `%TEMP%`

实测：本会话 `tempfile.gettempdir()` 返回 **`<repo>/core`**，而不是
`%TEMP%`（`TEMP`/`TMP` 都指向 `%TEMP%`）。原因见 `sora.scratch` 的栅栏设计——
它按 `repo_root not in current.parents` 判断，而 `gettempdir()` 落在仓库内时
**就进入重定向分支**，把 `TEMP`/`TMP`/`TMPDIR`/`tempfile.tempdir` 全指到
`%TEMP%\sora-perf-scratch`（该目录 ACL 里 `CodexSandboxUsers` 有 `Modify`，
创建时由当前进程建立，因此沙箱子进程可写）。

所以"`perf_all` 通过、裸跑失败"的根因是**两道栅栏叠在一起**：
仓库内临时根栅栏 → 重定向到一个可写目录 → 沙箱子进程因此能写。

## 为什么**不改代码**

- 改 `core_process.rs` 去用别的临时目录，等于**为我的沙箱环境改产品代码**，
  在正常开发机/CI 上是无意义改动，且会让测试不再覆盖它本该覆盖的路径。
- 这两项测试**本身是对的**（写 provider 配置并要求 DPAPI 加密后写入磁盘），
  它们失败的调用链（`create_dir_all` → `os error 5`）是环境拒绝，不是逻辑错误。

## 为什么**不改 gate**

`shell_cargo_test.py` 的行为经核对是**正确的**，而且正是它该有的样子：

- 直接跑：`CARGO_TEST_FAILED` / exit 1（它**没有**把 2 项失败说成通过）；
- 经 `perf_all` 跑：`CARGO_TEST_OK`（因为那时子进程真的能写，
  21 项**全过**，不是"跳过"也不是"少算"）。

它自带的防"空跑也算过"逻辑（`passed == 0` → 红）也是对的。

## 未做

- **没有**在真机/无沙箱环境下复跑 `cargo test` 以取得"22 项全绿"的干净读数；
  本会话拿不到那个环境。
- **没有**把这条写进 `perf_all` 的输出或交接的"环境注意"之外的地方：
  它是一个**会话级环境事实**，不是仓库需要背的债。
- 未验证其它 gate 是否有同类"沙箱下换环境"的读数差异；本轮只查了
  `shell-cargo-test`（因为它是我唯一见过红的一项）。
