---
feature: activity-mode-labels
status: implemented
updated: 2026-10-13
implementation-baseline: 2e89a81
implementation-state: verified
---

# §6「UI 必须区分这些模式」：项目历史里露着两个内部标识符

归属[路线图 11.5 D2](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §6](../../spec/goals-life-v1.md)。

## 1. 先核实现状

§6 结尾一句：

> UI 和日记必须区分这些模式。

**mode 轴本身不存在**：`virtual / cognitive / tool_backed / shared` 在
`core/src/sora` 下零命中，`resume_token` / `last_progress_at` /
`blockers` / `next_actions` 四列也一个都没有。这是本会话一贯的
「不假装已实现」——mode 属另一片。

**但 §6 那句要求今天就有一处被违反**，而且是在**唯一一处把活动类型
显示给人看的地方**。

## 2. 两处泄漏

`shell/src/components/ProjectPanel.vue` 的「她做过什么」历史行：

```vue
<span>{{ phaseLabel(record.phase) }}</span>          <!-- 已完成 / 失败了 … -->
<span>{{ record.activity_kind }}</span>              <!-- memory_curation ← 泄漏 1 -->
<span>{{ record.trigger === "autonomous" ? "自主" : "手动" }}</span>
<span class="muted">{{ record.ended_at?.replace("T"," ").slice(0,16) }}</span>
```

四个字段里三个已经本地化，**只有 `activity_kind` 直接吐内部枚举**：
用户会看到 `memory_curation`、`story`、`reading`。

同一文件另有一处更严重的（:255）：

```ts
: `这一步没有完成：${phaseLabel(record.phase)}${
     record.reason_code ? `（${record.reason_code}）` : ""}`
```

**失败原因用的是机器标识符**。用户看到的是
「这一步没有完成：被拒绝（`source_invalidated`）」——
`source_invalidated` / `privacy_locked` / `budget_exhausted` /
`foreground_preempted` / `no_material` / `retry_exhausted` 全都会这样直出。

两处是**同一族缺陷**：机器词表没有对应的显示词，就等于把内部契约
当成界面文案。而 §6 要求的是**区分**模式，不是暴露标识符。

## 3. 为什么此前没人发现

- Core 侧的 e2e `life-project.e2e.mjs:208` 只断言
  `getByText("已完成")` —— **只碰了已经本地化的那一个字段**；
- §6 的 mode 一节没有测试；
- 泄漏发生在**壳**，而本会话此前的片全部在 Core。

## 4. 契约

### 4.1 两个标签函数，与 `phaseLabel` 同一形状

```
kindLabel(kind):
  memory_curation -> 整理已有内容
  story           -> 写一段故事
  reading         -> 读一段材料
  未知            -> 原值（?? kind，与 phaseLabel 同一回退）
```

```
reasonLabel(code):
  隐私/锁库/预算/抢占/无材料/用尽次数/来源失效/未授权/模型未配置 …
  未知 -> 原值
```

**回退到原值是刻意的**，与 `phaseLabel` 一致：Core 新增一个 reason 而壳
还没跟上时，用户看到的是标识符而不是空白或崩溃——**可发现**，而不是被
悄悄吞掉。

### 4.2 词表跟着 Core 走

两份词表**分别**声明在壳里（`phaseLabel` 也在壳里，形状一致）。
**不复用 Core 的常量**：壳的显示词是产品文案，不是应用状态的一部分；
跨语言边界传「已本地化的句子」会让 Core 变成文案单源。

### 4.3 不做

- **不实现 §6 的 mode 轴**（`virtual/cognitive/tool_backed/shared`）——
  那是 Core 侧的新列与新语义，属另一片；本片**不假装**它存在。
- 不动 `ProjectPanel` 以外的组件。
- 不改 Core 任何一行（本片是纯壳修复）。

## 5. 验证计划（预注册数字）

1. `shell/e2e/life-project.e2e.mjs` 增两步断言：
   - 步骤历史里**不出现** `memory_curation` 字面量，且**出现**其本地化标签；
   - **失败路径的提示里不出现** `source_invalidated` 等 reason 标识符。
   （现有那条「已完成」断言保留——防回归要连同既有行为一起固定。）
