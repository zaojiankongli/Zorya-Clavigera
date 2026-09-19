---
feature: m5-clean-machine-simulation
status: delivered
updated: 2026-09-19
branch: master
commits: 44ad15f..HEAD
---

# M5：无第二台机器的干净机/跨设备替代验证

## Report

**用户约束**：没有第二台机器；Windows 11 家庭版无 Windows Sandbox。
**工程替代**：把"干净机/另一台设备"拆解为可逐项隔离的环境变量，用环境隔离模拟替代
独立硬件——每项差异都有明确的验证手段与诚实边界。

**What was built** —

- **冻结 exe 迁移 CLI**（`__main__.py` + `continuity/migration.py`）：
  `sora-core --migrate-prepare NOTE --data-dir X`（建包+退出）、
  `sora-core --migrate-accept PACKAGE_DIR --migrate-token T --data-dir X`（全新目录接收+退出）；
  与 serve 模式互斥，壳启动接口不变。无 Python 的机器可用冻结 exe 完成迁移两端
- **UTF-8 stdio 修复**（真实缺陷）：冻结 exe 管道输出默认跟随系统区域（GBK），
  中文路径在 READY 行与 CLI JSON 中乱码——壳读取 READY 行同样受影响。
  `main()` 现强制 `sys.stdout/stderr` 为 UTF-8
- **NSIS WebView2 在线引导**（sora.nsi）：安装时查 HKLM(WOW64)/HKCU 的 WebView2 pv 值，
  缺失时经 Microsoft/fwlink 下载 Evergreen 引导器静默安装（本机已装 → 验证"存在即跳过"分支）
- 演练脚本临时化执行，证据如下

**演练证据（本机实测）** —

```
演练① 干净机模拟（无 Python + 全新 LOCALAPPDATA + 中文/空格路径）
  env: PATH=System32+Windows（断言无 python）、LOCALAPPDATA="<TEMP>/早空 新机 模拟"
  → 安装位置的壳启动 → 冻结 Core 拉起 → "<新LOCALAPPDATA>/Sora/data/state.db" 建立 : True
  → 杀壳后 Core 无孤儿进程 : True

演练② 跨设备迁移（A=开发环境，B=隔离环境（无 Python PATH + 独立 LOCALAPPDATA））
  A init（1 条真实消息）: ok
  A --migrate-prepare（冻结 exe CLI）: True → instance_state=quiescing
  B --migrate-accept（隔离 env）: True → new_writer_epoch=2
  身份延续 lineage_id 一致 / epoch 轮换 / instance_state=active : True/True/True
  消息随包迁移: A ['deviceA shared memory'] == B ['deviceA shared memory'] : True
  迁移库在 B 环境直接启动: READY + migrations=none : True
```

**Verification** —

- `uv run ruff check src ../tests scripts`：PASS；`uv run pytest -q`：**160 passed**
  （+3：CLI 准备/接收往返、错误 token 拒绝、互斥 flag）
- 安装包重新构建并重装验证（含 WebView2 分支跳过路径 + 新 CLI）
- 卸载 + 现场还原：无残留进程/目录

**诚实边界（仍需真实外部条件的部分）** —

| 项 | 本模拟覆盖 | 仍开放 |
|---|---|---|
| 干净机 | 无 Python、全新用户档案、中文/空格路径、普通权限、托盘退出无孤儿 | OS 级全新注册表/WebView2 缺失状态 |
| WebView2 | 缺失→下载引导的分支逻辑 + 存在→跳过分支 | 真实缺失环境下的完整下载安装 |
| 跨设备迁移 | 身份/数据/epoch 全链路 + 无 Python 接收 | 物理硬件差异、真实网络传输、真实并行写入 |

## [S1] Problem

路线图"干净机验收/跨设备迁移"被第二台机器阻塞；家庭版无 Windows Sandbox。

## [S2] Design

- 把"另一台机器"还原为可隔离变量的组合（PATH、LOCALAPPDATA、路径字符集），
  每个验收项映射到一个或多个可控变量，缺什么模拟什么，模拟不了的黑纸白字列出
- 迁移 CLI 让冻结产物在无 Python 环境自足（接收端本就是"新装的机器"）
- 过程中暴露的 GBK stdio 缺陷按真实缺陷修复而非绕过

## [S3] Out of Scope

OS 级 WebView2 缺失实测、离线 WebView2 安装包、真实双机迁移、签名。

## Tasks

- [x] T1: 迁移 CLI + UTF-8 stdio 修复 + 3 项测试
- [x] T2: NSIS WebView2 分支
- [x] T3: 演练①/②实跑全过 + 现场还原
- [x] T4: 切片报告
