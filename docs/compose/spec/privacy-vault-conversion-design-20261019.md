---
feature: privacy-vault-conversion-design
status: DESIGN ONLY — not implemented, not run; every claim marked with its provenance
updated: 2026-10-19
baseline: 未提交工作树（只读源码与文档，本文件是唯一写入）
---

# 隐私保险库下的明文→加密转换：可执行修复设计

## 0. 本文的取证纪律

本文**没有修改任何代码，也没有运行任何东西**。每条事实都带来源标记：

- **【读码】**——只读源码得出，**未运行**。指向 `file:line`。
- **【实测·文档】**——仓库里某份切片文档记录的实测读数（附文档名与日期）。我**复述**它，
  不是我自己跑出来的。
- **【推断】**——由前两类推出的结论，带可证伪条件。

**凡是没标【实测·文档】的，都不是"已验证"。** 本文的备选方案、推荐设计与验收方案
**全部未实施**；第 5/7 节里的每一项风险也**全部未测量**。

现状基线（三份文档接力后的真实状态，读自文档）：

| 场景 | 现状 | 来源 |
|---|---|---|
| 便利保险库 + 明文库 + 转换标记 | **能落地**（启动期保险库自解锁 → 有钥匙） | 【实测·文档】`vault-boot-matrix-verifier-20261018.md` 第 2 节；`vault-before-engine-ordering-20261018.md` 第 3 节 |
| 隐私保险库 + 明文库 + 转换标记 | **永远延后**：`db=PLAINTEXT marker_left=True` | 【实测·文档】同上 |
| 隐私保险库 + 已加密库 | **拒绝启动**（`ready=False refused_legibly=True`） | 【实测·文档】同上 |
| 无保险库 + 无 `SORA_DB_KEY` + 标记 | 延后；UI 已不提供入口 | 【读码】`ipc/handlers/continuity.py:115-117` |

---

## 1. 结论摘要（先行）

1. **「停 engine → 转换 → 重建 engine」在进程内成立，但代价被严重低估**：
   engine 被 **39 处赋值、32 个文件**的 store 直接持有（第 3.A 节，【读码】计数），
   重建 engine 等于重建整个 `run_forever` 的装配图。
2. **推荐不是"停 engine"，而是"不建 engine"**：把 `create_engine` 与整个 store 装配
   **推迟到拿到钥匙之后**（第 4 节，称 **sealed boot / 延迟进库**）。这样
   `adopt_converted_database(caller_has_no_engine=True)` 这句声明**字面为真**，
   而不是靠"我保证现在没人读"来维持。
3. **同一个原语顺带修掉另外两条**：隐私库 + 已加密库不再拒绝启动（改为等待解锁），
   暂存恢复（`pending-restore.json`）的同类延后也一并解决
   （【读码】`store/backup.py:800-815` 与转换是同一形状）。
4. **唯一必须保留拒绝的场景**：便利保险库的 DPAPI 包**解不开**（换 Windows 用户/换机）
   且没有 `SORA_DB_KEY`——此时进程内**不存在任何钥匙来源**，sealed boot 会变成一扇
   打不开的门，必须继续**可读地拒绝**（第 4.5 节）。
5. **绝不使用**"隐私库在启动期用现成的 DPAPI 包自解锁"这条捷径：隐私库**确实**已经带
   一个 DPAPI 包（【读码】`continuity/vault.py:222-229`），但 `unlock()` 对 privacy
   模式**故意不读它**（`continuity/vault.py:255-263`）。用它等于把隐私库静默降级成便利库
   ——这是产品语义，不是优化。

---

## 2. 精确机制：它在哪一步被延后，钥匙从哪来，为什么 sealed 下永远进不去

### 2.1 启动顺序（读码，`core/src/sora/app.py`）

`open_store()`（`app.py:203-365`）的次序：

| # | 行 | 动作 |
|---|---|---|
| 1 | `app.py:209-219` | `resolve_paths(...).ensure()`；显式 `--data-dir` 时把它发布成 `SORA_DATA_ROOT` |
| 2 | `app.py:222` | `apply_pending_restore(paths)`（无条件的文件级操作，**engine 之前**） |
| 3 | `app.py:262-265` | **仅当 `paths.vault_path.exists()`**：`VaultService(Vault(paths.vault_path), db_path=...)` + `await vault_service.startup_unlock()` |
| 4 | `app.py:270` | `apply_pending_conversion(paths, _db_key())` |
| 5 | `app.py:291-294` | **唯一的钥匙撤回点**：文件非加密 → `set_db_key_resolver(None)` |
| 6 | `app.py:297` | `engine = await create_engine(paths.db_path)` |
| 7 | `app.py:344-364` | `apply_migrations` / `SchemaTooNewError` / `write_app_meta` |

然后 `run_forever()`（`app.py:368-1130`）**又构造了第二个 VaultService**：

- `app.py:403` `vault = Vault(paths.vault_path)`
- `app.py:407-408` `vault_service = VaultService(vault, db_path=paths.db_path)` + `await vault_service.startup_unlock()`
- `app.py:643` 把它交给 `ctx.vault_service`（IPC 用的是**这一个**）

### 2.2 钥匙只有两个来源（读码，`core/src/sora/store/db.py:347-371`）

```python
_DB_KEY_RESOLVER: list[Callable[[], str | None]] = []          # db.py:347

def set_db_key_resolver(resolver):                             # db.py:350
    _DB_KEY_RESOLVER.clear()                                   # 单槽：后注册者取代前者
    if resolver is not None:
        _DB_KEY_RESOLVER.append(resolver)

def _db_key() -> str | None:                                   # db.py:363
    for resolver in _DB_KEY_RESOLVER:
        key = resolver()
        if key:
            return key
    return os.environ.get("SORA_DB_KEY") or None               # 显式逃生舱
```

resolver 本体由 `VaultService.__init__` 注册（【读码】`application/vault_service.py:101` → `:103-119`）：

```python
def _resolve() -> str | None:
    try:
        return self._vault.database_dek.hex()      # vault_service.py:115
    except VaultError:
        return None                                # vault_service.py:117
```

而 `database_dek` 经 `vmk`（【读码】`continuity/vault.py:330-333`）：

```python
@property
def vmk(self) -> bytes:
    if self._state != VaultState.UNLOCKED or self._vmk is None:
        raise VaultLockedError("vault is sealed")   # → _resolve() 返回 None
```

**所以钥匙来源只有两个：① 某个 `VaultService` 实例背后的 `Vault` 处于 UNLOCKED；
② 环境变量 `SORA_DB_KEY`。**

### 2.3 为什么 sealed 隐私库下它永远进不去（【实测·文档】+【读码】）

隐私模式的 `unlock()` 对空密码直接抛（【读码】`continuity/vault.py:259-263`）：

```python
elif meta.mode == "privacy":
    if password is None:
        raise VaultUnlockError("password required")
```

`startup_unlock()`（【读码】`vault_service.py:151-164`）**故意吞掉这个异常**并把
`_last_error` 记下来，保持 sealed；`lock()` 之外的路径里没有任何一处带上密码。
于是：

```text
boot → VaultService.__init__ 注册 resolver（Vault 处于 SEALED）
     → startup_unlock() 无密码 → privacy 模式抛 VaultUnlockError → 吞掉，仍 SEALED
     → apply_pending_conversion(paths, _db_key())   # app.py:270
          _db_key() → resolver → database_dek → VaultLockedError → None
          → 没有 SORA_DB_KEY → key 为 None
     → store/backup.py:449-470「无钥匙」分支：保留标记、写 deferred 结果、返回
```

`backup.py:449-470` 的注释自己就写着这条（【读码】）：

> Measured 2026-10-18 with a REAL double boot: a privacy-vault install never satisfies
> this. `_db_key()` only sees a vault-derived key after VaultService registers its
> resolver, and app.py constructs VaultService AFTER this function runs …

（注意：**这句话描述的是 2026-10-18 的旧顺序**。`app.py:262-265` 的当前顺序已经把
VaultService 提到转换之前了，见 §6.178；便利库因此能落地。
**对隐私库没有任何帮助**——顺序提前了，但 sealed 状态下仍然没有钥匙。）

