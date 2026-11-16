# 打包产物上的受监督旅程（2026-11-16）

- 状态：**实现完成，验证见 §5**。上游：`settings-form-journey-reads-core-config-20261116.md`、
  `admin-browser-e2e-20261114.md`（冻结态 `admin-dist` 候选）、
  `e2e_ui_packaged.py` 的成员规则（P-351/P-352）。
- 本片把设置表单与 QQ 配对两条受监督旅程接上打包产物，并修掉产物侧的一处真缺陷：
  裸 exe 构建不带管理页，`/admin` 在产物上 404。

## 1. 监督器认打包开关

`core_supervisor.core_exe_from_env()` 读 `SORA_E2E_CORE_EXE`（与
`coreTarget.mjs` 同一个开关）：空串返回 None（量源码树）；指了却不存在时
**就地抛 FileNotFoundError**——静默退回源码树会让「打包旅程」悄悄量错对象，
而报告仍然说自己在量产物。`CoreSupervisor` 增加 `exe` 参数，`_command()`
把两种起法收在一处：产物是 `[exe, --data-dir ...]`，源码树是
`[sys.executable, -m, sora, --data-dir ...]`，CLI 参数同一套。监督逻辑
（退出再起、`kill_tree` 收尾）不变——保存配置与采纳身份触发的重启，
在产物上由监督器再起同一个 exe。

两个启动器（`e2e_settings_form.py`、`e2e_qq_pairing.py`）在起跑前解析开关，
产物态打印 `E2E_TARGET packaged=<路径>`（与 `coreTarget.mjs` 同一格式），
源码树态不打印；打包成员把这一行收进报告。

## 2. 打包成员的两条新旅程

`e2e_ui_packaged.py` 的 JOURNEYS 加入 `settings_form` 与 `qq_pairing`。
成员门禁（`test_packaged_journey_member.py`）的机械规则随之扩成两条入口：
旅程 import `coreTarget.mjs`，**或**其受监督启动器经 `core_exe_from_env()`
读开关（`SUPERVISED_PACKAGABLE` 表，守卫逐字钉住调用点）。两条旅程移出
`SHELL_MEMBERS_NOT_ON_THE_ARTIFACT`；外驱表里的理由改写为「监督器认开关」。
admin 旅程的启动器不读开关，它的排除理由保持原样。

## 3. 产物侧缺陷：裸 exe 构建不带管理页

第一次对产物跑两条旅程，Core 正常 READY（迁移、WS 都起来），`GET /admin`
却一路 404（`dist/settings-form-e2e/core.log` 逐行可查）。冻结态的页面候选
是 exe 旁边的 `admin-dist`（`gateway/admin.py`，admin-browser-e2e 切片已钉住
有/无两态）；便携包 `scripts/package_portable.py` 会复制 `shell/dist` 到那里，
而 `build_core_exe.ps1` 只建 exe，不做这一步——产物与便携包不同形。

修法：构建脚本在交换成功之后把 `shell/dist` 复制到 `dist/sora-core/admin-dist`
（先清旧副本）；`shell/dist/admin.html` 不在时打印警告（exe 本身仍可用，
`/admin` 会 404，直到壳构建后重跑）。`test_frozen_smoke_gate.py` 钉住的
「`$dist` 只删一次、且在 staging 验证之后」不受影响（新删的是 `$adminDist`）。

## 4. 装配与门禁同步

- `tests/test_core_supervisor.py`（新）：开关缺席/空白返回 None、缺失产物
  就地抛错、存在的产物原样返回、两种命令共用同一套 CLI 参数。
- `test_packaged_journey_member.py`：两条入口的机械规则、外驱理由、成员分类。
- `test_frozen_smoke_gate.py` 与 `test_admin_session.py` 合跑 **35 passed**。

## 5. Verification

产物由 `build_core_exe.ps1` 重建（含 `admin-dist`），`core/src/sora` 比产物旧
（无陈旧警告）。在 core/ 下以 venv 解释器直跑（避免 uv 隐式同步移除按需安装）：

- `SORA_E2E_CORE_EXE=dist/sora-core/sora-core.exe` 下
  `e2e_settings_form.py` → **23 步 / SHELL_SETTINGS_FORM_E2E_OK**；
  `e2e_qq_pairing.py` → **7 步 / restarts=1 / SHELL_E2E_OK**。
  两条都打印 `E2E_TARGET packaged=<产物路径>`。
- 负对照三条：① 开关指向不存在的文件 → 启动器 FileNotFoundError、退出 1，
  不退回源码树；② 启动器去掉 `core_exe_from_env()` 调用 → 成员门禁红；
  ③ 产物不带 `admin-dist` 时 `/admin` 404（修复前的实测，core.log 为证）。
  恢复后全绿。
- `uv run ruff check scripts ../tests` → All checks passed。
- 完整打包成员 `e2e_ui_packaged.py`：**14 条旅程全部 PACKAGED_JOURNEY_OK**，
  退出 0，无陈旧警告（ui 15.4 s、memory 16.7 s、appearance 33.6 s、
  inner_space 102.9 s、life_project 15.7 s、model_failure 14.0 s、busy 10.2 s、
  goal 9.1 s、float 6.5 s、copresence_shared 3.4 s、vault_privacy 20.3 s、
  core_skills 2.3 s、settings_form 52.8 s、qq_pairing 6.7 s）。

## 6. 诚实清单

- **没有真模型**：两条旅程仍跑 `offline-v1`，零 Provider。
- **没有原生窗口读数**：desktopWindows 旅程要便携包与 WebView2，不在本片。
- **首帧时延未量**：保存 → 重启 → 新令牌只断言「最终换了」。
- **产物陈旧规则不变**：成员对陈旧产物警告照跑；本片重建后产物比源码新。
