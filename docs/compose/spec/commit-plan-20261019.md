---
feature: commit-plan-20261019
status: plan-only（本轮只按组执行，不改内容）
updated: 2026-10-19
baseline: HEAD fffc4fd + 未提交工作树
---

# 未提交工作树的提交计划（2026-10-19）

## 0. 前提：这个工作树里有第二个写入者

分类不是"整理"，是**避让**。本轮核对期间观察到：

- HEAD 在核对过程中从 `bc6d1b8` 自己走到了 `fffc4fd`
  （`fix(scratch): sora-memory-quality-* 的来源找到了`）；
- `shell/src` 下 8 个文件在 **15 分钟内**被改过
  （App.vue / AvatarStage.vue / ChannelsPanel.vue / ChatPane.vue / useCompanion.ts /
  vite.config.ts / lib/gatewayErrorText.ts / tests/test_gateway_error_text_covers_codes.py）。

因此本计划的规则是：**mtime < 15 分钟的路径一律不提交**——它们属于一个**仍在写**的切片
（"网关错误文案"，是 §6.183 那条`ChannelsPanel`未做的续写）。只收口已经静默的切片。

**不与写入者抢 index**：本轮只 `git add -- <显式路径>`，从不 `git add -A`。

## 1. 分组

| 组 | 主题 | 路径数 | 提交信息 |
| --- | --- | ---: | --- |
| A | §11.6 明文库→加密库的转换链（Core + 壳 + 验证脚本 + 测试） | 31 | `feat(vault): 明文库→加密库的转换链 —— 暂存、开机执行、采纳与启动矩阵` |
| B | §11.6 切片记录（文档） | 21 | `docs(vault): §11.6 转换链与启动拒绝的切片记录` |
| C | 零散主题的未跟踪测试与记录 | 10 | `test: 收编零散主题的未跟踪测试（内省隐私/断言撤回/技能名唯一/DSH scratch）` |
| D | 路线图 / 交接 / 本计划 | 3 | `docs: 路线图与交接刷新 + 未提交工作树的提交计划` |

**A 组为什么能独立**：31 个路径里 12 个改、19 个新增，测试与它引用的验证脚本
（`verify_refusals_reach_the_operator.py`、`verify_vault_boot_matrix.py`）**同组提交**，
不存在"测试依赖未跟踪文件"的形状（d81edaa 的教训）。该组不 import 任何 lib 侧新文件。

## 2. 明确**不**提交（连作者一起留在工作树）

**仍在写（8）**：
- \`shell/src/App.vue\`
- \`shell/src/components/AvatarStage.vue\`
- \`shell/src/components/ChannelsPanel.vue\`
- \`shell/src/components/ChatPane.vue\`
- \`shell/src/composables/useCompanion.ts\`
- \`shell/vite.config.ts\`
- \`shell/src/lib/gatewayErrorText.ts\`
- \`tests/test_gateway_error_text_covers_codes.py\`

**同主题但被上述接线依赖（3 + 1 垃圾）**：
- \`shell/src/lib/coreErrorText.ts\`
- \`tests/test_core_error_text_covers_codes.py\`
- \`docs/compose/spec/core-error-text-at-the-shell-boundary-20261018.md\`
- \`core/uv-b2179e51a6f233ae.lock\`

- `coreErrorText.ts` 单独提交**是错的**：它的接线在 `useCompanion.ts:413` 与 `:553`，
  而那一处**正在被改**；`tests/test_core_error_text_covers_codes.py` 里有一条
  "the_two_boundary_sites_use_the_mapping" 断言读的就是 `useCompanion.ts`——
  只提交映射文件与测试、不提交接线，那个提交**自身就是红的**。
  整条"错误文案"主题（core + gateway）应由正在写它的那次切片一次收口。
- `core/uv-b2179e51a6f233ae.lock` 是 0 字节的 uv 临时锁，不是产物。

## 3. 两个"stat-dirty"文件（无需提交）

`core/src/sora/application/shared_project.py`、`core/src/sora/presence/agenda.py`
在 `git status` 里显示 modified，但 `git diff` **为空**（只有 mtime 变了）——没有内容可提交。

## 4. 执行

见本轮实际执行的提交；每组一条 `git add -- <显式路径列表>` + 一次 commit。

## 5. 验证

提交**之前**在当前工作树上实测（本轮，2026-10-19）：

- `uv run pytest -q`（core/）：**3060 passed / 9 skipped / 0 failed**，1055.8s；
- `uv run ruff check src ../tests scripts ../scripts`：ruff **0.16.8** 全范围
  `All checks passed`；
- `pnpm build`（shell/）：通过（含被排除的那 6 个 write 中文件——那一刻整棵树可编译）。

提交只搬动**已存在且已验证**的字节，不改内容；因此不重跑全量（这一片没有行为改动）。
**未验证**：A 组提交在**干净检出**上的独立可运行性（未做 `git worktree` 检出复跑）——
静态依赖检查只覆盖了 import 与脚本引用两处。
