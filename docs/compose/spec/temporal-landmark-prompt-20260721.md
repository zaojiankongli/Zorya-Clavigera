---
feature: temporal-landmark-prompt
status: 已实现并复测（P-68）
updated: 2026-07-21
---

# P-68：共同经历能被提起——你记下的里程碑，她接得到

## 1. 缺的是什么

temporal-rituals §7：TemporalLandmark 是「两个人一起经历过的事」——共同项目开始／完成、
第一次相识、你明确说的纪念日、关系修复、她自己的作品完成、年度回顾。同一节写着
**「Landmark 不自动等于庆祝」**。

C3（2026-09-17）把 landmark **存下来了** ✓（迁移 `0012_temporal_ritual` ✓、
`TemporalRitualStore` ✓），IPC 上也有 `temporal.landmark.add` ✓（`temporal.landmark.list` ✓）。
但**没有人**把它接进提示 ✓——装配登记里没有这一步 ✓，于是她**看不见任何一行** ✓。

记下来的那件事于是只是一行没人读的表 ✓：**你写下了，她不知道** ✓。

## 2. 这一片做了什么

- **提示里带着你们共同经历过的事** ✓：一个贡献者（`contributors.shared_landmarks` ✓）+
  一步装配登记（`temporal.landmarks` ✓，order 44 ✓，section `episodes` ✓，priority 40 ✓，
  `required=False` ✓，volatile ✓）+ 一条 handler（`runs.py` ✓）+ Core 把它接进运行时
  （`app.py` 把 `TemporalRitualStore` 交给 `RunController` ✓）。
- **不自动等于庆祝** ✓：那一行写的是「**可以提，但别硬提**」✓（§7 ✓）。
- **安静的日子不添一行** ✓：没有 store ✓、没有记录 ✓ → 没有这一行 ✓（安静纪律 ✓）。
- **记下来的那件事走的是真的 IPC 那条路** ✓（不是只有测试写得进去 ✓）。
- **没有名字的 landmark 不占一行** ✓：空名字的记录是一条**没人能提**的行 ✓——它会以一个
  光秃秃的日期骑在提示里 ✓，所以跳过它 ✓。
- **预算紧了先丢它** ✓：它和 `episodes.list_open` 同在 `episodes` 段 ✓，但优先级更低 ✓，
  所以那一段不够时**先丢里程碑** ✓、**开放的事留下** ✓。

## 3. 门禁

- `tests/test_temporal_landmark_prompt.py`：**6 项** ✓（提示里带着那些里程碑 ✓、那不是庆祝 ✓；
  安静时不添一行 ✓、空名字不添一行 ✓；IPC 那条路能记也能读 ✓、记下来的就是她接得到的 ✓；
  装配登记了这一步 ✓；它比开放的事**先**被丢 ✓；预算紧了丢的是它、不是那一段的事 ✓）。
- `tests/test_prompt_registry.py::test_prompt_assembly_registry_is_ordered_and_immutable`
  **重新固定**过：新增的这一步**进单子** ✓——不是把栅栏放宽 ✓（与 `4dfaeb8` 同一处道理 ✓：
  「新贡献者要进单子，不是把栅栏放宽」✓）。
- ruff：`uv run ruff check src ../tests scripts ../scripts` → **All checks passed** ✓
  （版本 0.16.8 ✓，与 `uv.lock` 一致 ✓——版本对不上时任何读数都不算证据 ✓）。
- 全量 pytest：**3328 passed, 9 skipped, 3 warnings in 671.00s (0:11:11)** ✅（exit 0 ✅）——在 core/ 下跑 uv run pytest -q ✅（**不带路径参数** ✅：带了路径会让 rootdir 变成仓库根，asyncio_mode=auto 失效 ✅，async 用例会全部假红 ✅）。

## 4. 边界（这一片**没有**证明的）

- **壳上没有入口** ✓：`shell/` 里**一处** `temporal` 都没有 ✓——用户现在只能从别的路径
  （或者根本没有）记下一个 landmark ✓。这一片补的是「**她接得到**」那一半 ✓，
  「你**记得下**」那一半是壳上的活 ✓。
- **不会自动庆祝** ✓：提示里那一句只是「可以提」✓——她**提不提**、**怎么提**，取决于模型 ✓，
  而这一层**没有**测过 ✓。
- **只带最近 5 条** ✓：更早的那些**不在提示里** ✓（store 里还在 ✓，只是没带 ✓）。
- **`kind` 没有进提示** ✓：提示里只有**你写的那句话**与**日期** ✓；`kind` 是调用方的分类 ✓，
  不是你说的内容 ✓。
- **landmark 仍然是 volatile** ✓：它进的是**易失层** ✓，不留在缓存前缀里 ✓。
- **只有真提示装配被验了** ✓：这一片测的是「贡献者产出那一行」+「装配登记了这一步」✓；
  「那一行最终出现在发给模型的那段文字里」由既有的装配层覆盖 ✓，本片**没有**重测它 ✓。

## 5. 来源

- 规格：docs/spec/temporal-rituals-v1.md §7（TemporalLandmark）
- 迁移：0012_temporal_ritual（core/src/sora/store/db.py）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-68