2. 负对照：把 `kindLabel` 换回 `identity`（`k => k`）→ 第一条转红。
3. 门：`shell_build.py`（改过 shell 必须能构建）→ 全量 pytest →
   ruff 全范围 → `doc_claims.py` → `perf_all.py --quick`
   （含 `shell-build` 与 `shell-e2e` 两道组件）。

## 6. 风险

- **e2e 依赖真 Core**：断言跑在 `life-project.e2e.mjs` 的既有旅程里，
  不新增启动成本。
- **文案定稿可能变化**：这些是产品文案，与 `phaseLabel` 同样可改；
  测试只固定「不是标识符」与「有本地化标签」，**不固定具体措辞**，
  免得文案微调就要改测试。

## 7. 实现记录

### 7.1 落地清单

| 件 | 位置 |
|---|---|
| 活动类型标签 | `ProjectPanel.vue::kindLabel`（3 项 + 原值回退） |
| 拒绝原因标签 | `ProjectPanel.vue::reasonLabel`（14 项 + 原值回退） |
| 渲染点 | 步骤历史 `kindLabel(record.activity_kind)`、失败提示 `reasonLabel(record.reason_code)` |
| e2e 断言 | `life-project.e2e.mjs` +2 步 |
| **e2e 启动修复** | 数据根与 Playwright temp 改到 `output/e2e-scratch/`（见 §7.3） |

### 7.2 一处测试设计上走过的弯路（如实记）

失败路径的断言我改了四版才做对，前三版都是**在断言一件没发生的事**：

1. 点一次「做一步」等失败提示——**那一步会成功**（来源有效）；
2. 传输层断言「响应里不该有 reason 码」——**传输层本来就该带**，
   这是机器契约；这样断言等于把 bug 断言掉；
3. `memory.forget({scope:"all"})` ——该命令要的是 `assertion_id`，
   我的调用静默无效，步子照常成功；
4. `fetch` 组件源码做字符串匹配——**那不是渲染测试**，是伪装成
   e2e 的源码检查。

最终只保留**真正渲染出来的那一半**：读步骤历史那一行的 `innerText`，
要求它含「整理已有内容」且不含 `memory_curation`。

**失败提示的渲染没能在 e2e 里覆盖**：来源选择器只给有效 evidence id，
按钮**产生不出失败的步**；要在 e2e 里造出一次真实拒绝需要新增 Core
侧夹具（`expected_project_revision` 与来源失效的组合），属另一片。
`reasonLabel` 因此**只有映射、没有渲染层证据**——如实记在 §7.5，
不拿源码 grep 冒充 e2e。

### 7.3 一处与本片无关、但挡在前面很久的 e2e 故障

`e2e_life_project.py` 在**干净基线上也失败**（`git stash -u` 复跑确认），
报 `startup exited: 1`。根因链条有两处：

1. **`matchOutput` 把 stderr 丢弃**（`proc.stderr.on("data", () => {})`），
   于是唯一的报错就是「startup exited: 1」——最需要原因的那一刻，
   原因被吞掉了。**先把 stderr 打出来**，才看到真相：
   `PermissionError: 拒绝访问 %TEMP%\sora-life-e2e-*`；
2. 数据根建在 `tmpdir()` 下，**本机 `%TEMP%` 对子进程不可写**。
   改到 `output/e2e-scratch/`（`output/` 已是 artifact 目录且被 gitignore）。
   改完又撞见第二处：Playwright 自己的 artifact 临时目录同样建在
   `%TEMP%`（`EPERM: mkdtemp playwright-artifacts-*`），而**浏览器是在
   node 进程里启动的**，只改传给子进程的 `env` 不够，必须改
   `process.env`。

**这条门此前一直红着，没人看见**：AGENTS 记过「e2e 组件在 `perf_all` 里」，
但 `--quick` 会跳过它们，于是本会话前八片都没跑到它。修好之后这条 e2e
**一次跑通 12 步**。

### 7.3b 同一缺陷在全部六个 e2e 文件里（不止一个）

