---
feature: 对象仓的读路径：能解密、锁定时拒绝、篡改必报
status: done
updated: 2026-10-28
---

# P-303 加密对象能不能读回来，以及它会不会骗人

## 1. 起点

P-302 量到敏感对象写入是 AES-GCM 密文（`plaintext_on_disk: false`），但**没量读路径**。
三件事因此悬着：

1. `open_bytes` 真能解密回原字节吗？
2. 库**锁着**的时候，读是拒绝，还是悄悄把密文当数据返回？
3. **翻转密文里一个字节**，会失败还是返回一份坏数据？

第 3 条是关键：它区分「加密了」与「加密了并且可信」。

## 2. 读数

探针 `core/scripts/probe_object_read_path.py`（隐私库 + 写入 30 字节中文）：

```
1) read_back:      {"matches": true, "bytes": 30}
2) sealed_refuses: {"refused": true, "error_class": "ObjectStoreError",
                    "error": "vault sealed; cannot access object store"}
3) tamper_detected:{"detected": true, "error_class": "VaultUnlockError",
                    "error": "authentication failed"}
PROBE_OBJECT_READ_OK
```

| 检查 | 结论 |
|---|---|
| 解密回原字节 | ✓ 30 字节原样 |
| 锁定时读取 | ✓ **拒绝**（不是返回密文） |
| 篡改一个 bit | ✓ **检测到并拒绝**，没返回坏数据 |

**第 3 条是这一片最重要的产出**：AES-GCM 的认证标签真的在起作用。加密的对象不是
「看着像密文」，而是**改一个字节就读不出来**。

## 3. 一个命名债（行为正确，类型名不准确）

篡改时抛的是 **`VaultUnlockError("authentication failed")`**，而不是 `ObjectStoreError`。
读 `continuity/vault.py:138-145` 才明白：`decrypt_aead` 是**通用解密原语**，
它用 `VaultUnlockError` 表示「密文认证失败」——这个名字在**解锁语义**下是对的，
在**对象被篡改**的语义下是误导。

**为什么我不改**：

- `VaultUnlockError` 有 **15 处引用**（`continuity/__init__.py` 导出、`vault_service`、
  `onboarding` 都按它捕获）。
- 它是**行为正确**的：调用方按 `VaultError` 捕获，不会漏；改的只是名字。
- 改它需要一个新的 `AEADError` 或 `ObjectCorruptError`，并逐处复核捕获宽度——
  **那是重构，不是这一片的任务**，而且会影响 15 处我没量的调用点。

**如实记录为命名债**：`decrypt_aead` 的认证失败借用了「解锁失败」的类型。

## 4. 边界

- **只测了一个对象、一次读写**：大对象（>1MB）、并发读、删除后再读**没测**。
- **只测了「锁着就拒绝」**：没测「锁定瞬间正在读」的竞态。
- **篡改只翻了一个 bit**：截断、整体替换、换 key 的 AAD **没测**。
- **命名债没修**（见 §3），也**没有为它加测试**——它现在是一句文档，不是一道门。
- **无真机**：全部进程内。