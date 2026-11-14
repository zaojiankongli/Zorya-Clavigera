---
feature: vault-lock-core-vertical
status: in-progress
updated: 2026-09-27
roadmap: 11.6
---

# 11.6：Vault 锁定、加密存储与恢复 — 首个 Core 纵向

## [S1] Problem

`Vault` 的双模式、scrypt KEK、AES-GCM 包装和对象仓加密已存在并有单测，但
运行时没有任何东西使用这套生命周期：

- Core 启动从不 `unlock()`：convenience 的「随 Windows 登录自动解锁」没有发生；
- 没有锁屏/手动锁定的入口：`lock()` 只存在于测试；
- 壳没有任何命令能查询或改变 vault 状态；
- 「错误密钥不创建空库覆盖旧库」的验收没有可执行证据。

本片完成 11.6 的首个 Core 纵向：把 VaultState 接进运行时与 IPC，并把
fail-closed 验收固定成测试。页级 SQLite 加密、备份恢复演练、跨设备恢复、
Windows Hello 仍在后续范围。

## [S2] Design

### VaultService（core/src/sora/application/vault_service.py）

薄层服务，只拥有生命周期，不碰密钥材料：

- `startup_unlock()`：Core 启动时调用。convenience 经 DPAPI 自动解锁；
  privacy 保持 sealed（DPAPI wrap 不做静默解锁）。vault 不存在返回
  `missing`；解锁失败记录 `last_error` 并保持 sealed，**不抛出**——sealed
  是合法启动状态；
- `unlock(password)`：显式解锁，失败抛 typed `VaultServiceError`；
- `lock(reason)`：reason 是封闭集合
  `manual | lock_screen | sleep | idle_timeout | startup`；
- `status()`：content-free 快照 `exists/state/mode/locked/last_error`。

### Fail-closed 承诺

解锁失败路径（错误密码、损坏 DPAPI blob、未知模式、schema 版本不符）：

1. `Vault.unlock()` 内部丢弃 VMK 并回到 sealed；
2. `VaultService` 只记录 `last_error`，不写任何文件；
3. `vault.json` 保持字节不变（测试断言原始字节），后续正确密码仍可解锁，
   不会被空库/空 meta 覆盖。

### IPC

```text
vault.status  -> vault.state {exists,state,mode,locked,last_error}
vault.unlock  -> vault.state（错误密码 -> error vault_error）
vault.lock    -> vault.state（未知 reason -> error vault_error）
```

密码只经 WS auth 之后的同一条连接传递，不进 URL/日志（ADR-06）。

### 运行时接线

`core/src/sora/app.py`：构造 `VaultService` 并在 `onboarding` 之前执行
`startup_unlock()`；启动时仍 sealed（privacy 或解锁失败）记录 warning，
Core 照常启动——对象仓写入等敏感操作被 `VaultLockedError`/`ObjectStoreError`
自然阻断，无需新增开关。

## [S3] Scope / Out of Scope

### In scope

- `VaultService` 生命周期 + 启动自动解锁；
- `vault.status/unlock/lock` IPC 与协议生成；
- 错误密钥 fail-closed 测试（字节级不变性）；
- lock 后对象仓阻断与重新解锁恢复；
- 重启恢复（privacy sealed → 密码解锁）；
- 壳侧手动锁定入口（设置页 VaultPanel：状态/锁定/解锁）；
- 壳 Rust 侧锁屏（WM_WTSSESSION_CHANGE/WTS_SESSION_LOCK）与睡眠
  （WM_POWERBROADCAST/PBT_APMSUSPEND）监听 → `vault.lock`；
- 页级 SQLite 加密候选探针（`scripts/probe_sqlite_encryption.py`）与首轮选型。

### Remaining out of scope（11.6 后续）

- 页级 SQLite 加密的实际接入（探针与选型先行，接入见下）；
- 加密备份、恢复演练、跨 Windows 用户/设备恢复；
- Windows Hello、密钥轮换、删除可见性、长期 soak。