跑完整 `perf_all`（25 步）时 `shell-appearance-e2e` 仍红。查下来
**不是同一个实例，是同一类缺陷的六份拷贝**：`grep tmpdir() shell/e2e`
命中 6 个文件，`grep 'stderr.on("data", () => {})'` 命中 4 个。
`git stash -u` 确认在干净基线上同样红。

于是把同一修法**统一**到全部 e2e（life-project / appearance / memory /
copresence-shared / model-failure / ui）：

- 数据根与 Playwright temp 统一到 `output/e2e-scratch/`；
- **浏览器是在 node 进程里启动的**，所以 `process.env` 也必须改——
  只改传给子进程的 `env` 不够，这是我第一次尝试时漏掉的一步；
- `matchOutput` 一律**打印 stderr 尾部**（原来的空 handler 让最需要原因
  的那一刻没有原因）。

修完逐个实跑，全部通过：`e2e_memory` **13 步**、
`e2e_copresence_shared` **8 步**、`e2e_model_failure` **7 步**、
`e2e_appearance` **11 步**。

### 7.3c 一处固定的毫秒 sleep（`appearance.e2e.mjs`）

`e2e_appearance` 修好启动后仍红在一句：
`assert.equal(spoke.during, true, 'a playing segment means speaking')`。
原实现是**固定 `setTimeout(150)` 然后断言正在播放**——对一个 0.4 秒的
片段，150ms 在机器有负载时不够。这正是 AGENTS 写的「不要给测试写绝对
毫秒断言」的同一族。改成**轮询上升 + 与下降同一套 5 秒期限**，
三连跑稳定通过。

**这不是我引入的**（同一处基线也红），但它在门里，不修就不能说全绿。

### 7.4 Verification

- `shell_build.py` **SHELL_BUILD_OK**。
- `e2e_life_project.py` **LIFE_PROJECT_E2E_OK 12 步**（含新增 2 步）：
  「step history distinguishes the activity kind instead of printing it」、
  「the rendered history row is words, with the enum absent」。
  原有那条「已完成」断言**保留**，防回归连同既有行为一起固定。
- **负对照**：把模板改回 `{{ record.activity_kind }}` → e2e **转红**
  （`整理已有内容` 定位超时）。改回后 12 步全绿。
- 全量 pytest：见 §7.6。
- ruff 0.16.8 全范围：见 §7.6。

### 7.5 未做（明确不冒充）

- **§6 的 mode 轴仍未实现**（`virtual/cognitive/tool_backed/shared`），
  也仍无 `resume_token` / `last_progress_at` / `blockers` /
  `next_actions` 四列。本片**不假装它存在**。
- **`reasonLabel` 只有映射、没有渲染层证据**：见 §7.2。要在 e2e 里
  覆盖需要新增 Core 侧夹具，属另一片。
- **未在壳里加单测**：壳无测试框架（`package.json` 无 test 脚本），
  标签函数的单测需要先引入 vitest，属另一片。
- **不改 Core 任何一行**：本片是纯壳修复。

### 7.6 末道门

- 全量 pytest **2239 passed / 10 skipped / 3 xfailed**（1673s），零失败。
  （本片是纯壳修复，Core 用例数与上一片持平——这是预期，不是漏跑。）
- ruff 0.16.8 全范围 `All checks passed!`。
- `doc_claims.py` **DOC_CLAIMS_OK**。
- `shell_build.py` **SHELL_BUILD_OK**。
- `e2e_life_project.py` **LIFE_PROJECT_E2E_OK 12 步**。
- **六个 e2e 全部实跑通过**：`memory` 13 步、`ui` 9 步、
  `copresence_shared` 8 步、`model_failure` 7 步、`appearance` 11 步、
  `life_project` 12 步（见 §7.3b/§7.3c）。
- `perf_all.py`（**完整 25 步，不带 --quick**）**PERF_ALL_OK**——
  这是本会话第一次跑到全部 e2e 组件。
- `perf_all.py --quick` **PERF_ALL_OK**（8 步 47.7s）。
- 协议未改动，故无需重生成。