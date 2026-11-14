# 技能面板第一次可以被用户碰到：`skill.*` 终于有壳侧消费者

日期：2026-10-17（本目标第 9 回合）
本片承接：`capability-step-overwrite-20261017.md`

## 1. 这一片修的是什么

`docs/spec/capability-skill-growth-v1.md` §15 五条验收的最后一条：

> 用户可以查看、禁用和删除每个技能。

Core 从第 1 回合起就满足了它：命令在 `HANDLERS` 里、payload 有用例守着、
禁用与删除的语义逐片固定过（撤销≠删除、用户重新启用是唯一恢复路径……）。

**但 `shell/` 一个 `skill.*` 都没发过。**

于是这一条验收线在前 8 个回合里**从应用里根本走不到**：
命令齐了、数据库对了、测试绿了，而人在界面上看不到任何一个技能。
前 8 片把这件事**只写在文档的「仍然存在的问题」里**，没有任何一道门守着它。

**用户碰不到的能力，不算交付的能力。**

## 2. 做了什么

| 文件 | 改动 |
|---|---|
| `shell/src/components/SkillsPanel.vue` | 新增：列表 + 启用/停用 + 删除 |
| `shell/src/composables/useCompanion.ts` | `skill.list/enable/disable/delete` 四个动作 + `SkillCapability` 类型 |
| `shell/src/App.vue` | 挂载面板，`navigate("skills")` 时**按需读取** |
| `shell/src/components/AppNavigation.vue` | 「一起做点事」组里加「她会的」 |
| `shell/e2e/_skills-panel.e2e.mjs` | 新增：真实浏览器 + 真实路由的 13 条断言 |
| `tests/test_skill_shell_reach.py` | 新增：4 条源码级消费者断言 |

### 2.1 两个 Core 判定不许合成一个开关

`status` 与 `can_claim` 是两个独立判定，面板显示成**两个词**：

| Core 状态 | 面板文字 |
|---|---|
| `enabled` + `can_claim` | 可以帮上忙 |
| `enabled` + 未测过 | 还没试过 |
| `enabled` + 测过但不够 | 还在练习 |
| `disabled` | 已停用 |

合成一个 on/off 开关会**正好藏掉这些切片要暴露的那个状态**：
「她会这套做法，但还没证明能做」。

### 2.2 `confidence === null` 不许画成 0

`null` 是「从未测过」，`0.0` 是「测了不行」。画成 `0%` 是**替 Core 说了一句它
刻意没说的话**。面板显示「未测过」，测试按行断言（见下）。

### 2.3 打开时读取，不轮询

技能只在一个回合学到时变化，很稀有；轮询出来的陈旧列表会**为已经不存在的行**
提供「启用/删除」按钮。所以 `navigate("skills")` 时读一次。

## 3. 我在这一片里踩的坑（都是**测试脚手架**的，不是产品的）

这一片的调试时间几乎全花在 e2e 上，连着四次「面板没数据」，每次原因都不同。
**四次都不是产品缺陷**——这正是把它们的成因写下来的理由：

### 3.1 `addEventListener` 是空的 → 每个 send 都永远挂着

第一版 stub 把 `addEventListener()` 写成**空函数**。`hello.ack` 走 `onmessage`
能到（面板渲染了），但 `send()` 的 promise 是靠
`connection.addEventListener("message", onMessage)`（`useCompanion.ts:339`）
来兑现的。

于是：问候收得到、**每个请求都永远不 resolve**。表象是「面板没拿到数据」，
真相是「答复根本没有投递」。

stub 必须**同时**实现两个通道，而且它们是**不同用途**的：
`onmessage` 收未经请求的推送，`addEventListener` 兑现每个在飞的请求。

### 3.2 构造函数 microtask 里问候 → 竞态丢掉

`useCompanion.ts:487-488` 在 `new WebSocket()` 之后**同步**赋值 `onopen` 与
`onmessage`。所以在构造函数里的 microtask 发问候，**早于**这两个赋值，直接丢。

改成 macrotask（`setTimeout(..., 0)`）+ 收到 `auth` 时再问候一次，与顺序无关。

### 3.3 `addInitScript` 传进去的数组是**副本**

断言读的是 Node 侧那个 `sent`，它**永远是空的**——页面里改了 16 次请求。
`SENT: []` 让人以为一个请求都没发；实际 `__TYPES` 里明明是
`[..., "life.status", "skill.list"]`。

**教训：断言必须读页面里的数组**（`page.evaluate`），不能读 Node 侧的闭包变量。
这一条差点让我把「产品没发命令」写成结论——它其实是**测试在看错的地方**。

### 3.4 `onboarding.state` 必须是 `"completed"`

写 `"complete"`（少一个 d）会让引导遮罩留在页面上，**拦截所有点击**，
表现为「点击超时」。正确值是 `core/src/sora/application/onboarding.py:23`。
（我还在 `Get-Content` 的输出里把中文当成乱码，误判过 `ui.e2e.mjs`「文件坏了」；
用 `ReadAllBytes` + UTF-8 解码核回，文件是好的，乱码只是控制台渲染。）