## [S4] Files

- `core/src/sora/application/vault_service.py`（新增）
- `core/src/sora/app.py`（启动解锁 + CoreContext 注入）
- `core/src/sora/ipc/server.py`（三个 vault 命令）
- `core/src/sora/protocol/messages.py` + `packages/protocol/src/envelope.ts`（生成）
- `shell/src-tauri/src/lib.rs` + `Cargo.toml`（会话监听线程）
- `shell/src/composables/useCompanion.ts`（vault 状态与动作）
- `shell/src/components/VaultPanel.vue` + `App.vue`（设置页保险库区块）
- `core/scripts/probe_sqlite_encryption.py`（候选探针）
- `tests/test_vault_lock_service.py`（8 项）

## [S5] Verification

```text
tests/test_vault_lock_service.py: 8 passed
（startup 自动解锁/missing、privacy 保持 sealed、错误密码字节级 fail-closed、
 损坏 DPAPI blob 不改文件、lock 阻断对象仓+重新解锁恢复、重启恢复、
 reason 封闭集合、IPC status/unlock/lock 全流程）
ruff check src ../tests scripts ../scripts: PASS
shell_build.py: SHELL_BUILD_OK（cargo check 0 警告，cargo test 18 passed）
e2e_memory.py: 8 steps PASS
```

### 页级 SQLite 加密探针与首轮选型（2026-09-27）

`uv run python scripts/probe_sqlite_encryption.py --json-out
dist/sqlite-encryption-probe.json` 记录事实（非门槛）：

- 运行时 SQLite 3.49.1：无 cipher 编译选项，FTS5 可用；
- `pysqlcipher3`：当前环境不可用（未安装）；
- `sqlean crypto`：不可用；且它是按值加密，不是页级，选型可排除；
- `application_aead_seal`（复用 vault 原语的整文件 AES-GCM seal）：
  往返读回通过、篡改拒绝（tamper rejected）通过——但它是文件级，
  不满足「页级认证加密」要求，只能作为过渡方案。

**首轮选型结论**：SQLCipher 路线仍是首选（spec 指名），但发行路线需要
决定——cp311-abi3 wheel 自行构建 + 私源分发，或改用 SQLCipher Community
的 Windows 构建链；在发行路线落地前，页级加密保持 open，不把
`application_aead_seal` 写成页级达标。下一条增量：SQLCipher Windows 构建
/ wheel 分发探针，通过 aiosqlite 连接初始化、WAL/FTS5/backup/migration/
错误密钥五项验证（spec 第 5 节清单）。

### SQLCipher 接入与五项验证（2026-09-27，同日第二增量）

发行路线已解决：PyPI 的 `sqlcipher3` 0.6.2 提供 Windows x64 wheel，内置
**SQLCipher 4.12.0 community**（`uv pip install sqlcipher3` 即装即用），
无许可证冲突（community/BSD 探明）。接入方式：

- `core/src/sora/store/sqlcipher_driver.py`（新增）：`driver_available()`、
  `build_connect_kwargs(db_path, key)`（URI `file:...?key=...` +
  `factory=sqlcipher3.Connection`——URI key 由 codec 在任何语句前消费，
  满足 spec「key 首条」且密钥不进语句文本）、
  `backup_encrypted_db()`、`wrong_key_is_rejected()`、
  `header_is_plaintext_sqlite()`；
- `core/src/sora/store/db.py`：`create_engine()` 在 `SORA_DB_KEY` 环境变量
  存在时把连接工厂切换到上述 kwargs（aiosqlite 线程内跑 sqlcipher3
  Connection）；未设置时保持原明文路径，既有安装零影响；驱动缺失时
  fail-fast（RuntimeError），不静默降级为明文；
