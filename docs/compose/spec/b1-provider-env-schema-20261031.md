# B1 · Provider 配置面：一份声明，生成三面

> 2026-10-31 · 状态：**已实现并验证** · 上游依据：
> `new-architecture-and-astrbot-survey-20261031.md` §3.2 B1（该调研把这条列为**最高优先级**）

## 1. 学的是什么（以及刻意不学的部分）

AstrBot 用一份 `_conf_schema.json` 同时驱动**校验**和**表单渲染**：
schema 递归进 `ConfigItemRenderer.vue`，字段的 `type / description / hint /
default / options / slider / secret` 既被后端读取，也直接长成前端控件。

我们借的是**这个形状**：一份声明描述配置面，所有消费方从它派生。
不借的是运行时的那套——插件动态加载、任意表达式条件显示、跨面板选择器。

**而且有一条我们做得比它好，不能为了"像它"而退回去**：AstrBot 的
`secret: true` **只遮罩 UI**，值仍以明文躺在 `data/config/<plugin>_config.json`。
我们的密钥走 DPAPI 当前用户加密（`sora.config.encode_provider_secret`），
所以本片只把 `secret` 当**声明标记**（驱动表单提示与测试），
**加密规则留在 `is_provider_secret_name` 原地不动**。

## 2. 修的是什么问题（有账可查）

新增一个 Provider 变量原本要同时改三处，而这三处**已经漂移过**：

```
PROVIDER_ENV_ALLOWLIST   13 -> 14 -> 18 -> 22 -> 36 -> 43 -> 44
```

七次手工改动。两种失败都是**静默**的：

| 漏掉的地方 | 失败形态 | 历史证据 |
|---|---|---|
| Rust 白名单 | 键在 spawn 时被丢弃。手写配置文件**直接启动 Core 时生效、从壳启动时无效**——同一个文件，两种行为 | `core_process.rs` 原文记着：`SORA_OMNI_REALTIME_*` 因缺白名单「the shell silently dropped the keys at spawn, which is the worst failure shape: same file, different behavior per launch path (D3)」 |
| Vue 表单 | 字段**根本不存在**，不是报错。该键永远无法从应用内设置 | `ProviderConfig.vue` 里 6 个 key 的 `set(...)`/`fill(...)` 成对手工维护 |
| Rust 数组长度与条目数 | `[&str; 44]` 与列出 43 条可以并存，只有恰好去数它的测试才会发现 | 原测试只断言 `len(entries) == count` |

## 3. 实现范围

### 3.1 唯一声明

`core/src/sora/provider_env.py`：`PROVIDER_ENV_FIELDS`（44 条），
每条带 `key / group / label / widget / hint / placeholder / default / options /
secret / note`。纯数据，只 import 标准库，因此落在 L0 层。

### 3.2 一个生成器，两个签入产物

```powershell
cd core; uv run python scripts/generate_provider_env.py
```

| 产物 | 消费者 | 原来是什么 |
|---|---|---|
| `shell/src-tauri/src/provider_env_generated.rs` | `core_process.rs` 用 `include!` 引入 | 82 行手写数组 + 注释 |
| `shell/src/composables/providerEnvSchema.generated.ts` | `ProviderConfig.vue` 用 `v-for` 递归渲染 | 每字段一个 `ref` + `fill()` + `set()` 三处手写 |

两个文件头都写 `DO NOT EDIT`。

### 3.3 迁移是**等价替换**，不是重新发明

动手前先做了回归核对：把生成列表与手写列表逐项比。

```
old count 44   new count 44
old-only: []   new-only: []
```

**同一批 44 个键，零增零减。** 顺序不同（生成器按声明顺序），
但三处消费方都不依赖顺序（`is_provider_secret_name` 是子串匹配、
`sanitize_provider_env` 收集进 `BTreeMap`、表单按 `group` 分组渲染）。

唯一保留在声明里的历史知识：`SORA_QQ_TOKEN_BASE_URL` 因含 `TOKEN` 子串被
DPAPI 包裹。这是 fail-safe（两个读端都能 round-trip），**故意不改**——
为它开一个豁免会削弱这条规则对真正密钥的作用。原注释已迁进 `note`。

