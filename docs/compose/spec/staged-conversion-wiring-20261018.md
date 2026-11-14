---
feature: staged-conversion-wiring
status: product wiring (boot path); 8 tests; capability now reachable
updated: 2026-10-18
baseline: 未提交工作树
---

# 把转换接进启动：先记请求，下次开机在 engine 打开之前做

## 1. 起因：上一轮证明了"进程内不可能正确"

§6.161 实测：**engine 存在但空闲时，推广会"成功"并把 engine 弄砖**
（`file is not a database`，因为 `create_engine` 在**创建时**就定了明文/加密、
**不会重看文件头**）。结论当时写的是：

> **"IPC 里点一下就转换"在进程内不可能正确——不是没做，是不能那样做。**

**所以正确的接线只有一种形状**：现在**记下请求**，
**下次启动在 `create_engine` 之前**把它做掉——也就是 `stage_restore` /
`apply_pending_restore` 已经在用的那个形状。本轮把它接上。

## 2. 加了什么

`core/src/sora/store/backup.py`（与 restore 同一生命周期，故放在一起）：

- `PENDING_CONVERSION_FILE = "pending-conversion.json"`
- `stage_conversion(paths, *, confirm_plaintext_expiry=False)`：写标记。
- `apply_pending_conversion(paths, key)`：启动早期执行，返回 None 表示没有待办。

`core/src/sora/app.py`：紧跟 `apply_pending_restore` 之后、**`create_engine` 之前**
调用，并且**整体包在 try 里**——**一个暂存作业绝不能让开机失败**。

## 3. 三条拒绝与一条"不许假装"

| 情况 | 行为 | 为什么 |
|---|---|---|
| 没有库 | 不暂存 | 否则标记会永远每次开火 |
| 已加密 | 不暂存 | 同上 |
| **没显式确认** | 不暂存，`requires_confirmation` | **见下** |
| 损坏的标记 | **当作"没有请求"，删掉标记** | 见第 5 节的 bug |
| 缺 `confirm_plaintext_expiry` | 拒绝并说明缺什么 | 与写入侧同一规则 |
| **没有钥匙** | **保留标记、`deferred=True`** | **deferred 不是取消** |

**"不许假装"那条值得单说**。convenience 模式的钥匙来自 **DPAPI 本机账户**，
所以转换出来的库**不需要用户知道的任何密码就能打开**——它挡住的是**随手拷走文件的读取**，
不是一个有决心的本机攻击者。所以 `stage_conversion` 默认**要求调用方显式确认**
（`confirm_plaintext_expiry=True`），不确认就不暂存。
**说"你的数据已经加密了"而不说这层限制，正是 §6.157 起就在消除的那种半真话。**

## 4. 实测：整套生命周期

```text
db built           : PLAINTEXT
marker exists      : False

stage (no confirm) : staged=False requires=True
marker after       : False
stage (confirmed)  : staged=True restart_required=True
marker after       : True

apply (no key)     : {'converted': False, 'deferred': True,
                      'error': 'no database key available yet'}
deferred           : True
marker kept        : True          <- 请求没被吞掉
db unchanged       : PLAINTEXT

apply (key)        : converted=True
marker consumed    : True
db now             : CIPHERTEXT
tables via key     : 97

second start       : None          <- 不会再次开火
db still           : CIPHERTEXT
STAGE_APPLY_OK
```

**97 张表**说明转换后的库**还真的能用**，不只是头部变了。

## 5. 测试抓出了一个真 bug：损坏的标记**照样会转换**

我按"boot 不能被坏标记拖垮"写了测试，结果它红了——**而且红得对**：
原来的实现把 `json.JSONDecodeError` 吞成 `request = {}`，然后**继续往下走**，
于是**一份内容为 `{not json` 的文件仍会触发一次破坏性的文件替换**。

**修法**：损坏 = **没有请求**——删标记、不做任何事、活库逐字节不动。
另外补一条：JSON 合法但**缺 `confirm_plaintext_expiry`** 也拒绝
（写入侧同一规则，读取侧必须同样执行，否则一个旧版本留下的标记会绕过确认）。

## 6. 变异验证：先诊断"幸存者"是哪一种

第一次变异 3 个里 **2 个幸存**。**但没有直接去补测试**，先诊断——
**两个都是我自己写坏的变异**：我把语句**追加在 `return` 之后**，
**永远执行不到**，所以是 **no-op**（与 §6.148/§6.155/§6.159 同一类教训）。

改成真正改行为的变异后：

```text
MUT-A 无钥匙时删掉标记（吞掉请求） -> killed by test_a_staged_request_without_a_key_is_kept_not_lost
MUT-B（仍幸存）                    -> 诊断见下
MUT-D 永不消费标记                 -> killed by test_a_completed_conversion_does_not_fire_again
                                     + test_the_staged_conversion_lands_with_a_key_and_keeps_the_tables
```

