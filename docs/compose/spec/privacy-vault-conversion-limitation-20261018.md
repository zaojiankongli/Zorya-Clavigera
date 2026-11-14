---
feature: privacy-vault-conversion-limitation
status: measured limitation (no fix); honest surfacing + 4 tests
updated: 2026-10-18
baseline: 未提交工作树
---

# 隐私保险库的转换**在启动阶段永远做不到**——而 UI 一直在承诺

## 1. 起因：验一个我自己的设计中没验过的前提

前几轮把"暂存 → 下次启动应用"这条链做得很完整：命令、面板、断电窗口、失败提示、
回滚完整性。但**所有验证都用了 `SORA_DB_KEY` 或直接传 key**——
**没有一次验证过"钥匙来自隐私保险库"这条路径**。本轮补上。
## 2. 实测：真实的两次启动

通过 Core onboarding 建**隐私保险库** → 解锁 → IPC 暂存转换 →
**连续启动两次**：

```text
[1] privacy vault: type=onboarding.state  db=PLAINTEXT
[2] staged={"staged": true, "restart_required": true}  marker=True
[boot 1] db=PLAINTEXT marker=True conversion_pending=True
[boot 2] db=PLAINTEXT marker=True conversion_pending=True
PRIVACY_CONVERSION_NEVER_LANDS
```

**两次启动后仍是明文，标记一直在，`conversion_pending` 永远为 true。**
面板一直显示"已记录：将在下次启动时把数据库转为加密文件"——
**这是一句永远无法兑现的承诺。**

## 3. 根因（单元级已验证）

`app.py` 的顺序是：

```text
1. apply_pending_restore(paths)
2. apply_pending_conversion(paths, _db_key())   <- 需要页面密钥
3. engine = await create_engine(paths.db_path)  <- 也需要
...
N. vault = Vault(...); VaultService(vault); startup_unlock()   <- 密钥在这一步才可能可用
```

**`_db_key()` 只能通过 `VaultService.__init__` 注册的 resolver 拿到保险库派生的密钥**，
而 VaultService 在第 N 步才构造。实测：

```text
[1] _db_key() before any vault exists      : None
[2] privacy vault created; _db_key()       : None
[3] after VaultService()                   : <set>
```

所以**在第 2 步，隐私保险库的密钥不可能存在**——
而隐私保险库按设计**启动时是 sealed 的**（要用户输密码），
**它永远不会在第 2 步之前变成 unlocked**。于是：**每次启动都 defer，永远。**

## 4. 为什么不能"顺手"把顺序改了

因为**转换后的库在 `create_engine` 时也需要同一把钥匙**。所以「先解锁保险库再建 engine」
看起来能解，但它与 §11.6 的既有设计冲突：
隐私保险库**故意在启动时保持 sealed**（这是它的隐私承诺），
而 §6.23 实测过**轻率重排会把已有安装弄成开不了机**
（`file is not a database`）。**这是产品语义决策，不是一次 bug fix。**

**结论：这是"启动阶段转换"这条设计对隐私保险库不成立的证明**，
真正的解法要么是"用户解锁后、engine 关闭时转换"（需要停 Core 的流程），
要么是"显式要求 `SORA_DB_KEY`"。**本轮不改架构。**

## 5. 本轮做的是：让承诺变成实话

- `apply_pending_conversion` 在"没有钥匙"分支**把 deferral 记进结果文件**
  （以前什么都不记，所以 `last_conversion` 是 null、UI 只能显示那句承诺）。
- 记录的 `error` **点名原因**：`no database key available at startup (the vault is sealed)`
  ——让运维能区分"结构性做不到"与"配置文件丢了"。
- `last_conversion` 新增 `deferred` 字段：**deferred ≠ failed**
  （还没尝试过 vs 尝试了但坏了）。
- 面板：`conversion_pending && last_conversion.deferred` 时显示
  **"已记录，但上次启动时无法完成：启动阶段拿不到数据库密钥（隐私保险库在启动时是锁定的）。
  请先解锁保险库再安排一次转换。"**（`data-testid="vault-convert-deferred"`），
  不再重复那句无法兑现的"下次启动"。

## 6. 测试：4 项，变异 3/3 杀死

- `test_a_deferral_is_recorded_as_deferred_not_as_failed`（staged_conversion）：
  无钥匙时 `deferred is True`、记录里 `deferred is True`、`converted is False`、
  有原因、**标记仍在**（请求没丢）。
- `tests/test_conversion_boot_ordering.py` 3 项：**把根因固定进测试**——
  `apply_pending_conversion` 必须早于 `VaultService(...)`（这正是隐私限制的来源）
  且早于 `create_engine`；deferral 原因必须点名"at startup"。
  **若将来有人重排、让隐私转换变得可行，这些测试会告诉他要重新测量**，
  而不是让面板继续撒谎。

