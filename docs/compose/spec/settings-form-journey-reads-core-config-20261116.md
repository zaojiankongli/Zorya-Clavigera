---
feature: settings-form-journey-reads-core-config
status: 已实现并复测（设置表单旅程改为读回 Core 自己写下的配置，重新进入每棵树的旅程清单）
updated: 2026-11-16
---

# 设置表单旅程：断言改成读回 Core 真正写下的配置

## 1. 缺的是什么

`shell/e2e/settings-form.e2e.mjs` 从 2026-11-15 起跑不过去，被移出每棵树的旅程清单，
理由写在 `core/scripts/verify_tree.py` 的 `JOURNEYS_PERF_ONLY` 里：表单住在管理端那一页
（Core 自己托管的 `/admin`，ADR-06a），页面与 Core 同源，读与写走 `/admin/provider-config`，
不经过壳的桥。这条旅程原来靠两样东西作证——壳的记录桥与注入的读取失败——两样对它都不成立。

同一天有六个提交（`8421042`、`12141b6`、`1d04202`、`893f773`、`e016d84`、`516c145`）
在这条旅程周围打转，把「为什么过不去」和「修法是什么」写进文件头与两份清单，然后把它留在
perf 组里。那是一笔明账：红是显性的，但它不再是任何一棵树的证据。

## 2. 这一片做了什么

- **断言换成读回配置**：旅程读 `<数据根>/config/provider-env.json`（`sora.config.provider_env_file`），
  断言非密钥键的字面值，密钥只断言 `{"dpapi": "<base64>"}` 这个形状，并额外断言明文没有出现在
  文件里。原来「载荷覆盖整份声明」那一步改成从另一面断：文件里出现的每个键都必须是声明过的键。
- **入口换成真人会打开的那一页**：直接 `goto` `/admin` 并切到 models 分区。主窗点入口在
  dev-server 页面上打不开它（管理端是另一扇窗口），而管理端那一页本身就是这条旅程的被测对象。
- **保存的重启由受监督的启动器提供**：新增 `core/scripts/core_supervisor.py`，
  `e2e_admin.py` 与 `e2e_settings_form.py` 共用同一份。原先 `e2e_admin.py` 里那份监督逻辑
  复制一份给设置表单用，两份迟早会漂成两种行为。
- **保存完成的判据是「Core 换了一个进程」**：管理端令牌由 Core 进程生成，重启后令牌会变。
  旅程在保存前记下当前令牌，保存后轮询 `/admin/session` 直到拿到**不同**的令牌，再重载页面。
  这一步是这一片量出来的：只等文件落盘不够（落盘发生在 `restart()` 之前），只等按钮可用
  也不够（旧进程在关闭过程中仍会应答），第二次保存会打到正在关闭的 Core 上，页面上出现的是
  「Provider 配置没能保存（技术原因：unauthorized）」。
- **诊断那一段搬回来了**：设置页的诊断区（`SettingsPanel` 的 system 分区）继续区分「还没读到」
  与「读到空」、继续说出坏包被拒的理由、继续报告「校验通过但转换不了」。内容包由启动器在
  Core 启动前种下（扫描发生在装配期，启动之后再放进去这一趟看不见）。前缀行需要窗口里有
  一个真实回合，所以旅程先用同一份 Core 走真实 WS 发一条离线回合，等到 `done=true` 的
  `conversation.delta` 再读诊断。
- **接回门禁**：`verify_tree.py` 的 `JOURNEYS` 加回 `e2e_settings_form`，
  `JOURNEYS_PERF_ONLY` 删掉对应条目；`tests/test_packaged_journey_member.py` 把它登记进
  `EXTERNALLY_DRIVEN`（它的 Core 由启动器提供，`SORA_E2E_CORE_EXE` 够不到），
  `CANNOT_RUN_TODAY` 因此清空；`SHELL_MEMBERS_NOT_ON_THE_ARTIFACT` 补上它为什么不在产物上跑；
  `tests/test_verify_tree_gate.py` 的旅程计数 14 → 15。

## 3. 门禁（实跑）

完整树：

    $ cd core && uv run python scripts/verify_tree.py
    ...
    tree time: 1780.4s for 26 step(s); slowest: pytest 1286.1s, eval_all 137.7s
    VERIFY_TREE_OK 26 gate(s)

全量：**5406 passed / 9 skipped / 2 warnings**（944 s 与 1452 s 两次）。

    $ cd core && uv run python scripts/e2e_settings_form.py
    23 steps
    SHELL_E2E_OK
    settings-form e2e passed 23 step(s)
    SHELL_SETTINGS_FORM_E2E_OK

连跑三次，三次都是 `SHELL_SETTINGS_FORM_E2E_OK`（run1/run2/run3 退出码全 0）。

    $ cd core && uv run python scripts/e2e_admin.py
    ...
    ADMIN_E2E_GATE_OK

管理端旅程改用共享启动器后真跑一次，24 步全过——这次改动没有把它带坏。

    $ cd core && uv run pytest -c pytest.ini -q ../tests/test_verify_tree_gate.py \
        ../tests/test_packaged_journey_member.py ../tests/test_performance_catalog.py \
        ../tests/test_script_run_lines.py ../tests/test_shell_no_error_prefix.py \
        ../tests/test_life_interest_surface.py ../tests/test_life_workday_surface.py
    84 passed

    $ cd core && uv run ruff check src ../tests scripts ../scripts
    All checks passed!