## 4. 验证

| 检查 | 结果 |
|---|---|
| `cargo check` | 干净，**零警告**（`include!` 后原来的 unused-doc 警告已修） |
| `cargo test` | **59 passed, 0 failed** |
| `SHELL_BUILD_OK` | 通过（`vue-tsc --noEmit` + vite build） |
| `SHELL_LINT_OK` | 通过 |
| `ruff check src ../tests scripts ../scripts` | `All checks passed!` |
| `tests/test_provider_env_schema.py` | **15 passed**（新增文件） |
| `tests/test_provider_env_file.py` | 9 passed（3 处断言改到声明层） |
| `tests/test_chat_run_error_visible.py` | 5 passed（白名单断言改指生成文件） |
| **全量** `uv run pytest -q` | **4079 passed, 10 skipped, 2 warnings in 1877.81s (0:31:17)**，0 failed（补完 §4.3 接线与 §4.4 条件显示后的读数；4073 → 4079 的 6 条是条件显示的门禁） |

全量从上一轮的 4058 涨到 4073，多出的 15 条就是本片新增的
`tests/test_provider_env_schema.py`。

### 4.1 负对照：证明这道门真的会红

从生成的 `.rs` 里删掉一行 `SORA_RERANK_MODEL`，再跑 schema 测试：

```
FAILED test_the_generated_rust_allowlist_is_current
FAILED test_the_generated_rust_count_matches_its_entries
2 failed, 13 passed
```

其中第二条正是历史上那种形状：`PROVIDER_ENV_ALLOWLIST: [&str; 44]` 而只列出 43 条。
恢复（重新生成）后 15 项全绿。

另有一个生成器守卫的负对照：`duplicate_keys()` 返回非空时
`main()` 返回 1 且**一个文件都不写**（`test_the_generator_refuses_a_duplicate_before_writing`
用 monkeypatch 注入重复键断言 `tmp_path` 下没有产物）。

### 4.2 真实浏览器旅程：`shell/e2e/settings-form.e2e.mjs`

上面 §6 曾把「一次真实点击都没有」列为本片最大缺口。现已补上，并注册进
`perf_all.py` 常驻门禁（`shell-settings-form-e2e`）。真实 Core + 真实 WS +
真实浏览器，只 mock Tauri 桥；且是**记录式**桥（`provider_config_get` 会回放
上一次 `provider_config_set` 写进去的值），所以存完再读的往返是真的。

12 步，全过：

```
PASS  settings page renders the generated provider form
PASS  the form renders a field per declared key — 44 field rows
PASS  a typed text field reaches provider_config_set — "https://gateway.e2e.example/v1"
PASS  the payload carries the whole declared surface — 44 keys written
PASS  a select writes the chosen option value — openai-compatible-default
PASS  an on switch writes the truthy value — "1"
PASS  an on switch is still on after the reload that follows save
PASS  an off switch sends the empty string (delete), not a falsey literal — ""
PASS  the off switch removes the key on disk — []
PASS  a secret field renders as a password input — password
PASS  ticking 'show plaintext' reveals secret fields — text
PASS  the run produced no page errors
```

**为什么开关那两步值得单独存在**：`SORA_QQ_PAIRING` 的 `true-value="1" /`
`false-value=""` 是**生成器检查不到的约定**（声明里只写了 `widget: "switch"`）。
关掉时若写成 `"0"` 或 `"false"`，合并层不会删键，而 Core 里任何
`os.environ.get()` 都会把 `"0"` 读成真——一个"关掉的开关仍然开着"的静默缺陷。
这两步是唯一能固定它的东西。

**负对照**：在 `save()` 里加一行 `if (field.key === "SORA_OPENAI_BASE_URL") continue;`
（正是 B1 要消灭的那类"某个字段没被写"），旅程**当场变红**：

```
PASS  settings page renders the generated provider form
PASS  the form renders a field per declared key — 44 field rows
FAIL  a typed text field reaches provider_config_set
```

