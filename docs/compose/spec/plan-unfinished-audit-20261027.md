---
feature: 路线图未做项实况核对：128 条「未做」里哪些还活着
status: done
updated: 2026-10-27
---

# P-292 路线图未做项实况核对

## 1. 为什么做这件事

前六轮我一直在修 UI 布局与测试门。第七轮收尾时我写下一句判断：

> 产品可见的能力边界只剩两类：需要真人或外部的，以及我还没找到的。

这句话当时**没有证据**。本片去核对它。

## 2. 方法

`docs/spec/sora-overall-plan.md` 4781 行里有 **128 处**「未做/仍未验收」。逐条读不现实，
于是按**类型**分桶，再对每桶里最像「活缺陷」的那条**去代码里验**。

| 桶 | 例子 | 怎么判 |
|---|---|---|
| 需要真人/外部条件 | 干净机、签名、真 Provider、真 QQ 凭据、跨机恢复 | 不改代码就无法推进 |
| 设计未落地 | sealed boot、转换窗口、错误文案 | 去代码里找实现，再跑门禁脚本 |
| 产品决策未定 | 「休息活动」谁触发、成功条件语义 | 不该由工程师单方面定 |
| 记录过时 | 文档说「未接线」，代码已接 | 读代码 + 跑脚本，两者对撞 |

## 3. 核对结果：抽样四条，全部已经闭掉

| # | 文档里的「未做」 | 实测/读码 | 判定 |
|---|---|---|---|
| 1 | 「`keep_days` 未接 IPC」 | `retention.set` 在 Protocol（`messages.py:218`）、handler 在 `ipc/handlers/system.py:245` 读它、壳 `SettingsPanel.vue:564` 发它并渲染下拉 | **已闭，文档过时** |
| 2 | 「`public_export` 未接线」 | `inner/inner_life.py:411` 是**唯一**出口，两个条件（visibility=shared 且最新决策=share），`shared_line()` 是给 IPC 的薄读面 | **已闭** |
| 3 | 「隐私库 + 已加密库**仍起不来**（只量准，未修）」（plan:2862） | 跑 `verify_vault_boot_matrix.py`：**七例全绿**，其中 `privacy / already encrypted` 为 **`ready=True waited_for_unlock=True`**——现在会**等待解锁**而不是拒绝启动 | **已修，文档过时** |
| 4 | 「两个 VaultService 实例 / `close()` 从不调用」 | `VaultService.close()` 在 `vault_service.py:126`（docstring 记了 2026-10-17 的实测泄漏），`app.py:1759` 在 engine dispose **之后**调用它 | **已闭** |

## 4. 剩下的是真的剩下

抽样之后仍然活着的，只有两类，且都不是「读代码就能修」的：

- **产品决策**：`virtual` 模式（休息/发呆）的账已经做对了（`no_output_expected` /
  phase `cancelled` / mode `virtual` 四值全齐），但「**谁触发、何时触发、要不要进
  自治轮换**」在 plan 里明写「属另一片」。这是产品问题，工程师单方面定就是替产品做决定。
- **外部条件**：干净 Windows 机、签名证书、真实 Provider 复跑、真 QQ 凭据、
  跨机加密恢复、30/90 天 soak。

## 5. 整棵树的门（实跑）

    $ uv run python scripts/verify_tree.py
    == ruff              All checks passed!
    == pytest            3968 passed, 9 skipped, 2 warnings in 1158.91s (0:19:18)
    == doc_claims        DOC_CLAIMS_OK
    == shell_lint        SHELL_LINT_OK
    == shell_build       SHELL_BUILD_OK
    == e2e_inner_space   INNER_SPACE_E2E_OK
    == e2e_memory        SHELL_E2E_OK
    == e2e_ui            SHELL_UI_E2E_OK
    == e2e_life_project  LIFE_PROJECT_E2E_OK
    == e2e_appearance    APPEARANCE_UI_E2E_OK
    VERIFY_TREE_OK 10 gate(s)

七例 vault 矩阵另跑一次：

    $ uv run python scripts/verify_vault_boot_matrix.py
    PASS  no vault / plaintext             [db=PLAINTEXT ready=True marker_left=False]
    PASS  convenience / plaintext          [db=PLAINTEXT ready=True marker_left=False]
    PASS  convenience / conversion staged  [db=ENCRYPTED ready=True marker_left=False]
    PASS  convenience / already encrypted  [db=ENCRYPTED ready=True marker_left=False]
    PASS  privacy / plaintext              [db=PLAINTEXT ready=True marker_left=False]
    PASS  privacy / already encrypted      [db=ENCRYPTED ready=True marker_left=True waited_for_unlock=True]
    PASS  privacy / conversion staged      [db=PLAINTEXT ready=True marker_left=True waited_for_unlock=True]
    VAULT_BOOT_MATRIX_OK

## 6. 这一片**没有**证明的

- **没有逐条核完 128 处**：抽样 4 条 + 按桶归类。剩余约 120 处里**可能仍有活缺陷**，
  我**没有**证明它们全死。——这是本片最重要的一条边界。
- **不证明「核心功能开发已无人可做」**：只证明**我抽的这四条**已闭。
- **没有改任何产品代码**：本片产出是核对结论，不是功能。
- **128 这个数字本身是脆弱的**：它数的是「未做」字样，不是缺陷；同一段里
  「修复：…」与「未做：…」并存时，前者讲历史、后者讲当下，机械计数分不清。