**负对照**：在 `ProviderConfig.vue` 的 `save()` 里加一行
`if (field.key === "SORA_OPENAI_BASE_URL") continue;`（正是 B1 要消灭的那类「某个字段
没被写」），重构建后跑旅程，**第一步保存就红**：

    PASS  设置页在真人会打开的那一页上打开
    PASS  Provider 表单渲染出来
    PASS  表单渲染的行数不超过声明
    PASS  数字字段渲染成 number 输入
    Error: the save never reached the config file; see save-failure.json
    SHELL_SETTINGS_FORM_E2E_FAILED

恢复该行、重构建后 23 步全绿。

这个负对照第一次**没有变红**，原因是启动器复用 `core/dist/settings-form-e2e` 这个数据根，
上一趟写下的 `SORA_OPENAI_BASE_URL` 还在文件里，断言被旧值满足。已修：每次运行先
`rmtree` 这个根再种内容包，与 `e2e_admin.py` 每次从空根开始的做法一致。

## 4. 边界（这一片没有证明的）

- **打包产物上的运行由另一片证明**：见 `packaged-supervised-journeys-20261116.md`。
  启动器经 `core_exe_from_env` 认 `SORA_E2E_CORE_EXE`，这条旅程与 QQ 配对都在
  产物上跑过，也是 `shell-packaged-journey` 的成员。
- **没有真模型**。整条旅程跑 `SORA_MODEL_PROFILE=offline-v1`，一个 Provider 都没连。
- **诊断段只覆盖一处形状**：种下的两个包一个是哈希不符、一个是校验通过但缺 `blocks.json`；
  其余拒收码（`resource_missing` 等）仍只有单测覆盖。
- **没有量首帧时延**：保存 → 重启 → 新令牌之间只断言「最终换了」，没有断言要多久。

## 5. 顺带修掉的三条红

### 5.0 两条旅程还停在被收掉的主窗导航上

`verify_tree` 的完整档跑完报 `VERIFY_TREE_FAIL e2e_skills, e2e_qq_pairing`。两条都不是
这一片带坏的：2026-11-14 的 `d0e0a3b` 把主窗导航收成两项（相伴 / 管理），渠道与技能面板
搬进管理端，而这两条旅程仍在主窗里找「她会的」与「连接|渠道」两个按钮，于是卡在点击上
超时。它们与设置表单旅程是同一类：被测的面已经不在了，旅程还指着旧的入口。

两处都改成打开管理端那一页：

- `_skills-panel.e2e.mjs`：改为打开 `admin.html` 并点「她的自主」分区。它原来替身化
  Tauri 桥与 WebSocket，现在管理端那一页取会话走 HTTP `/admin/session`，所以替身里多给
  一条会话应答；命令仍走同源的 WebSocket，原来的 FakeSocket 继续有效。顺带把「记录」
  按钮的计数限定在技能卡内——页面上还有别的面板，页面级计数会多算。
- `qq-pairing.e2e.mjs`：改为打开 `/admin#channels`，采纳写下的配置读磁盘核对，
  「采纳必须重启」由一次真实的 `POST /admin/restart` 观察（放行它会让被测 Core 退出，
  所以只记录并给成功应答，与真实主机在这一刻的行为一致：`core_restart` 也是先记录再回答）。
  启动器改用共享的 `core_supervisor`，每次从空数据根开始。

读数：`e2e_skills.py` **40 步 / SKILLS_PANEL_E2E_OK**；`e2e_qq_pairing.py`
**7 步 / restarts=1 / SHELL_E2E_OK**。打包成员里移出 qq_pairing 并写明理由（它现在由
受监督的源码树 Core 提供，`SORA_E2E_CORE_EXE` 对它不成立），相关门禁 66 passed。

### 5.1 pytest 在树里的期限被自己的运行时间顶穿

第一次跑 `verify_tree.py --fast` 收尾报的是 `VERIFY_TREE_FAIL pytest:timeout`：pytest 在树里
跑了 **1806 s**，共享期限是 1800 s。这条期限的注释原本按「全树 1374-1791 s、pytest 单项
903-1195 s」写成 1800 s；套件长到 5400 项之后，pytest 单项已经到了 1806 s。

修法给 pytest 一条自己的期限（`STEP_TIMEOUT_OVERRIDES = {"pytest": 2700}`），
其余步骤保持更紧的默认——一个真的挂起的门仍然在半小时内报出来。门禁测试跟着补：只允许
pytest 有这条例外，且它必须比默认大。

### 5.2 两条断言落后于实现

全量 pytest 在接手时是 **2 failed / 5404 passed**，两条都是静态断言落后于实现：
`tests/test_life_interest_surface.py:63` 与 `tests/test_life_workday_surface.py:51` 仍钉着
`interestError.value = String(cause)`，而 `db27f96` 已把八个组件的错误行换成 `errorSentence`
（`String(cause)` 会打出「Error: 」英文前缀，对抛出的对象会打出 `[object Object]`）。

改成钉 `errorSentence(cause)` 的同时把断言收紧到出事的那个函数体：原先整份组件里出现一次
正确写法就通过，同文件另一处正确写法会替它作证。两处各做一次负对照（把那一处改回旧写法），
用例如实变红。