**MUT-B 的诊断结论必须如实写**：把"损坏分支的 return"变成不返回，
**结果完全一样**（两种拒绝都是 `converted=False`、标记消失、活库不动），
因为**下一条守卫（缺确认）也会拒绝**。**也就是说这条分支的可观察价值是错误信息，不是行为。**

于是**补的是断言诊断信息**（而不是编一个断言偶然差异的测试）：

```text
corrupt-branch message swapped -> killed by ['test_a_corrupt_marker_does_not_block_the_start']
```

并新增 `test_a_marker_without_the_acknowledgement_is_refused`：
两种拒绝**必须用不同的诊断**（"文件读不出来" ≠ "这个文件没授权任何事"）。

## 7. 8 项测试

`tests/test_staged_conversion.py`：未确认 → 拒绝且不写标记；
已确认 → 写标记且 `restart_required`；
**已加密 → 拒暂存**；
**无钥匙 → 标记保留、库不变（deferred 不是取消）**；
**有钥匙 → 转换成功、标记消费、表还在**；
**完成后不再开火**；
**损坏标记 → 当成没有请求、报"unreadable"、库逐字节不变**；
**缺确认的合法标记 → 拒绝并点名缺什么**。

`sqlcipher3` 缺失时整组 skip 并写明理由。

## 8. 补测：真的启动了一次 Core（上一轮说"没做"的那条）

上一版第 8 节写着：**"没有在真实开机流程里跑过"**——`app.py` 的调用点只过了
lint 与分层检查，**没有真的重启 Core 看日志**。本轮把它做掉，
**而且第一次就撞出一副"接线坏了"的样子**。

**第一次跑的读数（看起来像产品故障）**：

```text
=== boot 1: create the database (no key) ===
  reached READY : True
  db            : PLAINTEXT
  staged marker : True

=== boot 2: staged conversion with SORA_DB_KEY ===
  reached READY        : False
  db after boot        : PLAINTEXT
  marker consumed      : False
    | ERROR sora refusing to start: a page key is configured but state.db is not
    | an encrypted database ...
```

**读数说明"标记没被消费、转换没发生、Core 拒绝启动"**——看上去就是接线没接上。

**但那是我的探针错了，不是产品错了。** 逐步复现后打印出真相：

```text
paths.root    : ...\_whynot
paths.db_path : ...\_whynot\data\state.db
paths.backups : ...\_whynot\backups          <- 注意：不在 data 下面
marker path   : ...\_whynot\backups\pending-conversion.json
```

我把标记写进了 **`<data>/backups`**，而 `paths.backups` 是 **data 的同级目录**
（`<root>/backups`）。**标记写错了地方，产品当然看不见。**
（我的单测一直是对的——它们用的是 `paths.backups`——**只有手工探针猜了路径。**）

**改成解析出来的路径后，真实三次启动全绿**：

```text
[boot 1] no key            -> ready=True  db=PLAINTEXT
[boot 2] marker + key      -> ready=True  db=CIPHERTEXT
                              marker_consumed=True  logged=True
                              | WARNING sora applied pending conversion: {...}
[boot 3] marker gone + key -> ready=True  db=CIPHERTEXT
BOOT_CONVERSION_OK
```

**关键点**：boot 2 **既转换成功又照常 READY**——说明转换确实发生在
`create_engine` 之前，而不是"转完之后 engine 起不来"（那正是 §6.161 的故障形态）。

**固化成可重复脚本** `core/scripts/verify_staged_conversion_boot.py`
（起真进程、真数据库、三次启动，输出 `BOOT_CONVERSION_OK`/`_FAILED`），
并补一项测试**固定住标记的位置**：

```text
test_the_marker_lives_in_the_backups_dir_not_under_data
```

它断言 `marker.parent == paths.backups` 且 **`paths.data` 不在其祖先里**——
**把我这轮踩的坑变成一条会红的规矩**，以后谁要手写标记（运维、脚本、
未来的测试）都不用再猜。

## 9. 顺带查清一个反复把门弄红的既有泄漏（不是本轮引入）

跑完整套件后 `test_temp_root.py` 又红了。**没有直接删目录了事**，查了谁造的：

```text
tests referencing run_bounded/subproc: [test_evaluation, test_scenario_scripts,
                                        test_subproc_bounds, test_temp_root]
  test_evaluation.py: CREATED ['sora-run-mg1_u5lt']   (rc=0)   <- 就是它
  test_scenario_scripts.py: clean
  test_subproc_bounds.py: clean
```

`test_evaluation.py` 通过 `sora.subproc.run_bounded` 跑 `eval_all.py`，
每次留下一个 `core/sora-run-*`。**它不是我改的文件，也不是并发写者的地盘**
（`git status` 干净、10-13 之后没动过）——是**既有**问题。

**继续查到根因**（这才是值得记的部分）。`subproc.py` 用
`dir=str(scratch_root) if scratch_root is not None else None`，
指望 `pin_scratch_root()` 返回一个仓库外的目录；实测：