恢复后 12 步全绿。

### 4.3 加一条旅程要过三道已有的分类门（我一开始漏了，全量把我拦下）

新旅程加了之后，**全量立刻 3 红**——全是指向既有门禁，而不是我写错：

| 门禁 | 它问的问题 | 我的第一版 |
|---|---|---|
| `test_verify_tree_gate.py::test_every_journey_is_either_in_the_tree_or_explained` | 这条旅程是**每棵树都跑**，还是只属于 opt-in 的 perf 组？两者都不在就是红 | 没登记 |
| `test_packaged_journey_member.py::test_every_journey_that_launches_core_is_run_against_the_artifact` | 旅程 import 了 `coreTarget.mjs` 就必须也在**打包产物**上跑 | 没登记 |
| `test_packaged_journey_member.py::test_every_shell_member_is_classified_for_the_artifact` | 每个 shell 成员都要回答「打包产物是不是它的被测对象」 | 没分类 |

顺带说明：我一度自己写了 `tests/test_every_journey_is_registered.py` 想补这条，
写完后发现**它已经存在**（就是上表第一条），而且既有那道更严格——它不只要求登记，
还要求**二选一并给出理由**。重复门禁已删除，只保留接线。

三处接线（不是绕过）：

1. `core/scripts/verify_tree.py` 的 `JOURNEYS`（每棵树都跑；实测 ~25 s）
2. `core/scripts/e2e_ui_packaged.py` 的 `JOURNEYS`（它经 `coreTarget.mjs` 启动 Core，
   机械规则要求它上产物）
3. `tests/test_verify_tree_gate.py` 里的 `len(JOURNEYS) == 13` → `14`
   （注释记着 `13 -> 14: + e2e_settings_form.py (B1)`）

## 4.4 条件显示：借形态，不借表达式语言

上一轮我自己写下一条退步：原来 `ProviderConfig.vue` 有
`v-if="modelProfile === 'openai-compatible-default'"` 这类按档位显隐，
生成后 44 个字段全列出来——用户会看到一堆当前档位根本用不到的空字段。

### 为什么不照抄 AstrBot

它的 `_conf_schema.json` 支持**任意表达式**做条件显示。这一半我**不借**：
配置里放一个表达式语言，等于在设置页里塞一个没有测试的小解释器，
而且它能读任何东西。我们真正需要的只是**两个字段**的版本。
所以借的是"声明能表达条件"这个**形态**，表达方式换成可校验的数据：

```python
VisibleWhen(key="SORA_MODEL_PROFILE", values=("openai-compatible-default",))
```

命名常量三条：`OPENAI_PROFILE` / `OMNI_PROFILE` / `TTS_PROFILE`。
15 个字段带上条件（网关 5、MiMo 5、Omni 5），其余 29 个无条件。

### 为什么数据版更强

任意表达式**没法被检查**；两字段条件**可以**，而且能查的恰好是最危险的那一种失败：

> 条件里写的值，控制它的那个 select **永远产生不出来** → 这个字段**永久不可达**，
> 而表单照常渲染、载荷照常正确、没有任何一处报错。

`test_every_condition_names_a_value_its_select_can_produce` 就是固定这个的。
另外两条：条件不能自指、不能成环（A 由 B 控、B 由 A 控会两个都藏掉）。

### 隐藏是**纯表现层**，这一点有专门的测试

手写表单用 `v-if` 藏行，但 `ref` 值还在、`set()` 照发，所以换档位**不会**清掉
另一档的配置。生成版必须保持同样的语义，否则"切到离线档再切回来"就把网关密钥删了。
两条断言把它固定：`test_a_hidden_field_still_sends_its_value`（读源码，
`save()` 不许调用 `isVisible`）与 e2e 的实跑（打一个字 → 藏起来 → 再显示 → 值还在；
且离线档保存时载荷里**仍有**那个隐藏的 key）。

### e2e 从 12 步涨到 17 步

