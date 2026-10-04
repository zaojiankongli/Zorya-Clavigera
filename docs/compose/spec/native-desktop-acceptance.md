# 原生桌面验收清单（D4 / V3）

- 状态：**清单（待执行）**——本文是操作与证据清单，不是验收结论。
  逐项执行后把证据填进 §4 的结果表；没有证据的项保持未勾选。
- 服务目标：G4/G6；执行计划 D4.1–D4.7、E3 硬件项；验证档 V3。
- 背景：FakeWindows 单测与浏览器 bridge 只能证明状态转换与协议，
  不能证明鼠标穿透、焦点、托盘与真实音频。本清单是把那些
  「只有真机能证明的事」逐项变成可执行、可留证的动作。

## 1. 前提

- 构建入口二选一并记录实际方式：`pnpm tauri dev`（开发）或
  `powershell -File ../core/scripts/build_core_exe.ps1` + 冻结包启动（V6 前置）。
- 记录：`bundle.active` 状态、tauri.conf.json 版本、Windows 版本/WebView2 版本、
  屏幕拓扑（`Get-CimInstance Win32_VideoController`）。
- 零 Provider 前提下先跑一遍：`SORA_DATA_ROOT=<隔离目录>` 启动，
  确认六类 Provider disabled、无外联（J01）。

## 1.1 本轮取到的前提读数（2026-10-04，可复现）

取法：`powershell -NoProfile -ExecutionPolicy Bypass -File scripts/d4_env_probe.ps1`
（脚本只读 CIM/注册表与两个仓内文件，不写任何东西）。

- Windows 11 家庭版 中文，`10.0.26200 build 26200`；WebView2 `154.0.4258.53`。
- 显示：Intel Iris Xe `2560x1440`（驱动 32.0.101.7088），另有一块
  `GameViewer Virtual Display Adapter`（无当前分辨率，驱动 15.6.5.199）；
  系统缩放 150%（AppliedDPI=144）。**N6 的多屏/DPI 项在本机可测**，
  但先确认那块虚拟适配器算不算"可移除的第二屏"，否则观察会失真。
- `shell/src-tauri/tauri.conf.json` version `0.1.0`，`bundle.active = false`。
- 冻结包 `core/dist/sora-core/sora-core.exe` 存在，12,270,089 字节，mtime **2026-09-28 16:11**。

## 1.2 执行前必须先解决的两件事（由上面读数得出，不是假设）

1. ~~**冻结包比代码落后一整批**~~ **已解决（同日 22:02 UTC 重冻）**：
   `powershell -NoProfile -File core/scripts/build_core_exe.ps1` 重跑后
   `core/dist/sora-core/sora-core.exe` mtime `2026-10-04T14:02:40Z`、12,387,165 字节，
   迁移 0032–0036 全在里面；`scripts/frozen_smoke.py` → `FROZEN_SMOKE_OK`
   （含 "no token in runtime logs"）。原生实测可以走"冻结包启动"这一条了。
   下一次改完 Core 仍要重冻，否则这条障碍会原样复现。
2. **`bundle.active = false`**：§1 "二选一"里的**打包**那条仍不可达——`pnpm tauri build`
   不产出安装包。打开它属 F2（签名/安装包）范围，别在原生实测里顺手改。
   冻结的 **Core 可执行文件**已经可用，与 Tauri 安装包是两回事，别混为一谈。
3. （本轮新增，已解决）**零 Provider 前提的成立方式**：`--data-dir` 过去不搬 Provider 配置，
   "隔离启动"是假的。见 `data-root-isolation-20261004.md` 与 §1.3 的纠正读数。

## 1.3 零 Provider 前提（§1 第三条）：上一轮读数被推翻，纠正如下

**上一轮（2026-10-04 晚）写的「隔离数据目录下 Core 六类 Provider 全 disabled」不成立。**
当时用 `SORA_DATA_ROOT=<临时目录>` 启动，而 `config.resolve_paths()` 的回退分支从不读那个
变量——数据库仍落在机器级 `%LOCALAPPDATA%\Sora`，只有 Provider 配置查找回了临时目录。
所以那次读数证明不了隔离，也证明不了"零 Provider 前提"。成因、两个方向的错法与修法见
`data-root-isolation-20261004.md`（已修：变量搬数据根，旗标同时搬数据与配置）。

重冻并修复后的正确前提检查口径：

```powershell
# 一条旗标同时隔离数据库与 Provider 配置（含 DPAPI 密钥文件）
core\dist\sora-core\sora-core.exe --data-dir <空目录> --host 127.0.0.1 --port 0
```

重冻并修复后的正确前提检查口径（两条都实测过，同一个冻结二进制，2026-10-04 22:03）：

