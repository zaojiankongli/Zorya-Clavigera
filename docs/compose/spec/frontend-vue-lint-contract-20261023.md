# 前端规范开发：Vue 3 + TypeScript 的 lint 契约（2026-10-23）

## 为什么有这一片

`shell/` 是 Vue 3 + TS，但仓库里**没有任何前端 linter**。`pnpm build` 只做
`vue-tsc --noEmit` + `vite build`：类型错会红，其余一律绿。于是这些都能过门：

- 在 `<script setup>` 项目里写 Options API（`export default {}`）；
- 用 `ref<HTMLCanvasElement | null>` 拿模板引用（Vue 3.5 起应为 `useTemplateRef`）；
- 用 `!` 穿过一个可空字段（`mediaRecorder!.stop()`）；
- 给组件加**非 scoped** 的 `<style>`，选择器漏进其它面板。

团队口口相传的 Vue 最佳实践（响应式、SFC 结构、props 下行 / 事件上行、组合式函数）
此前只有约定，没有门。这一片把约定变成可执行的契约。

## 做了什么

### 1. `shell/eslint.config.mjs`（flat config，唯一事实源）

`withVueTs(pluginVue.configs["flat/essential"], vueTsConfigs.recommended, …)`，再叠加项目规则：

| 类别 | 规则 | 为什么 |
|---|---|---|
| 模板安全 | `vue/no-v-html`（error） | 壳只渲染转义文本，`v-html` 是注入面 |
| 列表 | `vue/require-v-for-key`、`vue/no-use-v-if-with-v-for` | 索引 key 在重排时错位 |
| 命名 | `vue/component-definition-name-casing`、`prop-name-casing`、`attribute-hyphenation`、`v-on-event-hyphenation` | 模板里 kebab、脚本里 camel |
| 数据流 | `vue/no-mutating-props`、`vue/require-prop-types`、`vue/require-explicit-emits` | props 只读、契约显式 |
| 组合式 | `vue/component-api-style: script-setup`、`define-props-declaration: type-based`、`define-emits-declaration: type-based`、`define-macros-order` | 新组件不会漂回 Options API 或无类型契约 |
| 插槽 | `vue/require-explicit-slots` | 调用方用的插槽必须在组件里声明（`ChatPane` 的 `top` 此前只存在于调用方） |
| 响应式 | `vue/prefer-use-template-ref`、`vue/require-typed-ref`、`vue/no-ref-object-reactivity-loss`、`vue/no-side-effects-in-computed-properties` | 3.5 模板引用；computed 只做推导 |
| 样式 | `vue/enforce-style-attribute: scoped` | 全局样式只允许 `theme.css` / `float.css` |
| TS | `no-explicit-any`、`consistent-type-imports`、`no-non-null-assertion`、`no-unused-vars`（`^_` 例外） | 不用 `any` 兜底，不用 `!` 穿过可空 |
| 通用 | `no-debugger`、`eqeqeq`、`prefer-const`、`no-var`、`no-console`（warn，允许 warn/error） | 基本卫生 |

**刻意不启用排版类规则**（`max-attributes-per-line`、`*-html-element-content-newline`、
`html-indent`、`html-self-closing` 等，共 1600+ 条）。壳的模板是**有意的密排**：
`App.vue`、`ChatPane.vue` 和十几张卡片都把一个界面写在一屏 markdown 里，读起来像一屏
UI 而不是 300 行折行。这些规则只改空白、不改语义，启用它们等于让本片变成一次全仓
reformat（且与现有代码风格相反）。README 里写明这一点，避免下一个人以为「没开是漏了」。

### 2. 修复被契约抓到的真实问题