**用户解锁之后**（IPC `vault.unlock`，【读码】`ipc/handlers/continuity.py:51-55` →
`vault_service.unlock(password)` → `Vault.unlock(password)`）：`run_forever` 的那个
`Vault` 变 UNLOCKED，`_db_key()` **从此可用**。但此时 `app.py:297` 的 engine
**早就以明文模式建好了**，而 engine 的明/密模式在**构造时**就定死
（【读码】`store/db.py:401-457`：有钥匙 → `_aiosqlite_encrypted_creator`（`:426-435`）；
无钥匙 → 默认 creator（`:457`））。会话内转换在 §6.161 被实测为**会把 engine 弄砖**
（`file is not a database`）。

### 2.4 为什么"顺手改顺序"解决不了

两个方向各弄坏一类安装（【实测·文档】`vault-before-engine-ordering-20261018.md` 第 4 节）：

- 保险库在 engine **之后**：加密库打不开（钥匙不存在），标记永远延后；
- 保险库在 engine **之前**但**不扣留钥匙**：明文库 + 有钥匙 → `PlaintextDatabaseWithKeyError`
  → **开不了机**（MUT2 实测 `ready=False`）。

当前代码用"**只有磁盘文件确实加密时才暴露钥匙**"（`app.py:291-294`，且
`tests/test_conversion_boot_ordering.py:82-105` 断言它**只有一个权威**）同时避开两类损坏。
**这条规则必须原样保留**，本设计不动它。

### 2.5 「隐私库 + 已加密库」为什么拒绝启动

`app.py:270` 拿不到钥匙 → `db.py:401` `key is None` → 进入 `db.py:436-457` 的
无钥匙分支 → 文件不是明文 → `raise EncryptedDatabaseWithoutKeyError`（`db.py:449-456`）
→ `app.py:319-342` `logger.error` 一句 + `raise SystemExit(1)`。
【实测·文档】矩阵第 6 行：`db=ENCRYPTED ready=False refused_legibly=True`。

### 2.6 关键的正面事实：**启动窗口是唯一"字面上没有 engine"的窗口**

`adopt_converted_database` 要求 `caller_has_no_engine=True`，并在为 False 时直接拒绝
（【读码】`store/sqlcipher_driver.py:230-238`），理由写在 docstring 里（`:211-227`）：

> an engine that merely EXISTS (connections idle in the pool, or none opened yet) lets the
> replace SUCCEED — and then the engine is permanently broken … So "nothing is reading right
> now" is NOT a sufficient condition; **nothing may hold an engine at all**.

**这句"nothing may hold an engine at all"就是本设计的支点**：与其事后把 engine 停掉、
把 39 个持有者换掉，不如**从一开始就不建**，直到钥匙到手。

---

## 3. 备选方案逐个评估

每个方案给：机制 / 成立与否 / 代价 / 证伪条件。

### 3.A 「解锁后：停 engine → 转换 → 重建 engine」（进程内）

**机制**：在 `vault.unlock` 成功后（钥匙在内存里），
① 冻结新工作（`step_coordinator.invalidate(close=True)`，已有先例【读码】`ipc/handlers/continuity.py:40-47`）；
② 等在飞回合结束；③ `await dispose_engine(engine)`；④ `apply_pending_conversion(paths, _db_key())`；
⑤ `create_engine` 造新 engine；⑥ 把新 engine 交给所有 store；⑦ 恢复服务。

**成立与否**：**方向成立，但"重建 engine"这一步在本仓库是重大改造，不建议作为首选。**

**代价（读码计数）**：

- `self._engine = engine` 在 `core/src/sora` 中出现 **39 次、跨 32 个文件**
  （`application/`、`cognition/`、`presence/`、`inner/`、`capability/`、`store/objects.py`、
  `app.py:113` 的 `_UtteranceAssetSink`）。store 全都**直接**持有 engine，没有一个句柄/间接层。
- 除此之外还要重建/重指：`RunController`（`app.py:736-772`，构造时收进 30+ 个 store）、
  `ToolRuntime`（`app.py:704-706`，持有 `ConversationStore`）、`CognitiveCommitter`（`app.py:724`）、
  `_UtteranceAssetSink`（`app.py:710`）、`LocalChannelGateway`（`app.py:1053-1058`，engine 是位置参数）、
  `OnboardingService`、以及 **7 处 `ctx.* = ...` 的后置赋值**（`app.py:773,774,775,957,1042,1043,1059`）。
- `CoreContext` 的契约门（`tests/test_core_context_contract.py:133-146`）**主动禁止**把
  ctx 当共享状态总线：后置写入必须登记进 `LATE_BOUND`/`SESSION_STATE`（`:34-50`）。
  若沿用"同一个 ctx 原地换 store"，要新增约 40 条登记；若换一个新 ctx，则
  `create_ipc_app(ctx)` 的闭包（`ipc/server.py:352,376-431`）和已注册的 emitter
  （`ctx.add_emitter(_push)`，`:412`）都要迁移。**两条路都不便宜。**
- `dispose_engine` 只是关掉池（【读码】`store/db.py:2964`）；**engine 对象还在，它的
  creator 仍按明文打开**——所以"停"必须是"丢弃并重建"，不是 `dispose()`。
- 与既有实测的冲突：引擎存在时替换文件曾被实测为"成功但弄砖"
  （【实测·文档】`staged-conversion-wiring-20261018.md` 第 1 节，§6.161）。

**它仍然值得保留的用途**：作为**回退方案**——如果 sealed boot 被否决。
**证伪条件**：若能证明"换 39 个 `_engine` + 重装配"在真实启动里无回归，
本方案的代价评估就被推翻。

> 另有一条**只改 `db.py`** 的窄变体：把明/密判定从**构造时**移到**连接时**
> （creator 内部查 `_db_key()` + 文件头），于是 `dispose()` 之后同一 engine 对象
> 就能以加密方式重连，39 个持有者**一个都不用改**。机制上是可行的
> （【读码】`store/db.py:424-435`：只有一个 creator 钩子；两种模式共用同一 URL
> `_sqlite_url`）。**但它把两条守卫的语义挪了位置**：`PlaintextDatabaseWithKeyError`
> （`db.py:415-423`）与 `EncryptedDatabaseWithoutKeyError`（`db.py:444-456`）现在是
> **构造期**判断，改成连接期后，"打开时才知道没有钥匙"会让启动变成"起来了，第一次查询
> 才失败"——本仓库为此专门做过"启动拒绝要可读"的一整套工作
> （`verify_refusals_reach_the_operator.py`、【实测·文档】`all-startup-refusals-reach-the-operator-20261018.md`）。
> 另外 `caller_has_no_engine=True` 这句断言在窄变体下**依然是假话**（对象还在），
> 只是危险被消除了——**声明与事实不一致，正是本仓库反复修的那类缺陷。**
> 故：**作为设计备选记录，不作为推荐。**

### 3.B 「启动期用用户密码派生钥匙」

**机制**：用户在会话内解锁过（密码在**壳**手里），下次启动时把密码交给 Core，
Core 在 `apply_pending_conversion` **之前** `Vault.unlock(password)`，于是启动期就有钥匙，
转换落地、加密库也能打开。两种投递方式：

- B1：环境变量（`SORA_VAULT_PASSWORD`）；
- B2：子进程 stdin 握手（不进 env/argv）。

**成立与否**：**技术上成立**；**安全上不建议**。

**代价与理由**：

- **B1 与仓库的既有边界直接冲突**。壳只注入白名单里的 43 个变量
  （【读码】`shell/src-tauri/src/core_process.rs:17` `PROVIDER_ENV_ALLOWLIST`），
  且 AGENTS.md 的硬约束是"token 不进 URL/日志"。当前白名单里的密钥类是
  **DPAPI 加密后写入磁盘、只在该机该用户可解**的第三方凭据；**保险库主密码不是那一类**——
  它是解开**全部本地数据**的那把钥匙。把主密码放进子进程环境，等于让同用户下的
  任何进程都能读到它（Windows 上 env 可被同用户进程读取）。
