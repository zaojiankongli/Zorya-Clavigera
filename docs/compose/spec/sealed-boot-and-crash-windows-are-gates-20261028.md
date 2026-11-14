---
feature: 封闭启动与转换崩溃窗也进门了——以及三个我没放进来的和为什么
status: done（门数 12 → 14）
updated: 2026-10-28
---

# P-329 把 vault 面里便宜的那两个搬进门

## 1. 起点

P-328 的边界：

> **只加了两个门**——vault / staged-conversion / privacy-restore 仍然只在 `perf_all` 里，
> **如果下次改的是那几条路径，门仍然不会替我记得。**

这一轮先把 vault 面的每一道门都跑一遍，拿真实耗时再决定谁进。

## 2. 五道门实测（全部本机、全部通过）

| 门 | 耗时 | 终态标记 | 进？ |
|---|---|---|---|
| `verify_sealed_boot.py` | **3 s** | `SEALED_BOOT_VERIFY_OK` | **进** |
| `verify_vault_conversion_crash_windows.py` | **12 s** | `CONVERSION_CRASH_WINDOWS_OK` | **进** |
| `verify_converted_db_serves.py` | 23 s | `CONVERTED_DB_SERVES_OK` | 不进 |
| `verify_vault_boot_matrix.py` | 69 s | `VAULT_BOOT_MATRIX_OK` | 不进 |
| `e2e_vault_privacy.py` | 27 s | `VAULT_PRIVACY_E2E_OK` | 不进 |

**`+15 s` 换两条绕过 `app.py` 的路径，值。** 另外三道不是不重要，是**它们加起来比整条命令的其他
部分还慢**——`verify_tree` 是「一条命令问整棵树还绿吗」，不是全量。

## 3. 为什么偏偏是这两个

**`sealed_boot`（3 s）就是 `app.py` 的另一半。** 它跑的是**封印窗口**：隐私保险库没有密钥时，
Core 只能端出一个**最小上下文**（`paths` + `vault`，没有 store），一直等到用户解锁才换成完整装配。

P-315 改的正是 `app.py` 的装配；P-328 加了 `acceptance_smoke`（便利库的正常启动），**但封印路径
一个门都没有**。3 秒买到它。

**`vault_conversion_crash_windows`（12 s）盯的是隐私路径上最危险的一刻**：明文库换成密文库的
**文件置换**。它验证三个崩溃窗口（置换前 / 置换后 / 采纳后）都能恢复，而且**真的产出
`[db=ENCRYPTED]`**——不是模拟。

## 4. 结果

```
GATES = ruff, pytest, doc_claims, shell_lint, shell_build,
        acceptance_smoke, gateway_qq_channel,
        sealed_boot, vault_conversion_crash_windows      <- 新增两个
JOURNEYS = e2e_inner_space, e2e_memory, e2e_ui, e2e_life_project, e2e_appearance
```

**`VERIFY_TREE_OK 14 gate(s)`**。

## 5. 三个我明确没放进来的（和理由）

| 门 | 理由 |
|---|---|
| `privacy_restore_drill.py`（12 s） | 它是 **KNOWN FAILURE**（`perf_all` 的机制）。`verify_tree` **没有** known-failure 概念，放进来整棵树每周都是红的——那正是 KNOWN FAILURE 想避免的事。 |
| `verify_converted_db_serves.py`（23 s） | 慢，且它验的「转换后的库能服务一轮离线对话」已经被 `vault_conversion_crash_windows` + `acceptance_smoke` 从两端夹住。 |
| `verify_vault_boot_matrix.py`（69 s） | 只是慢。**没有别的理由**——这一条我承认是取舍，不是判断它不重要。 |

## 6. 边界

- **`verify_tree` 跑一轮要 ~20-25 分钟，我又加了 15 秒**：代价可接受，但**这条命令的「便宜」正在
  被一轮一轮地侵蚀**（P-328 +4 s，本片 +15 s）。下一轮如果还想加门，应当先问「是不是该切分
  `verify_tree` 更快的一档」，而不是继续堆。
- **`privacy_restore_drill` 那个真实缺陷仍然只有 `perf_all` 会报**（而且是以 KNOWN FAILURE 的形式）：
  隐私模式不加密 `state.db`。**门不会替我记得它，因为它注定是红的。**
- **门清单仍无测试固定住**（P-328 记过）：`LIGHT = [GATES[0]]` 只取 ruff。
- **`verify_tree` 调度器仍无超时**（P-328 记过，本片未改）。
- **无真机**：五道门都是本机子进程。