| 位置 | 问题 | 修法 |
|---|---|---|
| `FloatApp.vue` | 非 scoped `<style>` 里写 `html, body, #app` | 抽到新文件 `src/float.css`（全局样式表），组件 `<style scoped>`；`float.ts` 引入 |
| `AvatarStage.vue` | `ref<HTMLCanvasElement \| null>(null)` 拿 canvas | `useTemplateRef<HTMLCanvasElement>("canvas")` |
| `ChatPane.vue` | `input` / `log` 两个模板引用同上 | 同上 |
| `useCompanion.ts` | `mediaRecorder!.onstop` / `!.stop()` 两次非空断言 | 先把 `mediaRecorder` 收进 `const recorder`，闭包里用 `recorder`（字段在下面会被清空，读字段才是断言的来源） |
| `useCompanion.ts` | `catch (cause)` 未使用 | `catch {}`，并写清「半张卡不如空卡，下一次 refresh 是恢复路径」 |
| `cubismRenderer.ts` | `setRenderState(null!, …)`：WebGL 默认帧缓冲就是 `null` | `null as unknown as WebGLFramebuffer`，在唯一调用点放宽 vendored 签名，而不是断言一个运行时不存在的值 |
| `ChatPane.vue` | 调用方（`App.vue`）往 `#top` 塞目标卡，组件本身从未声明这个插槽 | `defineSlots<{ top?: () => unknown }>()`，契约回到拥有该标记的组件里 |

`vite-env.d.ts` 的 `{}` / `any` 是 Vue 类型 shim 的固有形状，按文件豁免（不是按规则关掉）。

### 3. 门：`core/scripts/shell_lint.py` + `perf_all` 成员 `shell-lint`

`pnpm build` 抓不到上面任何一条，所以 lint 必须自己进门。新脚本沿用 `shell_build.py` 的
形态：解析出 pnpm 的全路径直接 exec（Windows 上是 `.cmd`，不套 shell —— 套了 shell 时
直接子进程是 `cmd.exe`，到期只会杀掉包装层，pnpm 的 node 还在跑）、`run_bounded` 带硬期限、
缺 `node_modules` 时**明说**跳过而不是报假红。

解析由 `sora.toolchain.find_pnpm()` 负责：先看 `SORA_PNPM`，再看 PATH，最后看 corepack
留下的安装。只认 PATH 时，本机这种「pnpm 只在 corepack 里」的机器会把整道门静默跳过，
报告里只留一个 `SHELL_LINT_SKIPPED`。同一个模块的 `pnpm_environment()` 把 node 目录与一份
转发脚本放进子进程的 PATH：`pnpm build` 的脚本里又会调用 `pnpm cubism:build` 与 `node`。

`sora.performance.DEFAULT_PERFORMANCE_REGISTRY` 新增：

```python
PerformanceSpec("shell-lint", "shell_lint.py",
                "the shell sources pass the project ESLint contract",
                "shell", gates=True, long_running=True)
```

`long_running=True` 是**必须**的，不是抄隔壁：`tests/test_performance_catalog.py` 的
`test_a_run_that_executes_nothing_does_not_report_ok` 用 `--quick --component shell`
制造「选了 N 步、执行 0 步」的场景。shell 组里只要有一个非 long_running 成员，
`--quick` 就会真跑那一步，这道「什么都没跑就不许说 OK」的门就失去了测试对象
（第一版把 `long_running` 写成 False，该测试当场红）。

`shell/package.json` 同步加了 `lint` / `lint:fix` 两个脚本，开发者跑的和门跑的是同一条命令。

门用 `eslint . --max-warnings 0`：不带这个参数时「0 error / 12 warning」照样 exit 0，
在门的日志里读起来和干净一样。契约是「没有发现」，warning 也算发现。

**门的负对照**（不是「跑绿了就算」）：往 `AudioSettings.vue` 的 `<script setup>` 里塞
一行 `const broken: any = 1; console.debug(broken);`，`shell_lint.py` 当场 `exit=1`，
报 `no-explicit-any`（error）与 `no-console`（warning），打印 `SHELL_LINT_FAILED`；
还原后重新 `SHELL_LINT_OK`。没有这一步，「门是绿的」只说明它没被踩到过。

第二条负对照，专门验「这一片新加的两类规则」：临时写一个 `LintProbe.vue`（Options API +
非 scoped `<style>`），门报