- **B2 避开了 env，但没避开"跨进程传递主密码"这件事本身**：还得由壳驱动一次
  Core 重启（`maybe_restart`/`restarts`/Tauri 监督器，【读码】`core_process.rs:707-726`），
  并处理"密码已用掉但转换失败"的重试语义。
- **它不修 §2.5 的第二个问题**：仍要先重启一次、且每当加密库需要打开时都要密码，
  否则同样拒绝启动。而"启动期转换"只需要一次，用户体验上却变成"每次开机都要输密码"。
- **它会诱使人顺手打开隐私库的 DPAPI 包**（`vault.py:222-229` 已经有了），
  那会把隐私库变成便利库。必须明文禁止。

**证伪条件**：如果能证明"主密码跨进程不构成新的暴露面"（例如壳从不写磁盘、
Core 读完即擦、并有测试证明它不出现在 env/argv/日志/崩溃转储里），
B2 的代价评估会显著下降。**即便那样，它仍然要求一次进程重启**，
而推荐方案不需要。

### 3.C 「后台任务在 unlock 事件后触发转换」

**机制**：Core 起一个后台协程/任务，监听"保险库解锁"，然后在后台做转换。

**成立与否**：**作为"触发器"成立，作为"实现"不成立——它不是 §3.A 的替代品，
而是它的一个触发时机。** 转换本身仍然要求"没有任何 engine 持有该文件"
（【读码】`sqlcipher_driver.py:211-238` 的实测理由），而后台任务恰恰运行在
**所有 store 都在用同一个 engine 的时候**。所以它必须先把 engine 停掉——
**§3.A 的全部代价一分不少**，还多出三条新问题：

- **没有完成点**：用户点完按钮，UI 不知道转换是成功、失败还是正在排队；
  现有 UI 的整个状态模型（`conversion_pending` / `last_conversion.deferred` /
  `converted`，【读码】`ipc/handlers/continuity.py:77-117`、`VaultPanel.vue:206-280`）
  是围绕"下次启动时执行"建的。
- **与心跳抢数据库**：`LifeLoop`（`app.py:1026-1037`）每 60s 会读库，
  `_pump_forever`（`app.py:1107-1116`）每 30s/90s 也读；后台转换必须与它们互斥，
  否则就是"engine 暂停但有人在查询"。
- **崩溃窗口更糟**：后台转换发生在会话中，崩溃后用户正处在"以为已经加密"的状态。

**证伪条件**：若能设计出一个不依赖"排空 engine"的转换原语（例如 SQLCipher 层面的
在线重加密），本方案立刻成立。**当前读码没有这样的原语**
（`convert_plaintext_to_encrypted` 明确是"写到另一个文件再由调用方择时提升"，
【读码】`sqlcipher_driver.py:95-108`）。

### 3.D（推荐）「sealed boot / 延迟进库」：解锁之前不建 engine，也不装配 store

**机制**：把 `open_store` 分成"**判定**"与"**完成**"两半。
当且仅当**需要钥匙而现在没有**时，Core 进入 sealed boot：**打印 READY、只服务
极少命令（`vault.status`/`vault.unlock`）**，等用户在界面上解锁；
解锁成功后**在同一次启动里**完成转换 → 建 engine → 装配运行时 → 开始完整服务。
**转换执行的那一刻，engine 从未被创建过**，所以 `caller_has_no_engine=True` 是**字面事实**。

**成立与否**：**成立，且它把问题从"如何安全地停掉 engine"变成"何时才建 engine"——
后者是纯顺序问题，前者是并发/生命周期问题。**

**代价**：

- 必须把 `run_forever` 的装配体（`app.py:415-1060`，约 640 行）抽成一个
  "在拿到 paths+engine 之后装配到给定 ctx"的函数；`create_ipc_app` 之前
  需要一层**可替换的 ctx 持有者**（或把最小 ctx 与完整 ctx 之间的迁移做对，
  见 §4.2）。
- 需要一个新的**阻塞式界面**：Core 已 READY 但"数据库还不能用"，壳必须显示解锁屏，
  且**不能**把它渲染成"Core 挂了"的横幅。
- sealed 窗口里 `ctx.onboarding`/`ctx.conversations` 等为 `None`，
  IPC 会返回 `unavailable`（多数 handler 显式判空，
  例如 `ipc/handlers/onboarding.py:24-25`），少数不判空的会走到
  `handle_command` 的兜底 `internal_error`（【读码】`ipc/server.py:336-349`）。
  这是**风险**，不是不可行。
- 每次"隐私库 + 标记/加密库"的启动都多一步用户交互——这正是产品语义要的。

**证伪条件**：若真实渲染证明壳无法在"Core READY 但无 engine"状态下给出可用的解锁屏
（§7 U3），本方案的 UX 代价评估失效，应退回 §3.A。

---

## 4. 推荐设计（sealed boot）具体化

### 4.1 判定谓词（模块：`core/src/sora/app.py`，新函数 `preflight_store`）

```text
needs_key_now(paths) :=
      live_database_is_encrypted(paths.db_path)      # 已加密 → 必须钥匙
   or conversion_pending(paths)                      # store/backup.py:337-347
   or restore_pending(paths)                         # backups/pending-restore.json 存在

has_key_now() := _db_key() is not None               # store/db.py:363-371

key_path_exists(vault) :=
      SORA_DB_KEY 已设置                              # 显式逃生舱
   or vault.mode == "privacy"                        # 用户可以输密码
   or startup_unlock 刚刚真的把它解开了               # convenience 且 DPAPI 可用
```

三个出口：

| 条件 | 行为 |
|---|---|
| `not needs_key_now` | **今天的老路**：顺序不变（保险库 → 转换 → 撤回规则 → engine） |
| `needs_key_now and has_key_now()` | **老路**：便利库自解锁、或显式 `SORA_DB_KEY`。标记照旧在 engine 前落地 |
| `needs_key_now and not has_key_now() and key_path_exists()` | **sealed boot**：不建 engine、不装配；等服务解锁后走"完成"半 |
| `needs_key_now and not key_path_exists()` | **可读地拒绝**（§4.5）：进程内**没有任何**钥匙来源，sealed boot 会是一扇打不开的门 |

**关键取舍（必须写进代码注释）**：隐私库 + **明文库 + 无标记**→ `needs_key_now` 为假，
**不进入 sealed boot**，行为**与今天完全一致**。这是"零回归"的边界：
只有真正需要钥匙的安装才会多一步。

**为什么 `restore_pending` 也进来**：`apply_pending_restore` 的 sealed 分支
（`store/backup.py:800-815`）与转换是同一形状（【读码】），
同一个窗口可以一起修；不把它列进来只是让一条已知缺口继续存在。

### 4.2 模块与函数（建议签名；未实现）

```python
# core/src/sora/app.py

@dataclass(frozen=True, slots=True)
class StorePreflight:
    paths: AppPaths
    vault_service: VaultService | None
    sealed: bool                 # 需要钥匙但没有 → 等解锁
    reason: str | None           # 进入 sealed 的原因（写日志 + 上报 IPC）

async def preflight_store(...) -> StorePreflight:
    """resolve_paths + apply_pending_restore + 建/解锁 VaultService + 判定。
    不建 engine、不装配任何 store。走完它之后 sealed 的安装处于「没有 engine」状态。"""

async def finish_store(pre: StorePreflight) -> tuple[AppPaths, AsyncEngine, list[str]]:
    """apply_pending_conversion(paths, _db_key()) → 撤回规则 → create_engine →
    apply_migrations → write_app_meta。返回形状与今天的 open_store 完全一致。"""

async def open_store(..., *, sealed_policy: Literal["refuse", "wait"] = "refuse"):
    """保持现有三元组返回值不变。sealed_policy="refuse"（默认）时，
    需要钥匙而无钥匙 → 与今天一样抛 EncryptedDatabaseWithoutKeyError。
    这样 tests/、core/scripts/perf_baseline.py、profile_hotpaths.py 等
    14 处调用点（【读码】）一律不受影响；只有 run_forever 传 "wait"。"""
```

```python
# core/src/sora/ipc/server.py —— 让"装配完成后"能被外面换掉
class CoreContextHolder:                 # 新增；唯一被后置写入的新字段
    current: CoreContext | None

def create_ipc_app(holder: CoreContextHolder) -> FastAPI:
    ...                                   # 每个请求/每条消息取 holder.current
```