```
PASS  the form renders exactly the declared, currently-visible fields
      — 29 field rows (44 declared, 15 conditional, offline profile)
PASS  gateway keys are hidden under the offline profile — rows: 29
PASS  gateway keys appear when the gateway profile is chosen
PASS  the other profile's keys stay hidden
PASS  a value typed before hiding is still there after revealing — sk-e2e-kept-value
PASS  a hidden field still sends its value on save — "sk-e2e-kept-value"
```

第一行原来写的是 `fieldCount >= 40`——**那正是漏掉条件显示时也照样绿的那种断言**。
现在改成精确等于 29，并在失败信息里写清 44/15/offline 的来历。

**两个负对照都跑了**：

| 注入的缺陷 | 结果 |
|---|---|
| `isVisible()` 直接 `return true`（忽略条件） | `FAIL … 44 field rows` |
| `save()` 里 `if (!isVisible(field)) continue`（藏起来的字段不再发送） | `FAIL … 34 keys written` |

第二个尤其值得记：键数从 44 掉到 34，不是报错，是**静默少写**。

## 5. 新增门禁清单（`tests/test_provider_env_schema.py`）

- 声明自洽：无重复键、无未声明分组、键名匹配 `SORA_[A-Z0-9_]+`、
  `select` 的默认值必须在选项里（否则首屏是空白框）。
- 生成物与声明一致：Rust 列表逐项相等且顺序一致、长度与条目数一致、
  `.rs` 里**不许**再出现第二份手写列表、TS 键列表与分组顺序一致。
- 密钥语义：每个 `secret: true` 的字段必须被 `is_provider_secret_name` 命中
  （否则会**明文写入磁盘**）；反过来，看起来像密钥却没标记的字段必须显式登记在
  `ENCRYPTED_BUT_NOT_SECRET` 里（目前 3 条：一个 URL、两个预算计数），
  这样**新**的漏标凭据藏不进去。
- 纪律：两个产物头部必须写 `@generated ... DO NOT EDIT`；
  `AGENTS.md` 必须记着这条重新生成命令。

## 6. 没做 / 没验证的（诚实清单）

- ~~**没有真机 UI 走查**~~ → **已补**，见 §4.2。注：补的是
  「打开设置 → 填字段 → 保存 → 读回来的样子是否一致」，**不是**完整的
  「重启 Core 后配置真的生效」——后者要真实 Provider，仍然是空的。
- ~~**条件显示退化成了"全展示"**~~ → **已修**，见 §4.4。
- **未验证：`switch` 控件经生成器后的往返**。`true-value="1" / false-value=""`
  沿用了原来 `SORA_QQ_PAIRING` 的约定，但没有一条测试证明
  「打开开关 → 存 → 读回来仍是开」。
- 没有为「加一个新 Provider 变量」写一个端到端示范用例（改声明 → 生成 →
  三面同步）。§4 的负对照只证明了漂移会被抓，没证明新增流程的总步数真的从三处变成一处。
- `ProviderConfig.vue` 的模板仍是手写的 `v-for`；**渲染逻辑**没有生成，
  只有**数据**是生成的。如果要让"控件长什么样"也进声明，是下一片的事。

## 7. 与调研文档的关系

调研 §3.2 B1 的验收样式是：

> 删除 Rust 侧手写白名单常量后编译仍过；新增一个 Provider 变量的改动只出现在一处声明里，
> 且有测试断言三个消费面同源。

- 第一条 **已达成**：`core_process.rs` 里已无 `PROVIDER_ENV_ALLOWLIST: [&str;`，
  改为 `include!("provider_env_generated.rs")`，且 `cargo check`/`cargo test` 全绿。
- 第二条 **达成**：Python 声明 → Rust 白名单 → Vue 表单，全部由一处派生。
- 第三条 **达成**：`test_the_generated_rust_allowlist_is_current` 与
  `test_the_generated_form_lists_every_declared_key` 各盯一面，
  负对照已证明会红。

调研同时说"三处漂移过一次就是 bug"。本片没有修那个 bug 本身，
而是**把这类 bug 的成因移除了**。
