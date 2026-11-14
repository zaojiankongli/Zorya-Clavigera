---
feature: sealed-boot-s1-store-preflight
status: S1 落地（纯切分 + 单实例 VaultService）；8 项测试；变异 8/8；boot matrix 七例不变
updated: 2026-10-19
baseline: HEAD 0ad238c（工作树含并发切片的改动）
---

# 隐私库转换（S1）：把"开店"分成"判定"与"完成"

## 1. 为什么先做这一片

`docs/compose/spec/privacy-vault-conversion-design-20261019.md` 把"**隐私保险库下暂存的转换永远不写磁盘**"
这条长期遗留分成 S1–S5。S1 的定义是：**分出 ``preflight_store`` / ``finish_store``，
``open_store`` 加判定，行为零变化**——设计要的下一步（S2 sealed boot）必须建立在
"engine 还没建之前有一个可以停的地方"之上。

**这一片不是"什么都没改"的重构**，它顺手修掉一条被记了多轮的遗留（见 §3）。

## 2. 切分：`master 之前的 `open_store`` 不再是唯一入口

```text
open_store(...)                      # 契约不变：仍然是 (paths, engine, applied)
  = preflight_store(...)             # 建 engine 之前的一切 + 判定（不建 engine、不装配）
  + finish_store(pre)                # 转换 → 撤回钥匙 → create_engine → 迁移 → app_meta
```

- ``StorePreflight``（frozen dataclass）：`paths` / `vault` / `vault_service` /
  `needs_key_now` / `has_key_now` / `key_path_exists` / `reason`，外加只读属性
  ``sealed = needs_key_now and not has_key_now and key_path_exists``。
- 判定**只算不用**：S1 里没有任何调用方读它，``open_store`` 行为与今天逐字一致
  ——这是"零变化"能被验证的前提。
- ``run_forever`` 直接调用两半（而不是 ``open_store``），原因见 §3。

**判定的三个出口**（设计 §4.1 的表，S2/S3 才执行）：

| 条件 | 含义 | 今天的行为（S1 保持） |
|---|---|---|
| `not needs_key_now` | 明文库、无标记 | 老路 |
| `needs_key_now and has_key_now` | 便利库自解锁 / `SORA_DB_KEY` | 老路 |
| `needs_key_now and not has_key_now and key_path_exists` | **隐私库**：用户能输密码 | 今天仍走老路（拒绝/延后）；**S2 改成等解锁** |
| `needs_key_now and not key_path_exists` | 无任何钥匙来源 | 保持**可读地拒绝**，不能开成一扇打不开的门 |

`key_path_exists` 的三个来源都写进注释了：显式逃生舱 `SORA_DB_KEY`、隐私库、
**真的解开过的**便利库（`startup_unlock` 成功）。便利库但 DPAPI 读不出来 → **没有钥匙路径** →
继续可读拒绝（设计 §4.5）。

## 3. 顺手修掉的遗留：一次启动只有一个 VaultService

原来：``open_store`` 建一个 VaultService（为了在 engine 之前解锁），``run_forever``
**又建一个**给 IPC 用。多轮交接里记着"两个 VaultService 实例未动"。

**为什么这不是洁癖**：``VaultService.__init__`` 会调用 `set_db_key_resolver`，
即使命名的 resolver 全进程只有一个。于是第二个实例会把 `finish_store` 刚刚为**明文库**
执行的**撤回**（`set_db_key_resolver(None)`，防的是 §6.23 那次"开不了机"）**悄悄恢复**。
现在 `run_forever` 复用 preflight 那一对：一个 vault、一个 service、一次解锁、一个权威。
只有"**根本没有 vault 文件**"时才在 `run_forever` 里建（保持
`test_open_store_does_not_create_a_vault_when_none_exists` 固定住的契约：不隐式造 vault）。

## 4. 测试（`tests/test_sealed_boot_preflight.py`，8 项）