```text
5:3   error  Options API is not allowed in your project. Use `<script setup>` instead  vue/component-api-style
13:1  error  Plain <style> tags are not allowed. Allowed: scoped                       vue/enforce-style-attribute
SHELL_LINT_FAILED
```

删掉探针文件后重新 `SHELL_LINT_OK`，`git status` 里没有残留。这两条正是 `pnpm build`
当年放过去的那一类 —— 类型没错，所以 `vue-tsc` 没话说。

## Verification（实跑）

```text
$ cd shell && pnpm lint                     # = eslint . --max-warnings 0 (type-aware)
exit=0                                      # 47 个文件，0 error / 0 warning
                                            # 5.9s 语法层 → 7.4s 类型感知层（实测，同一台机器）

$ cd shell && pnpm build
exit=0                                      # vue-tsc --noEmit + vite build 全绿
                                            # 22 个 js bundle

$ cd core && uv run python scripts/shell_lint.py
shell sources pass the ESLint contract
SHELL_LINT_OK

$ cd core && uv run python scripts/perf_all.py --only shell-lint --only shell-build
[  ok  ] shell_lint.py            the shell sources pass the project ESLint contract  (10.6s)
[  ok  ] shell_build.py           the shell still compiles  (7.7s)
ran 2 step(s) in 18.3s
PERF_ALL_OK

$ cd core && uv run pytest ../tests/test_performance_catalog.py ../tests/test_temp_root.py -q
38 passed

$ cd core && uv run pytest ../tests/test_shell_lint_contract.py -q
5 passed

$ cd core && uv run pytest -q          # 全量（含类型感知层与 test_shell_lint_contract）
3594 passed, 9 skipped, 2 warnings in 805.60s (0:13:25)

$ cd core && uv run ruff check scripts/shell_lint.py src/sora/performance.py ../tests/test_performance_catalog.py
All checks passed!   (ruff 0.16.8，与 uv.lock 一致)

$ cd core && uv run python scripts/lint_scripts.py
LINT_SCRIPTS_OK

$ cd core && uv run python scripts/doc_claims.py
DOC_CLAIMS_OK
```

改了 `FloatApp.vue` 的样式作用域与模板引用写法，所以两条浏览器旅程都实跑了
（真实 Core + 真实 WS + 真实 Chromium）：

```text
$ uv run python scripts/e2e_float.py
   PASS  the float surface renders with its toolbar and her name
   PASS  the composer and the send button are reachable in the 380x600 box
   PASS  a reply arrives in the float window, with the avatar and the time
   PASS  no page errors
SHELL_FLOAT_E2E_OK            (5 步)

$ uv run python scripts/e2e_ui.py
   PASS  settings: vault panel reports database encryption
   PASS  settings: conversion staged from the vault panel
   PASS  settings: memory search responds
   PASS  no page errors
SHELL_UI_E2E_OK               (19 步)
```

浮窗的透明底不是「看着像」：`dist/float.html` 只链 `theme-*.css` 与 `float-*.css`，
后者里确有 `html,body,#app{…background:0 0!important}`（压缩后的 `transparent`），
即抽出去的那条规则仍在构建产物里、且不再带 `data-v-*` 作用域后缀。

修前基线（同一份配置、未修代码）：**5 条 error**（1 条非 scoped style、3 条非空断言、
1 条未使用 catch 变量）。修后 0 条 —— 数字来自 `eslint --format json` 的实际统计，
不是估计。

另外四条候选诊断规则（`vue/no-unused-refs`、`vue/no-unused-properties`、
`vue/no-unused-emit-declarations`、`vue/no-undef-properties`）先用一次性探针配置跑过：
对现有 47 个文件 **0 命中**。零命中说明它们现在没有抓到东西，但抓的是「声明了没人用」
这一类真实缺陷，所以没有加进契约 —— 一条永远不响的规则只会让人以为它查过。
唯一命中的 `vue/require-explicit-slots` 抓到了真问题（上表），已加进契约。

## 没做 / 边界