### 3.5 我自己的一条错断言

「null 不画成 0%」原本写成 `!text.includes("0%")` —— 卡片上还有
`confidence: 0.8`，渲染成 **`80%`，而 `"80%"` 含有子串 `"0%"`**。
断言因为**错误的理由**失败。改成按行 `!/\d+%/.test(rowText)`。

## 4. 关于 `scripts/e2e_ui.py`（本片写作时是红的，**已复核并修正结论**）

本片写作期间（约 06:00–06:27）`uv run python scripts/e2e_ui.py` 是**红的**，死在
`.backup-list`（备份面板），与本片无关：`shell/e2e/ui.e2e.mjs` 当时自 10/16 00:50
起未被碰过，且全文没有任何 `skills` 引用。

**第 11 回合复核（11:00 左右）：它现在是绿的**，9 步全过，包括我当时失败的那一步
`settings: backup create + verify`。

成因已查明：`shell/e2e/ui.e2e.mjs` 的 mtime 是 **10/17 07:40:14**，
**晚于**本片那次运行——它的所有者在此之间修好了它。
（真正的修复是 `env: { ...process.env, SORA_PACING: "off" }`：关掉回复停顿，
夜里跑就不会因为 pacing 抛硬币而停顿。）

所以本片当时**「不是我的锅」是对的，但「它坏了」也是真的**——那是它自己的一处真实
故障，不是 flake。当时我因为 stash 对照被其它切片未提交的 WIP 干扰而**只报事实不报
结论**，这个克制的做法事后看是对的；但它也说明**「无法对照」时不该把怀疑留在原地**：
本片之后没再复核，于是「可能是别人的问题」这句在文档里挂了两个回合。

## Verification

**门**：

| 门 | 读数 |
|---|---|
| `pnpm build`（含 `vue-tsc --noEmit`） | **绿**，exit 0 |
| `ruff check src ../tests scripts ../scripts` | `All checks passed!` |
| `pytest ../tests/test_skill_shell_reach.py` | **4 passed** |
| 全量 `uv run pytest -q` | **2783 passed / 9 skipped / 3 xfailed / 0 failed**，exit 0（583.12s）。上回合 2777，本片 +4 `test_skill_shell_reach` 与其它切片的增量，合计 +6 |
| `generate_protocol.py` | 只增 `skill.enable/disable/delete`，无意外漂移；fixtures 无变化 |

**浏览器 e2e（真实 Vite + 真实路由 + 真实点击，13 条断言全绿）**：

```text
PASS  nav entry opens the skills panel
PASS  panel sends skill.list on open
PASS  renders one row per skill
PASS  strips the skill: prefix
PASS  enabled + claimable reads as ready
PASS  enabled but unmeasured reads as untried
PASS  disabled reads as stopped
PASS  null confidence is not rendered as a score
PASS  confidence renders as a percentage
PASS  enable sends skill.enable with the bare id
PASS  disable sends skill.disable with the bare id
PASS  delete sends skill.delete with the bare id
PASS  no uncaught page errors

13/13 checks passed
```

**可证伪性（两次独立负对照，实跑）**：

1. **去掉 `navigate` 里的按需读取**（改 `App.vue` 后跑 e2e）：
   `skill.list` 从 wire 上**消失**，6 条断言转红。还原后 13/13。
   （第一次跑这个对照时锚点用 `\n` 而文件是 **CRLF**，对照**没生效**，
   却报 13/13 —— 脚本自己打出 `ANCHOR MISSING`。改成 `\r?\n` 才真正生效。）
2. **把 shell 退回本片之前**（stash 三个文件 + 移走面板）跑
   `test_skill_shell_reach.py`：**4 failed**。这条对照证明这 4 条断言
   **在前 8 个回合里都会红**——它们守的正是那个一直没人守的缺口。

**e2e 的真实性**：它走 `nav` 点击（不是直接挂载组件）、走真实的
`useCompanion` 的 `send`（不是替身）、并断言**真实发出的命令名与 payload**。
stub 只替换了 WS 与 Tauri bridge 这两条进程边界。

## 仍然存在的问题（写明）

- **`record_activity_outcome` 仍然没有生产调用者**（第 7 片起就有意如此）。
- §12 的 13 个 API 里，**9 个仍然完全不存在**。
- 面板**没有 i18n**、没接语音，删除**没有二次确认**（当前点一下即删；
  `skill.delete` 是硬删，Core 侧不可撤销）。
- **选项 B（真实工具）与 C（§9 `execution_plan_hash` 权限模型）仍未开始。**
- 未跑：`perf_all.py` 全量、`eval_all.py`、`cargo test`、冻结烟测。
- `scripts/e2e_ui.py` 红（见 §4，非本片）。
- **仍未提交。**