| 测试 | 断言 |
|---|---|
| `a_plain_install_needs_no_key_and_is_not_sealed` | 零回归边界：无库无标记 → 三个谓词全 False、`sealed` False、`reason` None、**不建 vault 对象** |
| `a_staged_conversion_needs_a_key_but_has_no_door_without_a_vault` | 有标记但无任何钥匙来源 → `key_path_exists` False、`sealed` False（不许开成一扇打不开的门） |
| `a_privacy_vault_makes_the_wait_a_door_that_can_open` | **本片的靶心**：隐私库 + 标记 → `sealed` **True** |
| `a_restore_marker_also_needs_a_key` | 恢复标记同窗（直接测谓词，因为真标记会被 `apply_pending_restore` 消费掉——见该测试 docstring） |
| `a_convenience_vault_that_unlocked_needs_no_waiting` | 便利库已解锁 → `has_key_now` True、不 sealed |
| `open_store_keeps_its_three_tuple_contract` | 14 个非启动调用点不用改 |
| `the_exposure_withdrawal_survives_boot_shaped_preflight_and_finish` | 明文库下 `_db_key()` 必须是 None；并**当场演示**"再建一个 VaultService 就把钥匙恢复回去"——这就是 §3 的缺陷 |
| `run_forever_builds_a_vault_service_only_when_the_preflight_had_none` | 源码级：构造点必须在 `if vault_service is None:` **之后** |

**变异 8/8 杀死**：MUT1 `sealed` 恒 False、MUT2 `needs_key_now` 恒 False、
MUT3 去掉"隐私库"这一项、MUT4 丢掉恢复标记、MUT5 回到"两个 VaultService"、
MUT6 preflight 无条件建库、MUT7 `has_key_now` 恒 False、MUT8 去掉撤回。
（MUT5 第一次报 KILLED 是因为我的**变异脚本把 from/to 写成了一样**（no-op），
重写后才是真读数——no-op 变异的"存活"没有信息量，记在这里免得重复踩。）

## 5. 门禁（都实跑）

```text
verify_vault_boot_matrix.py        -> VAULT_BOOT_MATRIX_OK，七例与设计记录的**逐字一致**
                                      （含 privacy/转换 staged：db=PLAINTEXT、marker_left=True
                                       —— 这条**仍然延后**，正是 S2 要修的那一条）
e2e_ui.py                          -> UI_E2E_OK（12 步，真 Core + 真浏览器）
e2e_vault_privacy.py               -> VAULT_PRIVACY_E2E_OK（11 步；deferred=1 与切分前一致）
ruff 0.16.8（app.py + 新测试）      -> All checks passed
```

## 6. 未做

- **S2（sealed boot 本体，未做）**：`CoreContextHolder` / `create_ipc_app(holder)` /
  `sealed_context` / `complete()` / 把 `run_forever` 的装配体（`app.py` 约 640 行）
  抽成 `assemble_runtime`，以及 `adopt_emitters` 迁移已连接的 WS。
  **只有做到 S2 才能宣称"隐私库的转换能写入"**——本片**不能**这么宣称。
- **S3（未做）**：谓词扩展到 `live_database_is_encrypted` 与 `restore_pending` 的完整语义、
  重写"两种保险库模式都一样"那句现在已不准确的拒绝文案、`conversion_supported` 语义。
- **S4/S5（未做）**：壳侧的解锁屏（设计 U1：**sealed 窗口里壳渲染成什么样完全未验证**）
  与崩溃注入。
- **一条只读观察（未证）**：`continuity/migration.py:301` 也会 `create_engine`。
  如果它在**同进程**里跑，那么第二个 VaultService 恢复出的钥匙可能让它在明文库上撞
  `PlaintextDatabaseWithKeyError`；本片之后这条路径的 resolver 保持撤回状态。
  **我没有跑过这条路径，所以只记录，不作为结论。**
- **共享工作树**：本轮期间另一片（frontend perf/runtime）仍在写 `shell/src`。
  本片只改 `core/src/sora/app.py` + 一个新测试 + 文档，未触碰它的任何文件。

## 7. 复现

```powershell
cd core
uv run pytest -q -c pytest.ini ../tests/test_sealed_boot_preflight.py ../tests/test_conversion_boot_ordering.py
uv run python scripts/verify_vault_boot_matrix.py   # 七例，十余次真启动
uv run python scripts/e2e_ui.py
uv run python scripts/e2e_vault_privacy.py
```