**变异**：不记录 deferral / 记成 converted=True / 丢掉 deferred 字段 → **3/3 全杀**。

## 7. 未做与边界（重要）

- **限制本身没有修**：隐私保险库的转换在启动阶段**仍然做不到**，
  本轮只是**让 UI 说实话**。真正的解法（解锁后转换 / 停 Core 流程 /
  要求 `SORA_DB_KEY`）**是产品决策，未立项**。
- **便利模式（convenience）也没验证**：它靠 DPAPI 自动解锁，
  但 `startup_unlock()` 同样在 `apply_pending_conversion` 之后——
  **按同一推理它也应该 defer**。本轮**没有实测便利模式**，只有隐私模式的证据。
- **没有测"解锁后在会话内转换"**：这条路径需要停 engine，未做。
- 真实双启动的探针**没有固化成 e2e**（它是 `core/dist/` 下的一次性脚本，已删除），
  所以**这个限制靠静态顺序测试守**，不是靠每次跑 e2e 验证。
- 既有开放项不变：真断电未测、跨机恢复需第二台机器、归档目录只留最近一份。

## 8. 补测：便利模式同样不落（而它是默认模式）

上一节把"便利模式没验证"记成边界。本轮实测，**结论是它同样不落**——
而便利模式是大多数安装的实际形态，所以这条的严重性比隐私模式更高。

**真实双启动**（onboarding 建 convenience 保险库 → IPC 暂存 → 连开两次）：

```text
[1] convenience vault: type=onboarding.state  db=PLAINTEXT
    vault.status mode='convenience' state='unlocked'      <- 已解锁
[2] staged={"staged": true, "restart_required": true}  marker=True
[boot 1] db=PLAINTEXT marker=True pending=True last={... "no database key a...
[boot 2] db=PLAINTEXT marker=True pending=True last={... "no database key a...
CONVENIENCE_CONVERSION_NEVER_LANDS
```

**两种保险库模式都不落。** 因此**这个转换功能实际只在显式设置
`SORA_DB_KEY` 时可用**——即"配置逃生舱"，**不是我一直在做的那个 UI 流程**。

## 9. 由此修掉的一个错误建议

第 7 节里，deferred 时面板写的是
**"请先解锁保险库再安排一次转换"**。对便利模式这是**错的建设**：
面板查询时 `state` 已经是 `unlocked`，**去解锁什么都不会改变**。
（这条错误建议本身是上一轮我自己写的。）

**修法：让 Core 报告"这次暂存到底能不能在下次启动跑成"**——
`vault.status` 新增 `conversion_supported`，取值为
**是否设置了 `SORA_DB_KEY`**（只有它在启动阶段可用）。
面板据此：

- `conversion_supported === true` → 显示按钮（该配置下请求确实能落地）；
- `false` → **不显示按钮**，显示
  `data-testid="vault-convert-unsupported"` 的说明
  （"当前配置下无法在启动时转换…这是已知限制（设置 SORA_DB_KEY 的安装可以完成转换）"）。

**同一段文字也不再给错建议**：把"请先解锁保险库"删掉，改为点明
**"当前版本的转换在保险库初始化之前执行，所以保险库模式（隐私与便捷）都做不到"**。

## 10. 本轮测试与 e2e

- `test_the_status_says_whether_a_conversion_could_actually_run`：
  **双向断言**——没有 `SORA_DB_KEY` 时 `conversion_supported is False`，
  设置后 `is True`。**写死任何一个值都会让单边测试通过而给用户错误信息。**
- `test_the_entrance_is_withheld_when_conversion_cannot_run`：
  按钮条件必须包含 `conversion_supported`，且不支持时必须有说明节点。
- `test_the_limitation_note_does_not_give_the_wrong_remedy`（负对照）：
  断言"请先解锁保险库再安排一次转换"**不再出现**，且文案里有"已知限制"。
- **e2e 改为断言真实行为**：e2e 不设 `SORA_DB_KEY`，所以**正确行为是没有按钮、
  有说明**——原来的 7c 步骤会因为这个改动失败，**改成断言"限制被说明"而不是
  "按钮被点击"**（`PASS settings: conversion limitation stated instead of a dead button`）。

## 11. 仍未做

- **限制本身仍未修**：真正的解法（解锁后转换 / 停 Core 流程 / 默认要求
  `SORA_DB_KEY`）**是产品决策，未立项**。本轮把"UI 会撒谎"这一点修掉了，
  **功能对普通安装依然不可用**。
- **`conversion_supported` 只看环境变量**：如果将来 `_db_key()` 增加了别的
  启动期可用来源，这个判断要跟着改（测试会因为它变红而提醒）。
- 真断电未测；跨机恢复需第二台机器；归档目录只留最近一份。
