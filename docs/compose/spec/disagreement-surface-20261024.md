---
feature: disagreement-surface
status: 已实现并复测（P-150，共同项目那一条线）
updated: 2026-10-24
---

# P-150：分歧可以记下，也可以收起

## 1. 缺的是什么

§10 把「决定」与「还站着的分歧」分得很清楚 ✓，Core 也有两条命令 ✓（`project.disagree.add` /
`project.disagree.settle` ✓，各自带规则测试 ✓）——但**壳里没有调用者** ✗：

- 「记一条」只有**取舍**与**问题**两个选项 ✗，人没法说「这件事我跟你看法不同」✗；
- 时间线上能看到分歧的行 ✓（P-58 的 `timeline` ✓，`status` 也在 ✓），却**没有地方把它收起来** ✗
  ——一处分歧会永远停在「还站着」✗。

## 2. 这一片做了什么

- 「记一条」多一个**一处分歧** ✓：第二个输入框在这个选择下变成「你怎么看？」✓（同一栏不再问
  「定了哪一个」✗）；提交按钮对它**要求非空** ✓（Core 拒空的 `topic`/`position` ✓）；
- 时间线上 `kind === 'disagreement' && status === 'open'` 的行多一个「说开了」✓ →
  `project.disagree.settle {disagreement_id, actor: "user"}` ✓，成功后重新读项目 ✓；
- **已收起的（`settled`）不再出现按钮** ✓——收起来的分歧不该看起来还站着 ✓。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_disagreement_surface.py ../tests/test_shell_command_names.py -q
7 passed          # 记下 / 文案随选择变化 / 位置必填 / 只有 open 能「说开了」

$ cd core && uv run python scripts/e2e_inner_space.py
PASS  a disagreement can be recorded, and put to rest     # 真浏览器：记下 → 点「说开了」→ 按钮消失
INNER_SPACE_E2E_OK 32 step(s)                            (31 -> 32)

$ cd shell && pnpm lint && pnpm build
exit=0            # vue-tsc --noEmit 过
```

**负对照**：去掉 `status === 'open'` 这一条 ✓ → `test_a_standing_disagreement_can_be_settled_from_the_trail`
当场红 ✓（收起来的分歧会长得还站着 ✓）；改回 7 passed ✓。

## 4. 边界（这一片**没有**证明的）

- **没有「谁说的这一半」** ✓：时间线显示 `kind` 与文本 ✓，但**没有**把 `who` 显示出来 ✗——
  而分歧恰恰是两个人的事 ✓（这是这一片留下的最明显的缺 ✓）；
- **没有撤回** ✓：记错了一处分歧只能「说开了」✓，不能删 ✗（Core 也没有撤回命令 ✓）；
- **同一条分歧只能由人收起** ✓（`actor: "user"` ✓）：她自己收起自己那一半的路径没有 ✓；
- **没有真机目视** ✗。

## 5. 来源

- 规格：`docs/spec/desktop-companion-revival.md` §10（决定 ≠ 分歧）✓
- 命令：`core/src/sora/ipc/handlers/project.py` ✓、`core/src/sora/application/activity.py`
  （`add_disagreement` / `settle_disagreement` ✓）
- 存根：`shell/src/components/ProjectPanel.vue`（第三个 kind + 「说开了」✓）、
  `shell/e2e/inner-space.e2e.mjs`（记下→收起 ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-150