- **没开排版类规则**（见上），也没有引入 Prettier。要开的话是一次全仓 reformat，
  应作为独立一片，并先和现有密排模板的风格决定对齐。
### 4. 类型感知层（`recommendedTypeChecked`）

语法层的 lint 看不见「这个 `String()` 会打印 `[object Object]`」或「这个 promise 没人接」。
于是又跑了第二条负对照探针（同一份配置换成 `recommendedTypeChecked`），拿到 **23 条**发现，
其中 15 条是 `no-unnecessary-type-assertion`。逐条看过之后：

**真正的问题（已修）**

| 位置 | 问题 | 修法 |
|---|---|---|
| `useCompanion.ts` 1244 | promise 用任意抛出值 `reject(e)` | `reject(e instanceof Error ? e : new Error(String(e)))`——调用方的 `String(e)` 读 `.message`，对象会变 `[object Object]` |
| `useCompanion.ts` 1359/1363/1633 | `String(p.text)` / `String(p.content)` / `String(payload.transcript)`：载荷是 `Record<string, unknown>`，对象会被打印成 `[object Object]` | 新增 `src/lib/payloadText.ts`：字符串原样、数字/布尔转文本、**对象一律当作「没有文字」**，界面不会显示调试残留 |
| `useCompanion.ts` 1786 | `setInterval(refresh, 2500)` 传 async 函数：返回的 promise 没人接，里面的失败变成 unhandled rejection | `setInterval(() => { void refresh(); }, 2500)`——失败仍走 `refresh` 自己设的连接横幅 |
| `stubRenderer.ts` 32 | `async mount()` 里没有 `await` | 改成返回 `Promise.resolve()`，保留端口契约 |
| `InitiativesPanel.vue` 26 | `Promise<unknown> | unknown`：`unknown` 吞掉整个联合，把「可能是异步」的契约抹平 | 收成 `unknown` |
| `userFacingError.ts` 43 | `String(cause)` 对非 Error 抛出物打印 `[object Object]` | 新增 `describeUnknownCause`：先试 JSON，失败退回 `Object.prototype.toString` |

**误报（规则关掉，并写明为什么）**

`no-unnecessary-type-assertion` 的 15 条全是误报。ESLint 的 TS service 把 `.vue` 导入解析成
`vite-env.d.ts` 里的 shim（`DefineComponent<{}, {}, any>`），于是 `send: SendFn` 这样的 prop
到达时是 `any`，`reply.payload as unknown as VaultStatus` 看起来就"多余"。我先按它的 autofix
改了一版，`vue-tsc --noEmit` **当场报 13 个类型错误**（6 个组件）——两个检查器互相矛盾，
而卡住构建的是 vue-tsc。于是**回滚 autofix**、把这条规则 `off`，理由写进配置里。

这一层带来的代价实测：`eslint .` 从 **5.9s → 7.4s**（47 个文件，同一台机器，各跑两遍）。
门有 600s 硬期限，这个量级不构成理由去放弃它。

**类型感知层的负对照**：写一个 `LintProbe.vue`（`onMounted(() => { load(); })` 悬空 promise
+ `${payload.a}` 模板字符串），门报

```text
4:1   error  Async function 'load' has no 'await' expression        @typescript-eslint/require-await
7:3   error  Promises must be awaited, ... or be explicitly marked   @typescript-eslint/no-floating-promises
7:20  error  Invalid type "unknown" of template literal expression   @typescript-eslint/restrict-template-expressions
SHELL_LINT_FAILED
```

这三条**语法层一条都看不见**（`String()`/promise 都是合法语法）。删掉探针后重新 `SHELL_LINT_OK`。
- **e2e（`shell/e2e/*.mjs`）与 `vendor/cubism`、`src-tauri` 不在 lint 范围**：前者是
  Playwright Node 脚本、后者是 vendored Cubism 与 Rust，不是我们的前端源码。
- **没有做 UI 视觉验收**：本片只改样式作用域与引用获取方式，页面观感由 `e2e_float`
  与 `e2e_ui` 的旅程断言兜底（见下），不是视觉审查。