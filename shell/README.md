# Tauri shell（M0 进程监督）

职责：

- 选定数据根（默认 `%LOCALAPPDATA%\Sora`）
- 以绝对路径启动 Python Core，解析 `SORA_CORE_READY`（含 host/port/token）
- 首条 WS 消息 `auth`（token 不进 URL）
- 关窗进托盘；托盘「退出」结束 Core

开发：

```powershell
# 在 worktree 根
cd shell
pnpm install
pnpm tauri dev
```

环境变量：

- `SORA_CORE_DIR`：core 项目目录（默认 `../core`）
- `SORA_CORE_CMD`：完整覆盖启动命令
- `SORA_DATA_ROOT`：数据根覆盖
## 前端约定（Vue 3 + TS）

源码在 `src/`，统一 **Composition API + `<script setup lang="ts">`**。契约不是口头约定，
而是 `eslint.config.mjs`（flat config）——`pnpm lint` 与门禁 `core/scripts/shell_lint.py`
跑的是同一条命令：

```powershell
pnpm lint       # = eslint . --max-warnings 0
pnpm lint:fix   # 只自动修可自动修的（类型导入、静态 class 等）
```

它管 `pnpm build`（只有 `vue-tsc` + `vite`）管不到的那一类问题：

- 悬空 promise（`setInterval(refresh, …)`）、`[object Object]` 字符串化、模板字面量里的 `unknown`
  —— 这些要**类型信息**才看得见，所以配置用的是 `recommendedTypeChecked`；

- Options API 混进 `<script setup>` 项目、无类型的 props/emits；
- `ref<T | null>(null)` 拿模板引用（Vue 3.5+ 用 `useTemplateRef`）；
- `!` 穿过可空字段、`any` 兜底；
- 非 scoped 的 `<style>` 把选择器漏进其它面板（全局样式只允许 `theme.css` / `float.css`）。

**排版类规则刻意不开**（换行、缩进、自闭合等）。模板是密排的：一屏 UI 写在一屏 markdown
里，读起来比 300 行折行更像界面。要改这条决定，应作为独立一片做全仓 reformat，
而不是在功能改动里顺手打开。

细节与验证记录见 `docs/compose/spec/frontend-vue-lint-contract-20261023.md`。