> **为什么用 holder 而不是原地改 ctx**：`tests/test_core_context_contract.py:133-146`
> 明确把"构造后写 ctx"限制在 `LATE_BOUND`/`SESSION_STATE`（各带理由）；
> 沿用同一 ctx 换 store 要登记约 40 条，等于把这条门禁变成橡皮图章。
> holder 只新增 **1** 处受控写入，且保留该门的原意。
> **代价要说清**：`create_ipc_app` 的签名变了（【读码】现在只被 `app.py:1060` 调用），
> 并且**已连接的 WS 必须迁移 emitter**（`ctx.add_emitter(_push)`，`ipc/server.py:412`）——
> 建议在 `CoreContext` 上加一个带注释的 `adopt_emitters(other)`，而不是去摸私有列表。

```python
# core/src/sora/app.py::run_forever —— 目标形状

pre = await preflight_store(data_dir=..., cache_dir=..., log_dir=...)
if pre.sealed:
    holder = CoreContextHolder()
    holder.current = sealed_context(pre, auth_token)   # 只有 paths + vault_service + health(=False)
    # 阻塞式解锁：unlock 成功即触发 complete()
    holder.current.on_vault_unlocked = complete
    ... 打印 SORA_CORE_READY（照 `app.py:1083-1088` 的形状）...
    ... 服务；等 complete() 把 holder.current 换成完整 ctx ...
else:
    paths, engine, applied = await finish_store(pre)
    holder.current = await assemble_runtime(paths, engine, applied, ...)  # 今天的 app.py:415-1060
```

`async def complete()` 的**精确顺序**（这就是"转换发生在哪一步"的答案）：

```text
complete():
  1. finish_store(pre)                    # ← 转换在这里，engine 仍未存在
       1a. apply_pending_conversion(paths, _db_key())   # backup.py:391
           （此时 pre.vault_service 已 UNLOCKED，_db_key() 可用）
       1b. 撤回规则：文件非加密 → set_db_key_resolver(None)  # app.py:291-294 原样搬过来
       1c. engine = await create_engine(paths.db_path)       # 现在才第一次建
       1d. apply_migrations / write_app_meta
  2. assemble_runtime(...)                # 建 39 个 store + RunController + ToolRuntime
  3. holder.current = full_ctx；迁移 emitter
  4. 启动 pumps / heartbeat / gateway     # app.py:1095-1118 原样搬过来
  5. emit 一条 vault.state（conversion_pending 现在为 false，last_conversion 可读）
```

**不可交换的两条次序**（沿用今天的实测结论）：

- `apply_pending_conversion` **必须早于** `create_engine`（【实测·文档】§6.161/§6.175：
  在活 engine 下替换文件会弄砖，且 `staged-conversion-boot` 三次启动断言了
  boot 2「既转换成功又 READY」）。`tests/test_conversion_boot_ordering.py:72-79` 继续守这条。
- `set_db_key_resolver(None)` **必须只有一处且早于 engine**
  （`tests/test_conversion_boot_ordering.py:82-105`）。搬进 `finish_store` 时**原样搬**，
  不要在新旧两处各留一份——那条测试的存在理由就是防止第二份把坏掉的第一份藏起来。

### 4.3 完成态与界面（必须一起改，否则"功能可用、界面说不可用"的旧缺陷会反向复发）

1. **`conversion_supported` 的语义要改**（【读码】`ipc/handlers/continuity.py:112-117`）。
   现在它把"下次启动会不会有钥匙"答成 `SORA_DB_KEY or mode == "convenience"`。
   修好之后隐私库**也会有**钥匙——只是要先输密码。故取值为
   `bool(SORA_DB_KEY) or mode in {"convenience", "privacy"}`，
   并把"隐私库需要在下次启动时解锁"作为**附带的说明**，而不是"不支持"。
2. **便利库的乐观判断要收紧**（顺带修 §6.180 自己记下的缺口）：
   `mode == "convenience"` 假设 DPAPI 一定能解开。更好的事实是
   **本次启动 `startup_unlock()` 真的到了 `unlocked`**（`vault_service.status().state`）。
   换用户/换机时 DPAPI 解不开（【读码】`continuity/vault.py:89-105`
   `"DPAPI unwrap failed (wrong user or corrupted blob)"`），此时报告应转为"做不到"。
3. **面板要改**（【读码】`shell/src/components/VaultPanel.vue:251-263`）：
   "隐私保险库 → 不支持"那段说明**作废**，替成"下次启动会请你解锁一次"。
   被作废的还有 `VaultPanel.vue:270-277` 那条"解锁只对当前会话有效"的 deferred 提示
   ——修好之后隐私库的 deferred 应当**不再出现**（或只在用户取消解锁时出现）。
4. **新增阻塞态 UI**：Core 在 sealed boot 时通过 `vault.status` 报告
   `startup_blocked: true`（新字段）+ `startup_block_reason`，壳渲染一个**独占的解锁屏**
   （不是 Settings 里的面板，也不依赖 `onboarding.state`——sealed 窗口里它是 `unavailable`）。
5. **`/health` 不要泄露保险库状态**：`ipc/server.py:355-367` 的 `/health` 是
   **未鉴权**的 loopback HTTP。sealed 的细节只放**已鉴权的 WS** `vault.status`；
   `/health` 最多报 `db_ok=false`（sealed 时）。

### 4.4 失败与回滚（逐条给结论）

| 情形 | 结论 | 依据 |
|---|---|---|
| 用户在解锁屏取消/一直不解锁 | Core 保持 READY + 阻塞态，**不建 engine、不装配**；**不做任何文件改动**。可退出。**结论：安全，但必须让"为什么起不来"出现在屏幕上**（否则就是从"响亮的拒绝"退化成"安静的卡住"） | 【读码】sealed 窗口内只读 vault 文件 |
| 密码错 | `VaultUnlockError` → `_last_error`（【读码】`vault_service.py:166-178`），留在阻塞态，可重试。**不改任何文件** | 【读码】 |
| 转换前崩溃 | 什么都没发生：标记还在、库还是明文。下次启动重新进入 sealed boot | 【读码】`backup.py:449-470` |
| **转换成功、标记未消费时崩溃**（`backup.py:508-524` 之间） | 库已加密 + 标记还在 → 下次启动：`backup.py:487-504` 的"看起来已加密"分支要求**用钥匙真的读出一张表**（`plaintext_conversion_is_readable`）才认账，认账后消费标记、报 `already_encrypted`。**结论：已处理，且不是"猜"**——它拒绝在无法读出时自称成功。**代价：用户要再输一次密码** | 【读码】`sqlcipher_driver.py:155-174` |
| **adopt 中途失败** | `adopt_converted_database` 在触碰活库**之前**先用钥匙证明候选可读（`sqlcipher_driver.py:246-259`）；归档在替换**之前**写（`:266-293`）；替换失败时把归档拷回（`:301-311`）。**结论：结构上是"先证明、再归档、后替换、失败回退"**。**但失败后的自动回拷不是原子的**，且 `backup.py:520-522` 只删候选文件——**若回拷本身也在中途被杀，"活库缺文件"这一瞬间没有任何守护**。这是**已记录的未测情形**（【实测·文档】`handoff-20260922-perf-polish.md` §6.182 第 6774-6777 行（对应切片 `conversion-failure-notice-readable-20261018.md`）明确写了"故意不写'数据未被改动'"），本设计**不假装**它安全，只把它列为 §5 风险 | 【读码】+【实测·文档】 |
| **替换成功、陈旧 sidecar 未删时崩溃** | 顺序是"先替换、后删 `-wal`/`-shm`"（`sqlcipher_driver.py:313-336`），理由是反过来会先毁掉未 checkpoint 的已提交行。**结论：这个窗口真实存在**——崩溃后新加密主文件旁留着**旧明文库的 -wal**；代码只能 `result["leftover_sidecars"]` 上报，下次启动**没有任何流程会再看它**（`sweep_converted_leftovers` 只扫 `.enc-candidate*`，`:342-359`）。**本设计不修它**，列为风险 + 需要一次 kill 测试 | 【读码】 |
| **必须失败时不落地** | 保持既有三态：`converted=False, deferred=True`（没试过）≠ `converted=False, deferred=False`（试了但坏了）。面板已有 `lastConversionFailed = converted === false && deferred !== true`（【读码】`VaultPanel.vue:55-57`，§6.181 修过） | 【读码】 |

