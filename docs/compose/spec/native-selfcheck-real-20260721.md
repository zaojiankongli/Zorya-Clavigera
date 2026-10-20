---
feature: native-selfcheck-real
status: 已实现并真机复测（P-54）
updated: 2026-07-21
---

# P-54：原生自检真的跑起来了（2026-07-21）

## 1. 这一片要做什么

P-53 想把原生自检（量浮窗的原生层：置顶／不占任务栏／点击穿透／拖动）挂进打包流程，
**没挂成**，并写下「下一轮要修两处」。这一片把那两处修掉，**并且推翻了 P-53 的一条结论**——
它写下来的原因不是真正的原因。

## 2. P-53 的结论里有一条是错的

P-53 写：「自检被打包流程第一次调用时**没能加载 Win32 类型**（SELFCHECK_SKIPPED），
也就是说**这个自检从来没有真正跑通过**」。两处都对不上：

- **它跑通过。** `dist/native-selfcheck2.txt`（2026-10-20 16:16，包 22）最后一行就是
  `SELFCHECK_OK`；`dist/native-selfcheck.txt`（2026-10-21 01:35，包 29）15 项全过。
- **`SELFCHECK_SKIPPED` 只能来自 try 里面。** 类型加载在 try **之前**：真失败的话脚本会
  直接死在 `Add-Type` 上，日志里**一行 `SELFCHECK_SKIPPED` 都不会有**。所以那条日志证明
  的是「类型加载成功了，后来出了别的事」——而当时没有任何人读过那句 `ERROR:` 的原文。

## 3. 真正的原因（实测，不是推断）

`Add-Type` 走 CodeDom 编译，而 CodeDom 用**带显式 ACL 的方式**建编译临时目录。栈顶：

    at Microsoft.Win32.NativeMethods.CreateDirectory(String path, SafeLocalMemHandle acl)
    at System.CodeDom.Compiler.TempFileCollection.CreateTempDirectoryWithAce(String directory, String identity)

这一步在这台机器上被拒：`Win32Exception: A required privilege is not held by the client`
（ERROR_ACCESS_DENIED）。而它**只在一种调用链上**发生（同一段 Add-Type 代码，同一台机器）：

| 调用链 | 结果 |
| --- | --- |
| venv python → powershell → Add-Type | **失败**（E_ACCESSDENIED） |
| system python → powershell → Add-Type | 成功 |
| venv python → powershell → csc.exe | 成功（编译器本身没被挡） |

**打包流程用的正是 venv python**（`uv run --project core`）。所以自检在**唯一真正需要它
的那条路上**必然报「跑不了」——而「跑不了」被当成了「类型没加载出来」。

## 4. 修法：探针从 PowerShell 换成 Python + ctypes

新文件 **scripts/native_selfcheck.py**（旧的 `scripts/native_selfcheck.ps1` **删掉**）：
ctypes 直接调 Win32，**不需要编译器、不需要临时目录、不需要 ACL**。检查项、逐项 PASS/FAIL
的日志格式、退出码全都保持原样，所以它仍然是一条「一条命令复测原生层」的门。

同一个脚本顺手修掉了 P-53 记下的第二处：探针的数据目录**建在包里**。现在它建在
`dist/native-selfcheck-data`（包外），并且**拒绝**任何落在包里的数据目录
（`SELFCHECK_SKIPPED`，退出码 2）。

退出码仍然分得开，而且多了一种：

| 码 | 意思 |
| --- | --- |
| 0 | 每一项都跑了，而且都过了 |
| 1 | 至少一项**没过**（真缺陷） |
| 2 | **没量到**（不是 Windows／没有包／应用起不来）：什么都没测，也就没什么可抱怨 |
| 3 | 量了，但有几项**跳过**（缺依赖）：跑过的那几项仍然是真读数 |

## 5. 拖动那一项原来是**飘**的，而且飘得有原因

改写成 Python 之后，头两次跑 `drag.input_reaches` 是**红的**（`DRAG_EVENTS []`）。
把当时的现场读回来才看清：

    landed=9244280(= 浮窗) foreground=14944836(≠ 浮窗) sendinput=1/1

合成点击确实注入了（SendInput 返回 1），也确实落在浮窗上（命中测试返回浮窗），
**但浮窗不是前台窗口**——后台窗口里的 WebView2 根本收不到指针事件。PowerShell 那版也
有同样的毛病，只是它不读前台是谁，所以失败时看起来像是产品坏了。

