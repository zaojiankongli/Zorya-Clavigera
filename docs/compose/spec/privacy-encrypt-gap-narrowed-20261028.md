---
feature: 隐私库不加密数据库——从「修法未设计」还原成「少了一次调用」
status: 已定位到最小缺口（未改产品代码；修复属产品决策）
updated: 2026-10-28
---

# P-301 隐私库不加密：缺口被缩到一行调用

## 1. 为什么动这条

P-300 的边界里写着「忘记密码后的恢复路径仍没测」。去跑 `privacy_restore_drill.py`，
它报：

```
[FAIL] live_db_is_encrypted ← state.db = PLAINTEXT
[FAIL] restore_deferred_while_sealed ← marker consumed while sealed
PRIVACY_RESTORE_DRILL_FAIL
```

这不是新缺陷，是 `privacy-vault-does-not-encrypt-20261017.md` 记录的已确认未修缺陷：
**用户设了隐私密码，磁盘上还是明文**。

## 2. 那份文档说「修法未设计」，我把它缩窄了

§8 列了四个语义问题，其中第一个是硬约束：**已存在的明文库必须被转换，不能只是开始
要密钥**（天真修法实测 `file is not a database` → 开不了机）。

但 P-298 已经证明：**暂存了转换标记的隐私库，解锁之后转换确实会落地**。
于是问题变成可以测量的窄问题：

> 如果缺的只是 `set_vault` 时没调用 `stage_conversion`，那么**手动暂存**之后建隐私库，
> 重启解锁应当得到 CIPHERTEXT。

## 3. 实测

探针 `core/scripts/probe_privacy_encrypt_gap.py`（真 Core、真 WS、三次启动）：

```
after boot1:            db=PLAINTEXT
stage_conversion:       {'staged': True, 'restart_required': True}
after vault created:    db=PLAINTEXT        <- 缺陷现场
after unlock:           {'unlock_error': None, 'state': 'unlocked'} db=CIPHERTEXT
PROBE_ONE_MISSING_CALL
```

**结论：链路是通的。** 缺口不是「转换在隐私库下不工作」，而是
**`OnboardingService.set_vault(mode=privacy)` 从不调用 `stage_conversion`**。

读代码确认（`application/onboarding.py:153-169`）：`set_vault` 只做
`create_privacy(password)` + `_save(state=VAULT_READY)`，**没有任何加密动作，
也没有写转换标记**。

## 4. 所以这份文档的结论要改，但缺陷**仍然没修**

| 原来的说法 | 现在的证据 |
|---|---|
| 「修法未设计」 | **修法的第一半已设计并实测**：暂存转换 + 重启解锁 = 密文 |
| 「转换在隐私库下不可行」 | **可行**，P-298 与本片各证一次 |
| 「privacy 库不会加密」 | 仍然为真——**设库那一刻没有暂存转换** |

**为什么我仍然不修**（这是有意的克制）：

1. `set_vault` 是**首次安装**路径。在这里自动暂存转换，等于让「安装完成」与「下一次
   启动才加密」耦合——用户可能永远不重启，于是界面说「已加密」而磁盘仍是明文。
2. §8 第 1 条的硬约束没变：**已存在的明文库转换有断电窗口**（半加密文件是最难恢复的
   状态）。自动暂存把用户放进那个窗口，而不告诉他。
3. 要不要在设库时**同步转换**（而不是暂存）是**产品决策**：它会要求用户等待、要求
   界面解释「正在加密你的数据库」，并在失败时给出可操作的出路。

## 5. 这一片交付了什么

- 一个**可复跑的探针**，证明缺口是一行调用而不是一条断链；
- 一条精确的**修复入口**：`set_vault` 里缺 `stage_conversion(paths, confirm_plaintext_expiry=True)`；
- 一个**没有被假装修掉**的缺陷：`privacy_restore_drill.py` 仍然如实报红。

## 6. 边界

- **没有改任何产品代码。** 探针随用随跑，未进门禁。
- **只测了「暂存 → 重启 → 解锁」这一条顺序**：同步转换、转换中断电、`-wal` 里的明文页
  （§8 第 2 点实测过「明文在 `-wal` 而不在主库」）**都没重测**。
- **没有验证修复后的用户体验**：设库时若同步转换，用户要等多久、失败怎么说，**未设计**。
- **`privacy_restore_drill.py` 仍不在门禁里**：这是本片没解决的另一半（它会让 `--quick`
  永久红，而正确的做法是先有「已知失败」的表达方式，那是门禁框架变更，不应顺手加）。