### 4.5 「隐私保险库 + 已加密库会拒绝启动」——给出结论

**结论：在推荐设计下，这条拒绝对隐私库应当被"等待解锁"取代，但对便利库的一类情形必须保留。**

| 子情形 | 结论 |
|---|---|
| 隐私库 + 已加密库，用户知道密码 | **不再拒绝**：sealed boot → 输密码 → `_db_key()` 可用 → `create_engine` 打开加密库 → 装配 → 服务。**这就是今天做不到的那件事。** |
| 隐私库 + 已加密库，用户**忘了**密码 | 停在阻塞态；进程内**没有恢复路径**（VMK 只有密码包 + DPAPI 包，而 privacy 模式故意不读 DPAPI 包）。**必须**在屏幕上给出可执行的两条出路：用转换前归档 `backups/conversion-rollback/<db 名>`、或从备份恢复（`stage_restore`）。**不允许**板着脸只显示"锁着" |
| **便利库 + 已加密库，DPAPI 包解不开**（换了 Windows 用户/换机） | **必须继续拒绝启动**，而且理由要更准。`unlock()` 对 convenience 模式**只走 DPAPI**（`continuity/vault.py:255-258`），**密码参数在那里没有意义**——所以 sealed boot 会是一扇打不开的门。此时 `key_path_exists` 为假 → 返回**可读拒绝**。现行文案（`app.py:334-341`）说"两种保险库模式都一样"，**修好之后对隐私库已经不成立**，必须重写；并且应点名 `SORA_DB_KEY`（它是这条情形下唯一能在进程内打开数据的路径） |
| 无保险库 + 已加密库 + 无 `SORA_DB_KEY` | 同上：可读拒绝（进程内没有钥匙来源）。与今天一致 |
| 便利库 + 已加密库，DPAPI 可用 | 今天已能启动（矩阵第 4 行），**不变** |
| 明文库 + 无标记 + 隐私库（sealed） | `needs_key_now` 为假 → **不进 sealed boot**，行为与今天完全一致 |

**同时必须修改的既有测试**（它们的断言描述的是旧事实；改行为前必须先改它们并重新测量，
而不是让它们变红）：

- `tests/test_vault_matrix_verifier_bookkeeping.py:61-67`：断言
  `"privacy / already encrypted" == ("ENCRYPTED", False)`（**期望拒绝启动**）；
- 同文件 `:85-88`：断言**只有一例**期望拒绝——如果便利库那条改成拒绝，这里要重新划；
- `core/scripts/verify_vault_boot_matrix.py:43-55` 的 `EXPECT` 与 `:170-173` 的
  `refused_legibly` 判定；
- `tests/test_conversion_entrance_ui.py:50-68`（"隐私库 → 不给按钮"）；
- `tests/test_encrypted_db_without_key.py:70-91` 只在直接调 `create_engine` 时成立，
  `sealed_policy="refuse"` 默认值下**保持通过**。

---

## 5. 风险清单（全部未测量）

| # | 风险 | 说明 | 缓解 / 证伪 |
|---|---|---|---|
| R1 | **sealed 窗口里 IPC 大面积 unavailable** | 多数 handler 判空返回 `unavailable`，少数抛异常被 `handle_command` 兜成 `internal_error`（`ipc/server.py:336-349`）。壳若把它当故障，用户看到的是错误横幅而不是解锁屏 | 必须做**真渲染**验证（§6 V3）；并把 sealed 窗口允许的命令**白名单化**，其余命令返回一个明确的 `startup_blocked` code |
| R2 | **`/health` 无鉴权，可能泄露"有隐私库"** | `ipc/server.py:355-367` 在 loopback 上未鉴权 | sealed 细节只走 WS；`/health` 只报 `db_ok=false` |
| R3 | **崩溃窗口：替换成功、sidecar 未删** | §4.4 第 6 行。陈旧 `-wal` 会与新的加密主文件并存，而**下次启动没有任何流程查看它** | 需一次"在 replace 与 sidecar 删除之间 kill"的测试；可能需要一个启动期检测（无法从内容区分合法 WAL 与陈旧 WAL，**这是设计缺口**） |
| R4 | **adopt 中途失败后的自动回拷不是原子的** | `sqlcipher_driver.py:301-311` 的 `copy2(archived, live_path)` 中途被杀 → 活库可能不完整 | 已记录为未测情形；建议加"回拷失败"分支的显式上报（现在是 `pass`，`:308-309`） |
| R5 | **回滚归档是明文，且只保留最近一份** | 归档路径 `backups/conversion-rollback/<db 名>`（`backup.py:516`），内容是 checkpoint 后的**明文整库**（`sqlcipher_driver.py:266-293`）。用户以为"数据已经加密了"，而磁盘上留着一份**未加密的整库副本**，且**回滚归档不受保险库保护**。同时它**每次转换覆盖同名文件**，更早的回退点不存在 | **这是产品语义问题，不该由实现单方面决定**：至少要（a）在 UI 上说明存在明文归档，或（b）转换成功后按用户确认删除/加密归档。**本设计只记录，不擅自改** |
| R6 | **DPAPI 换用户/换机** | 便利库换用户 → `_dpapi_unprotect` 失败（`continuity/vault.py:89-105`）→ `startup_unlock` 记 `last_error` 并保持 sealed → 此时**加密库必须可读地拒绝**（§4.5）；**明文库 + 无标记仍照常启动**（不变） | `conversion_supported` 改用"本次是否真的解锁了"（§4.3 第 2 条），消掉 §6.180 记下的乐观偏差 |
| R7 | **隐私库的 DPAPI 包是个诱惑** | `create_privacy` 会写 `wrapped_vmk_dpapi`（`continuity/vault.py:222-229`），但不用于解锁。任何"启动自解锁"的实现都会把隐私库降级为便利库 | 在 `startup_unlock` 上固定一条测试：privacy 模式在**有可用 DPAPI 包**时也**必须**保持 sealed |
| R8 | **两个 VaultService 实例** | `open_store`（旧路径）+ `run_forever`（`app.py:407`）各一个；resolver 是单槽（`db.py:350-360`），后者覆盖前者。`open_store` 的实例**从不 `close()`**（它的 docstring 说关掉会撤 resolver，【读码】`vault_service.py:126-143`）。`open_store` 返回后该实例被 GC，注册的闭包却**可能仍指向它**——今天因为紧接着又被覆盖所以无害 | 推荐设计里干脆**只保留一个实例**：`preflight_store` 建的实例一路带到 `assemble_runtime`，把 `app.py:403-408` 的重复构造删掉。**这条是本设计顺带能收掉的技术债** |
| R9 | **`open_store` 的 14 处调用点** | 包括 `core/scripts/perf_baseline.py:352`、`profile_hotpaths.py:92`、多个测试。三元组返回值不能变 | 用 `sealed_policy="refuse"` 默认值（§4.2），并对该参数加一条"默认值必须保持 refuse"的测试 |
| R10 | **启动期改动影响启动性能门** | `startup.open_store_cold` 是 perf 指标（【实测·文档】handoff 第 183 行 = 167 条语句）。`preflight`+`finish` 切分后指标口径会变 | 改脚本前先读回断言（AGENTS.md 的测量纪律），并保持"冷启动语句数"口径可比 |
| R11 | **sealed boot 让"响亮拒绝"变安静** | 本仓库专门做过"所有启动拒绝都要到达操作者"的门（`verify_refusals_reach_the_operator.py`）。隐私库 + 加密库从 `exit=1` 变成"READY 但阻塞" | 必须：(a) 启动时 `logger.error` 一行点明原因与出路；(b) 屏幕上必须可见；(c) 用 **Tauri 的前 12 行 tail 窗口**（`core_process.rs:382`）能读到那句话来验证——**但只对被拒绝的进程有意义**，sealed boot 退出码是 0，所以真正的防线是屏幕 |
| R12 | **`confirm_plaintext_expiry` 的用户告知仍不完整** | 现在只要求调用方确认（`backup.py:350-388`），没有在 UI 上把那句话写给用户看（【实测·文档】`staged-conversion-wiring-20261018.md` 第 11 节）。加进 sealed boot 后，**用户会在"下次启动要输密码"和"便利库免密可开"之间混淆** | UI 文案必须分开讲：**谁需要密码解锁** 与 **转换后的文件在什么威胁模型下才算加密**（R5 同源） |