```text
tempfile.gettempdir()  : ...\ai计划_new\core      <- 在仓库里
pin_scratch_root()     : None                      <- 却报告"已经没问题"
```

于是 `dir=None` 落回 `gettempdir()`，**捕获目录就写进 `core/`**，
而 `ignore_cleanup_errors=True` 把删不掉这件事**静默吞掉**。

**为什么 pin 会返回 None？** 因为三个候选目录**在这台机器上都不可用**：

```text
TEMP=...\Local\Temp -> PermissionError: 能建目录、不能建文件
TMP  =...\Local\Temp -> 同上
USERPROFILE=C:\Users\饶策 -> PermissionError: 连目录都建不了
```

**这是本机沙箱环境的限制，不是产品缺陷**——`scratch.py` 的逻辑是对的
（它先探测能不能真的写文件，写不了就换下一个），
**错的是"所有候选都不可用"时它只能返回 None，而调用方把 None 当成"无需处理"**。
两者语义不同：`None` 可能是"已经好了"，也可能是"**修不了**"，而 `subproc.py` 只理解前者。

**本轮没有改这个**（`subproc.py` 与 `test_evaluation.py` 都不属于本轮改动范围，
且正确修法需要产品决策——例如"拿不到可用临时根时，捕获目录改用
`tempfile.mkdtemp()` 在数据目录下并显式登记清理"）。
**如实记录**：*在这个沙箱里跑完整套件后，`test_temp_root` 会因为这 2 个目录变红；
清掉即恢复，且与本轮改动无关。*

## 10. 补测：转换后的库**真的能跑一轮对话**（上一轮"未做"的最后一条）

上一版最后一条写着：**"真机核对只到'文件头变密文 + READY'——没有在转换后的库里跑
一轮完整对话，确认所有表在真实使用下都可读。"** 本轮补掉。

**第一次尝试又是我自己写错的**：手搓的 WS 客户端一直超时。原因有两个，
都是**猜协议**而不是照抄仓库里已验证的做法：
①漏了 `SORA_PACING=off`（Core 有回话节奏控制，压着 pacing 就会让我的 60s 超时）；
②拿猜出来的 `auth.ok`/`auth_ok` 去比对，而 Core 会**先推一条 `hello.ack`**，
于是我把推送当成了认证结果。

**改成复用 `privacy_restore_drill.py` 里已经验证过的契约**：
`--port 0` 启动、从 `SORA_CORE_READY` 解析 port/token、`SORA_PACING=off`、
**用 `reply_to` 关联回复**（不是"下一条消息"）、用 `core.snapshot` 读回转录。

```text
[1] created   : db=PLAINTEXT
[2] converted : db=ENCRYPTED marker_consumed=True
[3] turn on converted db : {'send_ok': True, 'send_type': 'conversation.ack',
                            'messages': 2, 'marker_read_back': True}
[4] turn after restart   : {'send_ok': True, 'send_type': 'conversation.ack',
                            'messages': 2, 'marker_read_back': True}
    db still ENCRYPTED
CONVERTED_DB_SERVES_OK
```

**关键点**：
- `marker_read_back: True` —— **不是只看 ack**，而是把刚才那句话从
  `core.snapshot` 里**读回来了**，证明它真的写入并可读；
- **第 4 步在同一个加密文件上重启再跑一遍**——**第二次打开**才是密码学不匹配或
  陈旧 WAL 会暴露的地方，第一次打开正常并不说明问题；
- 两轮都是 `messages: 2`（一问一答），**schema 完整、FTS/WAL 都还能用**。

固化成 `core/scripts/verify_converted_db_serves.py`，输出
`CONVERTED_DB_SERVES_OK`/`_FAILED`。

## 11. 未做与边界（重要）

- **仍然没有 IPC/UI 入口**：转换现在**在真实启动路径上被验证过**，
  **转换后的库也验证过能跑真实对话**，但用户**还点不到**——
  `vault.stage_conversion` 命令是下一步。
- **convenience 模式的语义边界没有被产品化**：确认参数只是**要求调用方承认**，
  **没有在 UI 上把那句话写给用户看**。
- **回滚归档没有上限/轮转**（沿用 §6.159 的开放项）。
- **没有测"转换中途断电"**：标记在转换之后才删，所以断电会留下**已转换的库**
  与**未消费的标记**——下次启动会再试一次，这一次库已加密，`stage/apply` 都会拒绝。
  **这个序列仍然没有测试覆盖**。
- **真实对话验证只覆盖到"一问一答 + 读回"**：没有跑多轮长对话、没有验证
  记忆检索/FTS 命中、没有验证大表在加密下的性能。
- 前几轮开放项不变：`SORA_DB_KEY` 与 vault **优先级**、`public_export` 未接线、
  `keep_days` 未接 IPC、真 QQ 凭据验收未做、Windows Hello 未做、跨机恢复需第二台机器。