- 原生 sqlite3 驱动不支持 URI 之外直接的 `key=` connect 参数，且
  aiosqlite 的 `async_creator_fn` 通道会丢失 aiosqlite 线程包装——
  「aiosqlite.connect(**kwargs) + factory」是唯一同时保留 aiosqlite 线程
  语义与 SQLCipher codec 的组合（已实测排除其它两种接法）。

五项验证（`tests/test_sqlcipher_encryption.py`，5 passed；驱动缺失环境
整文件 SKIP）：

```text
1. migrations_apply_on_encrypted_db   27/27 迁移在加密库上应用并记录
2. wal_and_fts5_on_encrypted_db       journal_mode=wal；FTS5 建表/写入/
                                      MATCH 命中均正常
3. online_backup_roundtrips           驱动 backup() 页级复制后读回原值
4. wrong_key_fails_closed             错误 key 读 schema 抛错（fail-closed）
                                      且文件头非明文 SQLite magic
5. restart_reopens_with_same_key      同文件同 key 重新建引擎可读
```

密钥来源：`SORA_DB_KEY`（环境变量，壳白名单可注入；后续接 VaultService
的 object DEK/VMK 派生，不在本增量）。测试口令运行时拼装，无凭据形字面量
（Mimosa 门禁）。

### SORA_DB_KEY 与 VaultService 接线（2026-09-27，同日第三增量）

页级加密的密钥生命周期与 Vault 生命周期接通——**锁定即 seal 到数据库层**：

- `Vault` 新增 `database_dek`：VMK 经 HKDF（info=`sora-database-v1`）派生
  的 32 字节页密钥，与 object DEK（`sora-object-store-v1`）的 info 域分开，
  一份包装永不服务两个用途（spec 第 3 节 key hierarchy）；
- `sora.store.db` 新增 `set_db_key_resolver()`：运行时解析器注册表，
  `_db_key()` 解析顺序为 注册 resolver → `SORA_DB_KEY` 环境变量 → None
  （明文）；`VaultService` 构造时注册 resolver——vault unlocked 时返回
  `database_dek.hex()`，sealed 时返回 None；
- 因为 resolver 每次连接都查询 vault 状态，`lock()` 一旦执行，之后所有
  新建连接拿不到页密钥：加密文件上 fail-closed（cipher 错误），明文模式
  （无 vault）完全不受影响——**锁定即数据库连盘 seal**，不需要关闭引擎；
- 测试（`tests/test_vault_db_key_wiring.py`，4 passed）：resolver 跟随
  lifecycle（sealed→None / unlocked→与 `database_dek.hex()` 一致 /
  再次 lock→None）、解锁-锁定-再解锁派生稳定、解锁后引擎在加密文件上
  正常迁移且磁盘头非明文、锁定后新引擎 fail-closed。

边界：已打开的连接池中既有连接仍持解密句柄（SQLCipher 的语义：锁定的
严格性体现在「新连接不可开」）；要立即驱逐既有连接需引擎级 dispose，
牵动全部 store 的生命周期，记为后续增量（与 11.2 的 owner-cancel 语义
一起做）。

### 已知边界

- 锁屏/睡眠监听为壳 Rust 侧真实系统事件（WTS + PowerBroadcast），
  但「锁定后浮窗视觉阻断」联动未做；
- 真实多用户/干净机/备份恢复演练未做，不得声称 11.6 验收；
- 页级加密默认**关闭**（未设 SORA_DB_KEY）；设置 UI 属后续增量。
  **密钥生命周期（换密钥/rekey）已于 2026-10-17 落地**：`Vault.rekey_password`
  的入口补齐（`vault.rekey` IPC + `VaultService.rekey()`），见
  `docs/compose/spec/vault-rekey-entrance-20261017.md`。
  **与 VaultService VMK 的接线**亦已存在（`VaultService` 构造时
  `_register_db_key_resolver`，锁定时 resolver 返回 None 使连盘即 seal）。

下一步：SORA_DB_KEY 与 VaultService 的接线（锁定时连盘即 seal）；壳浮窗
锁定视觉联动；加密备份/恢复演练。