---

## 6. 验收方案：怎样才算证明它落了盘

**"写出"的定义**（必须是可判定的，不是"日志说成功"）：

```text
LANDED := 主文件头不再是 "SQLite format 3"    （header_is_plaintext_sqlite == False）
      AND 用钥匙能真的读出一张表                （plaintext_conversion_is_readable）
      AND 标记 pending-conversion.json 已消失    （conversion_pending == False）
      AND 重启后仍能以加密方式打开并跑完一轮对话  （第二次打开才是密码学不匹配暴露的地方）
      AND 表数与转换前一致                       （§6.175 用过 97 张表这个读数）
```

### 6.1 必须新增/修改的测试

| 文件 | 内容 | 为什么这条测试是必要的 |
|---|---|---|
| `tests/test_vault_boot_wait.py`（**新**） | 单测 `preflight_store`：四种出口（不需要钥匙 / 已有钥匙 / 需要且可解锁 / 需要且无路可走）**各一条**；断言 sealed 分支**不调用 `create_engine`**（用 monkeypatch 计数） | 这是本设计的核心不变量。没有它，"sealed 就是不建 engine"只是注释 |
| `tests/test_vault_conversion_lands_after_unlock.py`（**新**） | 真建隐私库 → 暂存标记 → 走 sealed boot → `Vault.unlock(password)` → 断言 §6 的 `LANDED` 五条**全部**；再断言 `last_conversion` 里 `converted=True, deferred=False` | 直接对着本缺陷：**"永远不落"必须被一个会在旧代码上红的测试固定住** |
| `tests/test_sealed_boot_never_autounlocks_privacy.py`（**新**） | privacy 模式在 **Windows 上确实存在可用 DPAPI 包**时，`startup_unlock()` 仍必须留在 sealed | 防 R7（把隐私库静默降级） |
| `tests/test_staged_conversion.py`（改） | 新增"钥匙来自**保险库**而不是显式参数"的用例（现有用例传的是 key 字符串） | 现有 8 项的钥匙都是显式给的，正好是这个缺陷能藏这么久的原因 |
| `tests/test_conversion_boot_ordering.py`（改） | 保留 `vault < conversion < engine`；**新增**断言"sealed 路径下 `finish_store` 里 `apply_pending_conversion` 早于 `create_engine`"，以及"撤回点仍只有一处" | 分函数后最容易发生的回归就是两处撤回 / 顺序颠倒 |
| `tests/test_vault_before_engine_ordering.py`（改） | `open_store` 默认 `sealed_policy="refuse"` 不变；新增 `"wait"` 下的行为断言 | 保护 14 处调用点 |
| `tests/test_encrypted_db_without_key.py`（改） | 保留现有 3 条（直接 `create_engine` 的语义不变）；**新增**：sealed_policy="refuse" 时隐私库 + 加密库仍拒绝，且新文案**不得**再声称"两种保险库模式都一样" | 旧文案在修好之后对隐私库是假的（§4.5） |
| `tests/test_conversion_entrance_ui.py`（改） | 隐私库分支从"不给按钮"翻成"给按钮 + 说明下次启动要解锁"；保留"不得说两种模式都做不到"的负对照 | 反向复发（功能可用、界面说不可用）是本仓库已经犯过一次的错 |
| `tests/test_vault_matrix_verifier_bookkeeping.py`（改） | 更新隐私两行的期望；**负对照改成**"期望拒绝启动的恰好是**便利库 DPAPI 不可用**那一行"（如果那行进了矩阵） | 现在的负对照会因为"不再有拒绝行"而变成真空 |
| `shell/e2e/vault-privacy.e2e.mjs` + `core/scripts/e2e_vault_privacy.py`（改） | 新增 PHASE：sealed boot **真渲染**（断言出现解锁屏、且**不出现**"Core 出错"横幅）；解锁后断言面板出现"转换已完成"而不是 deferred | §6.181 的教训：**读一段 v-if 链 ≠ 渲染它**；sealed 分支正是"只有看一眼渲染才能发现"的那类 |

### 6.2 必须新增/修改的验证脚本

| 脚本 | 改什么 | 输出标记 |
|---|---|---|
| `core/scripts/verify_vault_boot_matrix.py` | ① 新增 `"privacy / already encrypted, unlocked"`：启动到 READY → 通过 WS 发 `vault.unlock` → 断言最终 `ready` 且库可读；② 新增 `"privacy / conversion staged, unlocked"`：解锁后断言 `db=ENCRYPTED marker_left=False`；③ 现有 `"privacy / conversion staged"`（不解锁）应改为断言 **sealed/阻塞**而不是"照常明文启动"；④ `refused_legibly` 判定只在真正的拒绝行上保留 | `VAULT_BOOT_MATRIX_OK` |
| 同上，新增解锁能力 | 复用仓库里**已实测过**的 WS 契约：`--port 0`、从 `SORA_CORE_READY` 解析 port/token、`SORA_PACING=off`、**用 `reply_to` 关联回复**（照 `core/scripts/verify_converted_db_serves.py` 与 `privacy_restore_drill.py`；不要手搓猜协议——§6.175 第 10 节就是猜协议踩的坑） | 同上 |
| `core/scripts/verify_staged_conversion_boot.py` | 增加"隐私库 + 密码"的第 4 次启动 | `BOOT_CONVERSION_OK` |
| `core/scripts/verify_converted_db_serves.py` | 在**隐私库派生钥匙**（而不是 `SORA_DB_KEY`）下重跑同一套"一问一答 + `core.snapshot` 读回 + 第二次启动" | `CONVERTED_DB_SERVES_OK` |
| `core/scripts/verify_refusals_reach_the_operator.py` | **必须重新划场景**：sealed boot 让"隐私库+加密库"不再是非零退出，该场景会失去意义。改量 §4.5 里仍然拒绝的那条（便利库 DPAPI 不可用 / 无钥匙来源），并保留"栈行占比 ≤ 一半、必需短语命中、退出码非 0"的三条判据 | `REFUSALS_REACH_THE_OPERATOR_OK` |
| `core/scripts/verify_vault_conversion_crash_windows.py`（**新**） | 用注入的挂点（环境变量指定"在第 N 步之后 abort"——**只能测试用**）跑三个崩溃点：转换前 / 转换后标记未消费 / 替换后 sidecar 未删；每个都断言重启后的**可读性**与**是否需要人工介入** | `CONVERSION_CRASH_WINDOWS_OK` |

### 6.3 变异（每条设计断言都要能被杀死）

| 变异 | 期望被谁杀死 |
|---|---|
| 删掉 sealed 判定，直接建 engine | `test_vault_conversion_lands_after_unlock`（库仍是明文） |
| sealed 时仍然建 engine（建完不用） | 同上 + "不调用 create_engine"的计数断言 |
| 让 `startup_unlock` 对 privacy 试 DPAPI 包 | `test_sealed_boot_never_autounlocks_privacy` |
| 把撤回点复制成两份 | `test_the_exposure_rule_has_exactly_one_authority` |
| 把 `apply_pending_conversion` 挪到 `create_engine` 之后 | `test_the_engine_is_built_after_the_conversion_too` |
| 无钥匙时删掉标记 | `test_a_staged_request_without_a_key_is_kept_not_lost` |
| `conversion_supported` 写死 True / 写死 `bool(SORA_DB_KEY)` | `convenience_now_counts_as_supported` / `privacy_still_counts_as_unsupported`（两条都要按新语义重写，**并保留双向断言**） |
| 面板把 sealed 渲染成失败 | e2e 里"sealed 时不得出现错误横幅"那条 |
| 便利库 DPAPI 不可用时仍报 `conversion_supported=True` | 新增的"未解锁 → 不支持"断言 |

