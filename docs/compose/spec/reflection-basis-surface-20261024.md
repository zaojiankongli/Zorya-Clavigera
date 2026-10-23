---
feature: reflection-basis-surface
status: 已实现并复测（P-141，内在生活那一条线）
updated: 2026-10-24
---

# P-141：判断「这是她的话吗」时，看得见依据是什么

## 1. 缺的是什么

反思候选要一个人点头才进提示 ✓，面板上一直写着「有 N 处依据」✓——可**只有数量** ✗。
「1 处依据」说不出这份依据是**她做完的项目产物** ✓，还是**你在对话里说过的话** ✓；
而这两件事对「这是不是她的话」的判断完全不同 ✗。硬约束也写着「Reflection 必须带 evidence」✓，
现在 evidence 在载荷里 ✓、面板上却只剩一个数字 ✗。

## 2. 这一片做了什么

只改**呈现** ✓：Core 早就在载荷里带 typed refs ✓（`project_artifact:<id>` / `evidence:<id>` ✓，
`step_outcome.py` 与 `runs.py` 写的就是这种形状 ✓），壳把**已知种类**译成中文 ✓：
她的项目产物 / 对话里的原话 / 记下的事实 / 一段共同经历 / 她先前的想法 ✓；**未知种类原样显示** ✓
（`EVIDENCE_KIND_LABELS[kind] ?? kind` ✓，不发明类别 ✓）；**空依据**说「没有可看的依据」✓
（不说「0 处依据」✓）。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_reflection_basis_surface.py -q
2 passed          # 面板渲染依据种类 / 已知有词、未知原样、空依据有话说

$ cd shell && pnpm lint && pnpm build
exit=0            # vue-tsc --noEmit 过；22 bundle

$ cd core && uv run ruff check src ../tests scripts ../scripts
All checks passed!
```

**负对照**：把那一行改回 `有 {{ item.evidence.length }} 处依据` ✓ →
`test_the_panel_names_the_basis_instead_of_counting_it` 当场红 ✓；改回后 2 passed ✓。

## 4. 边界（这一片**没有**证明的）

- **只显示种类，不显示内容** ✓：`project_artifact:<id>` 里的那个 id 没有翻成「哪一件产物」✗
  （要翻就得按类型查行 ✓，那是另一片 ✓）；依据的**正文**（消息原文）也没有展示 ✗；
- **没有 e2e** ✗：候选要靠「一步真的做完并留下产物」才会出现 ✓（解释里写着 ✓），
  这条旅程没有造它 ✓；这一片靠壳的静态接线测试 ✓；
- **已知种类的词表是壳的** ✓（Core 只给 kind ✓）——加一种新 ref kind 时面板会**原样显示** ✓
  而不是崩 ✓，但也不会自动有中文 ✓（**这是有意的** ✓：壳不替 Core 编类别 ✓）。

## 5. 来源

- 硬约束：AGENTS.md「Reflection 必须带 evidence」✓
- 载荷形状：`core/src/sora/cognition/step_outcome.py`（`project_artifact:<id>` ✓）、
  `core/src/sora/runtime/runs.py`（`evidence:<id>` ✓）
- 存根：`shell/src/components/ReflectionReview.vue`（`evidenceSummary` ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-141