```powershell
# 入口一：旗标即数据叶，兄弟目录在其父根下
core\dist\sora-core\sora-core.exe --data-dir <空目录> --host 127.0.0.1 --port 0
# 入口二：变量即数据根，数据库落在 <空目录>\data\state.db
set SORA_DATA_ROOT=<空目录> && core\dist\sora-core\sora-core.exe --host 127.0.0.1 --port 0
```

两者都给出 `chat/asr/tts/embedding/vision/omni = disabled`、`model_profile=offline-v1`，
且数据库确实落在指定目录内。**修复前那次"chat/embedding=configured"不是档位语义问题，
而是配置通道没搬走**（读的是机器级 `<真实数据根>/config/provider-env.json`）。
这条读数仍只覆盖无头 Core：它证明不了原生窗口不越界、不抢焦点、不双出声，
N1–N9 与 A1–A5 仍是未执行。

## 2. D4 窗口与身体

| # | 操作（D4.x） | 必须观察到的结果 | 证据 |
| --- | --- | --- | --- |
| N1 | 主窗 → 浮窗 → 主窗来回切换（D4.1/D4.2） | 先显示目标再隐藏来源；同一回合不中断；无第二 Core 进程（任务管理器只有一个 sora-core） | 录屏 + 进程截图 |
| N2 | 关闭主窗、托盘恢复、托盘退出（D4.1/D4.7） | 关窗进托盘不退 Core；托盘退出后 Core 进程消失、无残留窗口 | 录屏 + 退出后 `Get-Process sora*` 截图 |
| N3 | 浮窗拖动、缩放、置顶、透明区命中（D4.3） | 拖动流畅；透明区点击落在**下层**窗口（穿透证明：在浮窗下垫一个可接收点击的窗口观察命中） | 录屏 + 下层窗口计数变化 |
| N4 | 浮窗点击模式切换（D4.3） | 穿透/可点击两种模式互切且立刻生效，不丢角色状态 | 录屏 |
| N5 | 切窗时正在流式回复（D4.5） | 切换不重复发言、不回放已结束事件；取消在两窗都生效 | 录屏 + 对话历史截图 |
| N6 | 多屏 / DPI 缩放 / 移除显示器（D4.5） | 窗口可找回，不悬空在已移除屏幕；DPI 变化不糊不破版 | 截图（前后） |
| N7 | 休眠唤醒（D4.5/E2 联动） | 唤醒后心跳恢复、锁屏事件触发 vault.lock（Rust WTS/PBT 线程）、解锁可用 | 睡眠前后 `autonomy.status`/`vault.status` 截图 |
| N8 | Live2D 挂载/隐藏/释放循环 20 次（D4.6） | 无重复实例、无渲染残留、内存无阶梯增长（任务管理器记录） | 录屏 + 内存曲线截图 |
| N9 | 两窗外观切换（八奈见/原主题，D4.4） | 外观偏好同步到另一窗；换肤不改记忆/人格/权限 | 双窗截图 |

## 3. E3 实际听说（无设备/未配置则如实标未验收）

| # | 操作 | 必须观察到的结果 | 证据 |
| --- | --- | --- | --- |
| A1 | 配置 ASR/TTS 后按键说话完成一轮 | 文本与语音内容一致；音频只从一个表面出声 | 录屏+录音 |
| A2 | 说话中途点「停止回应」 | 语音立即停、旧队列不复活、回合取消（queueToken） | 录屏 |
| A3 | 播放中切换主/浮窗 | 不双播；只有持有播放权的表面出声（D4.6/E3.2） | 录屏 |
| A4 | 拔插耳机 / 拒绝麦克风权限 | 有可见恢复路径；disabled 如实反馈，不假装出声 | 录屏 |
| A5 | 锁库（手动锁定）期间尝试播放/录音 | 设备释放、队列清空、解锁后正常 | 录屏 |

## 4. 结果表（执行时填写）

| 项 | 结果（PASS/FAIL/未执行） | 日期 | 环境（机器/Windows/构建方式） | 证据位置 | 备注 |
| --- | --- | --- | --- | --- | --- |
| N1–N9 | **未执行** | 2026-10-04（登记前提读数，未跑任一项） | 见 §1.1；构建方式未选：冻结包已过期（见 §1.2） | 无 | 九项全都需要真实鼠标/窗口/电源事件与人的观察，agent 无法代跑；各项需要的手动动作见 §2 与 §3 |
| A1–A5 | **未执行** | 2026-10-04 | 同上 | 无 | 需先配置 ASR/TTS Provider；未配置则按第 3 节标"无设备/未配置 = 未验收"，不得写通过 |


## 5. 边界

- 本清单不证明：干净机安装（F2）、真模型质量（F1）、签名与更新（F2）。
- 自动化（Playwright/FakeWindows）覆盖不到的项，本清单就是唯一入口；
  未执行的项不得写成通过。
- 已有的 e2e（`life-project.e2e.mjs`、`memory.e2e.mjs` 等）证明协议与
  页面行为，不替代本清单的任何一项。