### 6.4 一条不能省的端到端判据

**"证明它落了盘"的最终判据必须是：在一个真实隐私保险库安装上，
用户点"下次启动时加密数据库" → 重启 → 输入密码 → **不重启**就继续用，
并且**加密文件里那句对话能被读回来**。** 中间任何一步用替身（手写 payload、
直接调 `open_store`、`SORA_DB_KEY` 代替保险库钥匙）都**不算**——

> 【实测·文档】`staged-conversion-wiring-20261018.md` 第 8 节：这条链第一次真实启动就被
> 自己的探针骗过一次（标记写到 `<data>/backups` 而实际是 `<root>/backups`）；
> 第 10 节：第一版 WS 客户端因为**猜协议**（漏 `SORA_PACING=off`、错认 `hello.ack`）
> 一直超时。

---

## 7. 诚实的未知项

**U1. sealed boot 窗口里壳到底渲染成什么样——完全未知。**
下面三条**全部未验证**（只有静态读码）：
① 壳在"Core READY 但 `onboarding.state` 返回 unavailable"时会不会卡在加载态；
② 已有 WS 连接在 `holder.current` 被替换后能不能继续收到事件（emitter 是否迁对）；
③ 用户解锁的那一刻，界面从"阻塞"到"完整"有没有可察觉的裂缝（装配是同步长任务，
可能让事件循环卡住——**装配耗时未测**）。
**证伪方式**：`shell/e2e` 里真渲染一次（§6.1 最后一行）。**在这条之前，
本设计的 UX 部分不能称为可行。**

**U2. `assemble_runtime` 抽出来之后，`run_forever` 里那些闭包/后置赋值
（尤其 `steps.set_emitter(ctx.emit)`（`app.py:697`）、
`steps.set_success_observer(...)`（`:701`）、`ctx.runs/ctx.tools/ctx.committer`）
有没有依赖"ctx 已经完整"这一前提——未逐一审查。** 只知道它们**晚于** `CoreContext(...)` 构造。


> **2026-10-19 已审计（`assemble-runtime-ctx-completeness-20261019.md`）**：逐项核对了
> `steps.set_emitter(ctx.emit)`、`set_success_observer(...)`、`ctx.runs/tools/committer`、
> `ToolRuntime(ctx.emit)` 与 `refresh_visibility()`：前两者只用构造时已存在的 `ctx.emit` / 独立
> 服务；observer 只在步骤完成时触发，而 heartbeat/gateway 在 `start_runtime`（assembly 返回之后）
> 才启动；后三者都在 return 之前赋值。**结论：没有闭包会在运行中看到半成品 ctx。** 新增 2 项测试
> （静态顺序 + 真实装配后 `ctx.runs/tools/committer` 非空、`steps._emit.__self__ is ctx`、
> observer 已接）。**U2 关闭。**

**U3. `holder` 迁移 emitter 的正确写法未知。**
`ctx._emitters` 是私有列表（`ipc/server.py:222`），连接的 `_push` 闭包绑定在
创建它的那次 `create_ipc_app` 调用上（`:405-412`）。**没有**读到一个现成的"迁移"API；
`adopt_emitters` 是本文的建议，不是现状。

> **2026-10-19 已关闭（`holder-emitter-swap-20261019.md`）**：S2a 已实现
> `CoreContextHolder.swap()`（把 previous 的 `_emitters` 逐个 `add_emitter` 到 current
> 后清空 previous；`add_emitter` 去重 ⇒ 幂等），S2b 的 `SealedBoot.complete()` 在生产调用；
> WS 读循环还每帧重读 `holder.current` 并惰性重挂作为第二层保障。设计里建议的
> `adopt_emitters` **不需要另造**。缺口是测试：原来只有 `.current =` 路径被覆盖，
> `swap()` 本身无测试；已补 2 项（swap 迁移/幂等 + open socket 下 swap），文件 5 passed。

**U4. 崩溃窗口没有实测。** §4.4 的三行崩溃结论全部是**读码推断**。
特别是"替换成功、sidecar 未删"这一窗口：**无法从内容上区分"陈旧 WAL"与
"新加密库的合法 WAL"**——这条我**没有**想到一个可靠的检测办法，
所以它既没有设计修复，也没有测试。

> **2026-10-19 实测更正（`conversion-crash-windows-measured-20261019.md`）**：三个窗口已用
> 测试专用挂点 + 真实 kill 测过（`CONVERSION_CRASH_WINDOWS_OK`）。**「替换成功、sidecar 未删」
> 这个状态在转换路径里不存在**：adopt 在 replace 之前必须先归档，归档前会
> `PRAGMA wal_checkpoint(TRUNCATE)` 并关闭连接，WAL 被截断/移除，所以崩溃时 sidecar 为 null。
> 头部确实无法区分（实测两者前 16 字节都是 `377f0682...`），但该窗口不需要区分。
> 边界：只覆盖唯一调用方（转换路径，`rollback_dir` 恒传）。

**U5. "转换后的库真的能跑一轮对话"只在便利库/显式钥匙下测过。**

> **2026-10-19 补测（`converted-db-serves-vault-key-20261019.md`）**：`verify_converted_db_serves.py`
> 现在跑 `env-key` 与 `vault-key`（便利库 DPAPI 派生钥匙，环境无 `SORA_DB_KEY`）两 case，
> 都完成「转换 → 起 WS 跑一轮 → 重启再跑一轮」，`CONVERTED_DB_SERVES_OK`；已注册 perf_all
> 的 vault 组件。**U5 关闭**（隐私库 sealed 路径的「解锁后服务同一轮」由 sealed boot 探针覆盖）。
【实测·文档】`staged-conversion-wiring-20261018.md` 第 10 节
（`CONVERTED_DB_SERVES_OK`）用的是 `SORA_DB_KEY` 路径；
**保险库派生钥匙下没有同样的读数**。

**U6. `startup_unlock()` 提前到 engine 之前是否依赖 engine 存在——仍未审查。**

> **2026-10-19 已审查（`vault-unlock-without-engine-20261019.md`）**：`startup_unlock()`
> 只读 vault 文件并返回 status，不 import/调用 engine，也不建库；便利库在**无 DB 文件**时
> 正常解锁并给出页面钥匙，隐私库无密码保持 sealed。新增 3 项测试（含「无副作用建库」与
> 源码不引用 engine 的静态断言）。**U6 关闭**；设计前提出错的地方没有出现。
这是 §6.178 自己留下的开放项，本文没有补。

**U7. 两个 VaultService 实例的状态不一致情形未知。** §6.178 遗留，本文只建议合并，
**没有测量**"第一个实例解锁后第二个实例再解锁"是否会出错。

**U8. 启动性能影响未测。** `preflight`/`finish` 切分后
`startup.open_store_cold`（【实测·文档】handoff 第 183 行）的口径与数值都会变；
sealed boot 多一次 IPC 往返。

**U9. `SORA_DB_KEY` 与保险库的优先级从未被产品化。**
【读码】`_db_key()` 是"先 resolver 后 env"（`db.py:367-371`），
而 `conversion_supported` 把 env 当作独立的存在理由。
两者不一致的后果（例如 env 设了但保险库先解锁，用哪把钥匙）**未设计也未测**
（§6.175 把它列为既存开放项）。

【2026-10-19 已实测并修掉工程半】**优先级仍是产品决策，但不再是静默的**：probe 实测
两来源并存且不同时 vault 钥匙胜出、env 被忽略且零日志（现改为每进程告警一次）；
「钥匙有、库加密、钥匙打不开」这条本来是无名 traceback（`DatabaseError`，36 帧，
真启动 112 行），现在是 `DatabaseKeyRejectedError`，Core 启动 4 行、末行即拒绝句子。
见 `key-source-conflict-20261019.md`。仍未做：**哪把钥匙该赢**（若文件是另一把加密的，
是否该自动回退到另一来源）。

**U10. 本文提出的所有备选方案的代价都是"读码 + 计数"，不是"实测工时"。**
特别是 §3.A 的"39 处 / 32 个文件"是**静态字符串计数**，
没有验证这 39 处是否**全部**需要在重建时被换掉
（例如某些 store 在 `ensure_schema` 之后可能不再查询）。

