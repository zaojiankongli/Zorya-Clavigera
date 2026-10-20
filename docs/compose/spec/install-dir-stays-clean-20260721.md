---
feature: install-dir-stays-clean
status: 已实现并真机复测（P-55）
updated: 2026-07-21
---

# P-55：应用不该往**安装目录**里写东西（ADR-09）

## 1. 缺的是什么

ADR-09 写死了：**用户数据在 %LOCALAPPDATA%\Sora\{data,...}，不写安装目录**。

P-54 的自检给出了一条**反例**：打包出来的目录里跑一次应用之后，会多出两样东西——

- `debug.log`（内容是 `pyimmwrapper.cpp` / `t_skinfilemap.cpp`——**微软拼音输入法**）；
- 一个**字面量**叫 `%SystemDrive%` 的目录（`ProgramData/Chatterfly/conf`）。

## 2. 根因（不是我们的代码，但落在用户的目录里）

它们是 **Windows 组件写进「拥有键盘焦点那个进程的工作目录」**的产物。应用的启动器是
`start "" "%~dp0Sora.exe"`——**工作目录就是安装目录**。于是别人的垃圾落进了用户的
安装目录，而 ADR-09 说那里不该有用户数据。

## 3. 修法

把**进程自己的工作目录**定到数据根（`shell/src-tauri/src/lib.rs`）：

    set_working_directory_to_data_root(&root)

它在 `run()` 里、**任何窗口被创建之前**执行（早于 `tauri::Builder`），并且**先建目录**
（`set_current_dir` 在目录不存在时会失败）。三处依赖都核对过，换工作目录**不影响**它们：

- `core_dir()` 走 **exe 相对路径**（`current_exe()`）→ Core 照旧找得到；
- WebView2 的档案目录**另有覆盖**（`apply_webview_data_dir_override`）→ 照旧；
- Core 子进程有自己的 cwd（`core_process.rs` 的 `current_dir(&self.core_dir)`）→ 照旧。

失败时（数据根建不出来）壳会打印一行并**保持原样**——不假装成功。

## 4. 读数（同一个打包流程，前后两个包）

| 包 | 壳 | 跑一次应用之后，安装目录里 |
| --- | --- | --- |
| `dist/sora-portable-31` | 修之前 | **debug.log**、%SystemDrive% 目录 |
| `dist/sora-portable-32` | 修之后 | **什么都没有** ✓ |

那些文件现在落在**数据根**里（用户数据该待的地方）：`dist/native-selfcheck-data/debug.log`
确实是输入法写的（第一行就是 `pyimmwrapper.cpp(618) init:UE log`）。

同时：原生自检 **16 项全过**（`SELFCHECK_OK`，退出码 0）——**改了工作目录之后应用照常起、
浮窗照常工作**。

- cargo test **59 passed**（+2：接线在 `run()` 里且早于 Builder；helper 先建目录再设工作目录）。
- 壳 release 构建：`pnpm tauri build` 成功（5m38s）。

## 5. 边界（这一片**没有**证明的）

- 量的是**这一个 Windows 组件**（微软拼音输入法）在这台机器上的行为。别的输入法、别的
  Windows 版本会不会写别的东西，**没测**。
- 修法管的是**工作目录**：任何「按工作目录写东西」的 Windows 组件都会改道到数据根；按
  **别的方式**写安装目录的组件（直接用 exe 路径）这一片管不了，**没测过**。
- 数据根建不出来时（权限/只读安装目录）壳会保持原工作目录并打印一行——**那一档没测**。
- 干净机、代码签名、真实模型这一档**仍然没测**（与前面几片同）。
