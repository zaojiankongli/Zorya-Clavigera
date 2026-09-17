---
feature: m0-vault-store
status: in-progress
updated: 2026-09-17
branch: m0-skeleton
commits: 
---

# M0 第二片：Vault + LocalObjectStore

## Report

## [S1] Problem

M0 要求建立隐私保险库与本地对象仓。当前骨架只有普通 SQLite 与空目录约定，没有 VMK 包装、锁定状态，也没有可恢复的对象写入协议。缺这两块，后续敏感资产、导出和加密缓存都没有落点。

## [S2] Design

### 路径布局（扩展 AppPaths）

在 `%LOCALAPPDATA%\Sora` 根下（或 `--data-dir` 同级 root）：

```text
data\          state.db, vault.json
objects\       sha256\ab\<hex>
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
- Privacy Lock：VMK 同时用 scrypt(password) KEK 包装；解锁需密码。
- 元数据文件：`data/vault.json`（schema_version, mode, wrapped keys, kdf params, key_version）。**不存明文密钥**。
- 状态：`sealed | unlocking | unlocked | locking`。
- 派生 Object DEK：`HKDF(VMK, info=object-store-v1)`，用于对象加密。

本片不做：SQLCipher 页加密、Windows Hello、备份 DEK 导出、空闲自动锁、密钥轮换 UI。

### LocalObjectStore

写入协议（可恢复）：

1. 流式写入 `staging/<op_id>.tmp`，同步 sha256 与 size
2. 校验 media_type/size
3. `object_operations=staged`
4. 原子 rename 至 `objects/sha256/xx/<hash>`（已存在则复用）
5. `object_committed`
6. SQLite 写 `assets` + `asset_references`
7. `metadata_committed`

敏感对象：staging 与 objects 均为 AES-GCM 密文（header: magic|version|nonce|ciphertext）。  
公开资源（未来 ResourceStore）本片仅预留目录，不加密强制。

删除：撤销 reference；无引用且超过保护期后删除对象文件（本片实现 `try_collect_garbage`，保护期默认 0 便于测试）。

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
