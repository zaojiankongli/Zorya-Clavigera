# 主动开口模式切换的 pending 视觉 — 2026-11-10

deferred-batch-cleanup-20261107.md 的浅层 UX 留档「模式选择的本地 pending
视觉（等待期间的高亮反馈）」收口。

## 改动

- \`shell/src/components/InitiativesPanel.vue\`：本地 \`pendingMode\` ref 记录
  点击中的目标模式；\`saveMode\` 包装 \`setMode\` prop（await 后清除）。请求
  飞行期间目标 chip 加 \`.saving\` class（呼吸边框），与 disabled 的整体变灰
  区分——用户能看出点的是哪一个、它正在保存。重入门由 \`useCompanion\` 的
  \`modeBusy\` 既有锁承担（连点直接 return），本片只加视觉。
- 验证形状：\`memory.e2e.mjs\` 的模式往返步骤（record_only → speak，等
  \`aria-pressed\`）在 saving 动画下不受影响——aria-pressed 仍由 Core 回包驱动。

## Verification（真实跑过的命令与读数）

- \`shell_lint.py\` → SHELL_LINT_OK；\`shell_build.py\` → SHELL_BUILD_OK。
- \`e2e_memory.py\` → **18 步全 PASS**，含 "initiative mode: record-only and
  speak round-trip through Core"（\`MEMORY_UI_E2E_OK\`）。

## 诚实清单（未做项）

- 动画用 CSS 呼吸边框而非 spinner：面板内已有六个 testid 断言点，引入
  spinner 需要动 testid 清单门，视觉收益不成比例。