修法：点之前先把浮窗提到前台。Windows 的**前台锁**会拒绝 `SetForegroundWindow`
（这里返回 False），所以探针按顺序试：文档路径（挂到前台线程上再设）→ 不受前台锁管的
`SwitchToThisWindow`；**并把结果读回来核对**。前台拿不到时，这一项报 **SKIP**（退出码 3），
不是 FAIL——一个没量到的读数不能算成缺陷。

改完之后**连跑三次全过**（`SELFCHECK_OK` ×3）。

## 6. 挂进打包流程（这一片要的正事）

`scripts/package_portable.py` 现在会在打包之后跑一遍自检，并且**把「没量到」与「量到且
没过」分开**：

    uv run --project core python scripts/package_portable.py --out dist/sora-portable-31

- `--selfcheck auto`（默认）：跑；**没过（1）就拒绝出包**；**没量到（2）只喊一声**
  （「原生层**没有**被验证过」），不假装通过。
- `--selfcheck on`：要求它必须跑成；跑不成（2）或只跑了一半（3）都算失败。
- `--selfcheck off`：跳过。

实测（包 31）：打包 → 自检 16 项全过 → `native self-check: OK` → 退出码 0。

## 7. 这一片的读数（都是真跑的）

- 自检：**16 项全过**（包 30 连跑 3 次、包 31 由打包流程带出来，共 4 次全绿）。
- 打包流程带自检：**`dist/sora-portable-31`**，退出码 0。
- 新增测试 `tests/test_native_selfcheck.py`：**9 项**（不需要桌面就能查的那些）。
- 全量 pytest：**见 §9**。

## 8. 顺带量到的两件事

**（一）应用把 Windows 组件的垃圾写进了安装目录。** 自检跑完，包里多出两样东西：
`debug.log`（内容是 `pyimmwrapper.cpp` / `t_skinfilemap.cpp`——**微软拼音输入法**），
以及一个**字面量**叫 `%SystemDrive%` 的目录（`ProgramData/Chatterfly/conf`）。
它们是 **Windows 组件写进「拥有焦点的那个进程的工作目录」**的产物；应用的启动器
（`start "" "%~dp0Sora.exe"`）让工作目录就是**安装目录**。ADR-09 写的是「用户数据在
%LOCALAPPDATA%\Sora，**不写安装目录**」——这一条当时**没有完全成立**：不是我们的代码写的，
但它落在用户的安装目录里。**P-55 已修**（把工作目录定到数据根；前后两个包对比：包 31 的安装
目录里有 debug.log，包 32 里什么都没有）——见
docs/compose/spec/install-dir-stays-clean-20260721.md。

**（二）`pin_scratch_root()` 在没有 home 目录时会抛异常。** `Path.home()` 在
HOME/USERPROFILE 都解析不出来时抛 RuntimeError，而候选列表是**先把所有候选算出来**再逐个
试的——于是「一个便利函数」把调用它的门禁直接带崩了。改成逐个惰性求值（拿不到就当没有这个
候选），并补了回归测试 `tests/test_temp_root.py::test_pin_scratch_root_survives_a_missing_home_directory`。

## 9. 边界（这一片**没有**证明的）

- **窗口跟不跟手**那一格仍然要人用手拖一次。P-59 把理由换成了读数：合成的移动事件
  **驱动不了**标题拖动循环（连平台自己那条消息也一样），而光标是动的、页面是收到事件的、
  平台是接受拖动请求的。这条写进日志，不是机器能测的。
- 自检需要**桌面会话**（有前台窗口、能启动 GUI 应用）。无头/服务会话里它会报「没量到」
  （退出码 2），不会假装通过。
- 测的是**这台机器**（Windows 11、单显示器、DPI 144、微软拼音输入法在场）：**干净机、其他
  缩放、多屏、别的输入法都没测**；也没有代码签名。
- 拖动那一项依赖「浮窗能拿到前台」：拿不到时是 SKIP（3），**不是**通过。
- 画面仍然只做**机器级**读数（样式位、尺寸、命中测试、指针事件），**没有**做艺术验收。

## 10. 来源

- 路线图：docs/spec/sora-overall-plan.md §11.8 增量
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-53 / P-54
- 前一片：docs/compose/spec/native-float-measured-20260720.md §8–§10
