---
feature: m0-vault-store
status: delivered
updated: 2026-09-17
branch: m0-skeleton
commits: ed8577afed2640a76f22f1771c0a9238d0dfcc28..5411644ef9b732a159db7ce1688788713f57fe7d
---

# M0 第二片：Vault + LocalObjectStore

## Report

**What was built** — 在既有 Core 骨架上落地隐私保险库与本地内容寻址对象仓。`AppPaths` 扩展为完整 Sora 根布局；Vault 支持 convenience（Windows DPAPI current-user）与 privacy（scrypt+AES-GCM）两种模式，状态机 sealed/unlocking/unlocked/locking，sealed 不暴露 DEK。LocalObjectStore 以 `sha256:` / `sha256e:` 区分明文与敏感对象，staging → 原子提交 → 资产元数据状态机；GC 仅在无其他 active 资产共享同一 `object_key` 时删除字节。迁移 `0002_assets` 建立 assets / asset_references / asset_variants / object_operations。

**Verification** — 在 `core/` 下：
- `uv run ruff check src ../tests`：PASS
- `uv run pytest -q`：PASS（22 passed）
- 关键回归：同内容 public/sensitive 路径隔离；共享 key GC 保留 sibling；敏感对象磁盘非明文

**Journey log**
1. 初版 GC 只看单资产引用，会误删共享 CAS 字节 → 改为检查同 key 的其他 active 资产。
2. 初版同内容 public/sensitive 共用一条明文路径 → 拆成 `plain/` 与 `enc/` 两棵树 + 不同 object_key 前缀。
3. `sha256e:` 必须先于 `sha256:` 判断，否则前缀被误匹配。
4. Privacy Lock 的「同时 DPAPI wrap」按架构应双包装，本片仅 password wrap；记为后续增强。

## [S1] Problem

M0 要求建立隐私保险库与本地对象仓。当前骨架只有普通 SQLite 与空目录约定，没有 VMK 包装、锁定状态，也没有可恢复的对象写入协议。缺这两块，后续敏感资产、导出和加密缓存都没有落点。

## [S2] Design

### 路径布局（扩展 AppPaths）

在 `%LOCALAPPDATA%\Sora` 根下（或 `--data-dir` 同级 root）：

```text
data\          state.db, vault.json
objects\       plain\sha256\ab\<hex>
               enc\sha256\ab\<hex>
resources\     packs\...
cache\
staging\       <operation-id>.tmp
backups\
logs\
```

`AppPaths` 增加 `root` / `objects` / `resources` / `staging` / `backups`；`data` 仍为 `root/data`。

### Vault

- 算法：AES-256-GCM（`cryptography`）。
- VMK：32 字节随机；明文仅在 `unlocked` 内存中持有。
- Convenience：VMK 用 Windows DPAPI current-user 包装。
- Privacy Lock：VMK 用 scrypt(password) KEK 包装；解锁需密码（本片未做同时 DPAPI 双包装，记为后续）。
- 元数据文件：`data/vault.json`（schema_version, mode, wrapped keys, kdf params, key_version）。**不存明文密钥**。
- 状态：`sealed | unlocking | unlocked | locking`。
- 派生 Object DEK：`HKDF(VMK, info=object-store-v1)`，用于对象加密。

本片不做：SQLCipher 页加密、Windows Hello、备份 DEK 导出、空闲自动锁、密钥轮换 UI。

### LocalObjectStore

对象键按加密类别区分，避免同内容 public/sensitive 共用一条明文路径：

- 明文：`sha256:<hex>` → `objects/plain/sha256/xx/<hex>`
- 敏感：`sha256e:<hex>` → `objects/enc/sha256/xx/<hex>`（AES-GCM 密文）

写入协议（可恢复）：

1. 流式写入 `staging/<op_id>.tmp`，同步 sha256 与 size
2. 校验 media_type/size
3. `object_operations=staged`
4. 原子 rename 至对应加密类路径（已存在则复用）
5. `object_committed`
6. SQLite 写 `assets` + `asset_references`
7. `metadata_committed`

GC：仅当同一 `object_key` 上没有其他 `active` 资产时才删除字节；引用按资产维度，对象按 key 共享。

### 迁移 0002

新增表：

- `assets`, `asset_references`, `asset_variants`（空实现可只建表）
- `object_operations`

### 接口

```python
class Vault:
    create_convenience() / create_privacy(password)
    unlock(password=None) -> None
    lock() -> None
    state: VaultState
    object_dek: bytes  # unlocked only

class LocalObjectStore:
    put_bytes(data, *, media_type, sensitivity, owner) -> AssetRef
    open(object_key) -> bytes
    delete_reference(asset_id, owner)
    try_collect_garbage() -> list[str]
```

IPC：本片不扩展 WS 命令；库能力由测试与后续应用层调用。

## [S3] Out of Scope

- SQLCipher / 数据库页加密
- S3ObjectStore、ResourceStore 打包
- 备份/恢复演练、导出包
- 壳/UI 锁定交互
- Provider 上传与远端删除

## Tasks

- [x] T1: 扩展 AppPaths 与 vault.json/对象目录 — acceptance: `ensure()` 创建 data/objects/staging/resources/backups/logs/cache (covers: S2)
- [x] T2: Vault convenience + privacy + AES-GCM — acceptance: 创建/解锁/锁定；错误密码失败；sealed 不暴露 DEK (covers: S2; depends: T1)
- [x] T3: LocalObjectStore 写入协议与资产元数据 — acceptance: put/get 往返；去重；敏感对象磁盘非明文；操作状态到 metadata_committed (covers: S2; depends: T1, T2)
- [x] T4: 测试与 ruff — acceptance: `uv run pytest` 全绿；`uv run ruff check` 通过 (covers: S2; depends: T3)