**U11. 回滚归档的明文副本问题（R5）没有解决方案，只有描述。**
"转换成功后删除或加密归档"与"保留最近一份可回退"直接冲突，
是产品决策；本文不擅自选。

**U12. 便利库 DPAPI 不可用这一情形从未被真实构造过。**
R6/§4.5 的那一格结论来自读码（`_dpapi_unprotect` 的异常路径），
**没有**在第二台机器/第二个 Windows 用户下实测过（仓库已记录"跨机恢复需第二台机器"）。

---

## 8. 参考

**源码（全部只读，未运行）**

- `core/src/sora/app.py` — `open_store` `:203-365`、`run_forever` `:368-1130`
- `core/src/sora/store/db.py` — resolver `:347-371`、`create_engine` `:374-466`、`dispose_engine` `:2964`
- `core/src/sora/store/backup.py` — `conversion_pending` `:337-347`、`stage_conversion` `:350-388`、`apply_pending_conversion` `:391-526`、`_record_conversion_outcome` `:529-554`、`apply_pending_restore` `:765-816`、`_live_db_needs_a_key_we_do_not_have` `:819-839`
- `core/src/sora/store/sqlcipher_driver.py` — `convert_plaintext_to_encrypted` `:95-152`、`plaintext_conversion_is_readable` `:155-174`、`adopt_converted_database` `:177-339`、`sweep_converted_leftovers` `:342-359`
- `core/src/sora/application/vault_service.py` — resolver 注册 `:101-124`、`close` `:126-143`、`startup_unlock` `:151-164`、`unlock` `:166-178`、`status` `:270-284`
- `core/src/sora/continuity/vault.py` — DPAPI `:89-105`、`create_convenience` `:197-212`、`create_privacy` `:214-247`、`unlock` `:249-279`、`vmk` `:330-333`、`database_dek` `:345-353`
- `core/src/sora/ipc/handlers/continuity.py` — `vault` `:25-118`、`vault_stage_conversion` `:244-269`、`HANDLERS` `:272-290`
- `core/src/sora/ipc/server.py` — `CoreContext` `:34-272`、`handle_command` `:330-349`、`create_ipc_app` `:352-433`
- `core/src/sora/ipc/handlers/onboarding.py` — 判空 `:24-25`
- `shell/src/components/VaultPanel.vue` — 入口与文案 `:206-281`
- `shell/src-tauri/src/core_process.rs` — env 白名单 `:17`、tail 窗口 `:382`、重启 `:707-726`

**测试与脚本**

- `tests/test_conversion_boot_ordering.py`、`tests/test_vault_before_engine_ordering.py`、`tests/test_encrypted_db_without_key.py`、`tests/test_staged_conversion.py`、`tests/test_conversion_entrance_ui.py`、`tests/test_vault_matrix_verifier_bookkeeping.py`、`tests/test_core_context_contract.py`
- `core/scripts/verify_vault_boot_matrix.py`、`verify_staged_conversion_boot.py`、`verify_converted_db_serves.py`、`verify_refusals_reach_the_operator.py`、`privacy_restore_drill.py`、`e2e_vault_privacy.py`

**切片文档**

- `privacy-vault-conversion-limitation-20261018.md`（§6.172）
- `convenience-vault-cannot-rescue-encrypted-db-20261018.md`（§6.177）
- `vault-before-engine-ordering-20261018.md`（§6.178）
- `conversion-supported-after-order-fix-20261018.md`（§6.180）
- `vault-boot-matrix-verifier-20261018.md`（§6.179）
- `staged-conversion-wiring-20261018.md`（§6.175）
- `rollback-archive-completeness-20261018.md`（§6.171）
- `privacy-vault-render-verified-20261018.md`（§6.181）、`conversion-failure-notice-readable-20261018.md`（§6.182）
- `handoff-20260922-perf-polish.md` §6.170–§6.183

---

## 9. 建议的实施切片（每片自带门）

| 片 | 内容 | 完成判据 |
|---|---|---|
| **S1** | 分出 `preflight_store` / `finish_store`，`open_store` 加 `sealed_policy`（默认 `refuse`）。**行为零变化** | 全套件绿；`verify_vault_boot_matrix.py` 七行读数与今天**逐字相同** |
| **S2** | 实现 sealed boot + `CoreContextHolder` + `complete()`；只覆盖 `conversion_pending` 这一条谓词 | 新增 `test_vault_conversion_lands_after_unlock` 绿；矩阵新增"privacy/标记+解锁 → ENCRYPTED"行绿 |
| **S3** | 扩展谓词到 `live_database_is_encrypted` 与 `restore_pending`；重写 §4.5 的拒绝文案与 `conversion_supported` 语义 | 矩阵"privacy/已加密+解锁"行绿；`verify_refusals_reach_the_operator.py` 场景重划后绿 |
| **S4** | 壳侧：阻塞式解锁屏 + 面板文案 + e2e PHASE | `e2e_vault_privacy` 真渲染绿；`test_conversion_entrance_ui` 按新语义绿 |
| **S5**（可选） | 合并两个 VaultService（R8）；崩溃窗口注入测试（U4/R3/R4） | `CONVERSION_CRASH_WINDOWS_OK` |

**S2 结束即可宣称"隐私库的转换能写入"**；S4 之前**不能**宣称"用户能用"——
这正是本仓库反复区分的那两件事。

---

## 10. 落地情况（2026-11-15 复核）

这一节只记录「设计里的东西后来是怎样落地的」，不改动上面的设计与读数。

**切片**：S1–S4 都已落地——`app.py` 有 `preflight_store`（`:358`）与 `finish_store`（`:484`），
`open_store` 的 `sealed_policy` 默认 `refuse`；sealed boot 的 S2b 行为、阻塞式解锁屏与
`e2e_vault_privacy` 的真渲染都在。**S5 只落了 R8 那一半**：`assemble_runtime` 复用
preflight 造的实例，只有「没有 vault 文件」时才在守卫之后补建一个，`run_forever` 里
一个都不建（`tests/test_sealed_boot_preflight.py::test_only_one_vault_service_is_built_per_boot`）；
崩溃窗口注入（R3/R4）仍未做。

**§6.1 拟的测试文件名与落地的不一样**——内容等价，落在这里：

| 设计里拟的 | 实际落地的 |
|---|---|
| `test_vault_boot_wait.py`（新） | `tests/test_sealed_boot_preflight.py`（S1：四种出口各一条，含「sealed 不建 engine」） |
| `test_vault_conversion_lands_after_unlock.py`（新） | `tests/test_sealed_boot_s2b.py`（含 `test_the_conversion_lands_when_the_unlock_precedes_the_engine`） |
| `test_sealed_boot_never_autounlocks_privacy.py`（新） | `tests/test_vault_lock_service.py::test_privacy_stays_sealed_until_password`（隐私库带 DPAPI 包装时 `startup_unlock()` 仍是 sealed） |

**§5 风险的处置现状**：

| 项 | 现状 |
|---|---|
| R1 真渲染验证 | 已做：sealed 模式 16 步含「the sealed window opens on the exclusive unlock screen」，2026-11-15 复跑全过 |
| R1 命令白名单 / `startup_blocked` 错误码 | 未做逐命令拒绝；`startup_blocked` 是 `vault.state` 上的报告字段（`app.py` 置 true、解锁后清掉），壳据此显示解锁屏（`useCompanion.ts:1330`） |
| R2 `/health` 不泄露保险库 | 已做：只回 `status` / `core_version` / `db_ok` / `providers` / `uptime_ms` / `sqlite_vec` / `model_profile` / `voice_profile` |
| R4 回拷失败显式上报 | 已做：`store/sqlcipher_driver.py` 该分支现在记警告，不再是 `pass` |
| R5 明文回滚归档 | 仍按「只记录、不擅自改」：转换成功后删除、删不掉记警告；「要不要保留明文归档」仍是产品语义决定 |
| R8 两个 VaultService | 已做（见上） |
| R3 / R6 / R9–R12 | 没有新读数，保持原文 |
