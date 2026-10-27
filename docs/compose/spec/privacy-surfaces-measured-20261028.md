---
feature: 隐私库到底保护了什么：对象仓是真加密，备份包跟着源走
status: 已测清（两个面都有读数；一处差点被我误报成缺陷）
updated: 2026-10-28
---

# P-302 隐私库的另外两个面：对象仓与备份包

## 1. 问题从哪来

`privacy-vault-does-not-encrypt-20261017.md` §8 第 2 点提出三个面，只答了一个（`-wal`）：

> 开了隐私模式之后，`state.db` 之外的东西呢？`state.db-wal`、**对象仓**、
> `config/provider-env.json`、**备份包**。

`-wal` 已测（明文在 `-wal` 而不在主库）。**对象仓与备份包至今没有读数。**
这一片补这两个。

## 2. 对象仓：真加密了

探针 `core/scripts/probe_privacy_surface.py`，隐私库 + 写入一条敏感内容：

```
objects: {
  "key_prefix": "sha256e",
  "sensitivity": "sensitive",
  "encryption_state": "aes_gcm",
  "path": "objects/enc/sha256/94/944e71fd...",
  "plaintext_on_disk": false
}
```

**`plaintext_on_disk: false`**，路径在 `objects/enc/`，`encryption_state=aes_gcm`。
对象仓**确实按 sensitivity 加密**（`objects.py:93` 的 `encrypt = sensitivity != PUBLIC`，
默认 `SENSITIVE`）。

这条是好消息，也是它第一次有读数：**§8 担心的对象仓没有被泄漏。**

## 3. 备份包：跟着源走，所以我的探针读数**不是缺陷**

探针读到：

```
backup: {"file": "state-20261027T180335Z.db",
         "plaintext_on_disk": true,
         "is_plaintext_sqlite": true}
```

**第一眼像第二个泄漏。** 但先读 `create_backup`（`backup.py:226`）：

```python
out = _connect(dest, encrypted=_is_encrypted_connection(src))
```

**备份继承源库的加密状态。** 我的探针造的是**明文源库**（`db=False`，库是探针新建的），
所以「明文源 → 明文备份」是**正确的预期行为**，不是泄漏。

而且这条性质本来就有实现 + 测试 + 变异覆盖：
`backup-encrypted-db-20261017.md` §4 记录 MUT1（把目的地改回裸 `sqlite3.connect`）被杀，
失败形态是 SQLCipher **拒绝**把加密库备份进明文连接——**驱动层也拦着**。

> **我差点把「符合设计的读数」报成缺陷。** 差一点做错的判断是「备份是明文 → 泄漏」，
> 而正确答案是「**源是什么，备份就是什么**」。

## 4. 所以这一片真正的产出

| 面 | 读数 | 判定 |
|---|---|---|
| `state.db` | PLAINTEXT（P-301） | **真缺陷，未修** |
| `state.db-wal` | 明文在 `-wal` | 已记录（§8 第 2 点） |
| **对象仓** | `aes_gcm` / `objects/enc/` / 无明文 | **已加密 ✓** |
| **备份包** | 跟随源库 | **设计正确；我的探针造的是明文源** |
| `config/provider-env.json` | 密钥类走 DPAPI | 未测（本片边界） |

**结论：隐私库泄漏的那一面，仍然只有 `state.db` 本身（以及它的 `-wal`）。**
对象仓是好的；备份包的行为是对的。这让 P-301 的结论更精确：
**缺口集中在数据库本体，不是「隐私库什么都没做」。**

## 5. 边界

- **备份包已补跑加密源那一格**：`uv run pytest ../tests/test_backup_encrypted.py` → **11 passed**，含 `test_the_backup_file_stays_encrypted` 与 `test_an_encrypted_backup_restores_readable_content`。所以「加密源 → 加密备份」本片**亲自跑过**，不再只是引用既有覆盖。~~备份包只在「明文源」上测过~~（下面这条原边界作废）
  与变异覆盖，但**我没有亲自跑**）。
- **没有测 `config/provider-env.json`**：密钥类走 DPAPI 是有代码依据的，但不是本片读数。
- **没有测对象仓的读取路径**（能不能解密回来）：只验了落盘无明文。
- **探针没进门禁**：它依赖手动建库，且写盘行为不幂等，接门需要先设计场景。
- **无真机**：全部进程内，不涉及界面。