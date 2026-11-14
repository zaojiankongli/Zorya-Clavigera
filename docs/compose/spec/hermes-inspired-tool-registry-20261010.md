# Hermes 借鉴切片 · 工具注册表（2026-10-10）

状态：已实现（本切片）+ 借鉴路线（后续切片）
参考：`C:\Users\饶策\Desktop\Hermes-Agent专题\`（NousResearch/hermes-agent 0.20.0 专题精讲，
源码 verbatim 引用）；对应 Hermes 源码 `tools/registry.py` / `toolsets.py`。

## 1. 目的对齐

Sora 的目的是**桌面陪伴**：SQLite 单机事实库、零 Provider 默认、记忆/情绪/关系状态归
Core 所有、表现层可替换。借鉴 Hermes 不是为了变成通用 agent 框架，而是把它在
「工具存在/可见/可用三层分离」「记忆防注入」「SP 稳定前缀」上验证过的工程分寸吸收进来。

## 2. 差距分析与采纳决定

| Hermes 机制（章节） | Sora 现状 | 决定 |
|---|---|---|
| 声明即注册 ToolEntry + register() 冲突策略（05） | `capability/tools.py` 硬编码 if 链 + 静态 manifest；`skills.py` 的 capability 状态与工具完全脱钩 | **本切片采纳**：ToolSpec/ToolRegistry |
| check_fn 可用性探针 + 30s TTL + 60s 抖动宽限（05） | 无 | **本切片采纳**（内置工具 check_fn=None；机制为 Provider 依赖工具与 capability 门控铺路） |
| args（模型）/kwargs（运行时）结构性隔离（05） | 事实上已有（store/emit 不进 schema） | **本切片固化**为 handler 契约 `(args, **runtime)` |
| toolsets 纯数据分组 + 环安全展开（05） | 无 | **本切片采纳**（为 life-loop/gateway 差异化可见性铺路） |
| AST 导入发现 + 进程级可变单例（05） | — | **不采纳**：Sora 显式装配（冻结 onedir、启动确定性）；`build_default_registry()` 即自举 |
| deregister 帧回溯归属检查（05） | — | **暂不采纳**：无插件系统；引入插件时随 override 双钥匙一起补 |
| 三段式工具调度 concurrent/sequential/segmented（06） | 每轮单工具、max_tool_rounds 限轮 | **暂缓**：Sora 每回合工具量小，先保语义正确 |
| 记忆围栏 `<memory-context>` + sanitize + 流式清洗（10） | 记忆事实以 JSON payload + instruction_class 渲染（`runtime/context.py`），比围栏文本更强；无外部记忆 Provider、无围栏标签可泄漏 | **暂不采纳**；引入 external_content 实时来源（web/文件）时必须补流式 scrubber |
| SP 三层 stable/context/volatile + prompt 缓存不变量（16） | base(persona) 在前、动态 context items 在后（`PromptContextBuildResult.rendered`），已具稳定前缀形态 | **下一切片验证**：加「base 字节跨回合稳定」不变量测试 |
| 技能学习闭环 /learn（11） | SkillGrowthStore 有 trial/competence/claim_can_do，但未接到工具可见性 | **下一切片**：registry 可见性 × capability enabled 状态 |
| SessionDB FTS5 + 多进程重试（09） | SQLite + retention + revision fence 已相当 | 不采纳 |
| 上下文压缩 + CompressionCommitFence（12） | budget profile + drop 机制已有，无摘要压缩 | 暂缓（长会话出现压力再做） |
| Gateway/Cron/Delegation（13/14/19） | 陪伴形态不需要多平台/子代理 | 不采纳 |

## 3. 本切片实现

`core/src/sora/capability/tools.py` 重写为注册表驱动：

- `ToolSpec`（frozen slots dataclass）：name/toolset/risk/requires_approval/
  description/parameters/handler/check_fn；risk 枚举校验。
- `ToolRegistry`：
  - `register()` 三层冲突策略：同名同 toolset 静默刷新；同名跨 toolset 默认
    **拒绝并 return False**（记 error，不抛——启动期命名错误不该崩进程）；
    `override=True` 显式覆盖（记 info）。
  - `deregister()` 释放名字；`generation` 版本号供上层 memo。
  - `resolve_toolset()` 递归展开 includes，visited 集合在兄弟间共享（菱形只解析
    一次），环静默退化为空——工具集是配置数据，配错应退化不应崩。
  - `visible_names()`：toolset 成员过滤 + check_fn 过滤；同一 check_fn 单次调用内
    只探一次（第三级 memo）。
  - `dispatch(name, args, **runtime)`：unknown 抛 `ValueError("unknown tool ...")`
    保持既有失败记录形状。
- `_AvailabilityCache`：30s TTL + 60s 失败宽限两张表（生命周期不同）；探针异常
  等同 False；宽限期内失败**不入缓存**（下次重探，不固定住乐观判决）；每次真失败
  必打 warning（静默消失最难查）。时钟可注入（测试用 FakeClock）。
- `ToolRuntime` 增加 `registry` 参数（默认 `DEFAULT_TOOL_REGISTRY`），`_run_tool`
  改为 `registry.dispatch(name, args, data_dir=..., emit=...)`。审批流、幂等、
  TTL、evidence 记录、memory_boundary 全部保持 M1 契约不变。
- 向后兼容：`RISKY_TOOLS`/`AUTO_TOOLS` 由 specs 派生；`list_tool_manifest()`/
  `openai_tool_defs()` 签名不变（新增可选 registry 参数）；manifest 增加
  `toolset` 字段（IPC `tool.manifest` 消费方为壳展示，增量字段安全）。
- 内置三工具（notify/open_link/save_note）改为模块级 handler + `_BUILTIN_SPECS`，
  `build_default_registry()` 显式装配。

## 4. 测试

`tests/test_tool_registry.py`（新增 12 个用例）：跨 toolset 覆盖拒绝/override 放行/
同 toolset 刷新；generation 只在变更时 bump；deregister 释放名字；check_fn
TTL+宽限+异常+共享探针 memo（FakeClock 推进）；toolset 环与菱形；按 toolset 过滤
可见性；dispatch args/runtime 隔离与 unknown 报错；自定义 registry 走完整审批流
（proposed→approve→写入）；auto 工具立即执行；unknown 工具 fail-closed。

## 5. Verification

- `uv run ruff --version` = 0.16.8，与 `uv.lock` 一致；`ruff check` 新改文件全绿。
- 定向：`uv run pytest -q -c pyproject.toml ../tests/test_tool_registry.py
  ../tests/test_m1_tools.py ../tests/test_realmodel_tools.py` → 27 passed。
  （注意：显式传 `../tests/...` 路径会把 rootdir 抬到仓库根、丢掉
  `asyncio_mode=auto`，必须带 `-c pyproject.toml`；无参 `uv run pytest -q`
  走 testpaths 不受影响。）
- 全量：`uv run pytest -q` → **1868 passed, 10 skipped, 3 xfailed**（exit 0；
  修既有红之前是 1866 passed / 2 failed / 9 skipped / 3 xfailed）。

## 5.1 顺手修掉的两个既有红（与本切片无关，已证明先于本改动存在）

首跑全量 1866 passed / 2 failed；两个失败都用「stash 掉本切片改动后复跑仍红」
证明是既有问题，随后修复：

1. **`test_scenario_scripts.py::test_cross_day_scenario_passes_with_step_floor`**：
   子进程（scenario_cross_day.py）在 Windows 上把 stdout 重定向到文件时用
   locale 码页（cp936）写 CJK，而 `run_bounded` 按 UTF-8 解码 → 四个中文
   needle 全成替换字符；场景本身是过的（`SCENARIO_CROSS_DAY_OK (14 steps)`）。
   修法在中心位置：`sora/subproc.py` 给子进程环境强制
   `PYTHONIOENCODING=utf-8` + `PYTHONUTF8=1`（非 Python 子进程忽略之），
   并在 `tests/test_subproc_bounds.py` 加 CJK 往返回归测试。这是 AGENTS.md
   「引用代码属性而非机器属性」的编码版：解码契约不该随机器码页漂移。
2. **`test_install_hooks.py::test_hook_script_passes_bash_syntax_check`**（上一
   会话遗留的未跟踪 E12 WIP）：固定住的 `Git\usr\bin\bash.exe` 在本机环境下
   启动即 0xC0000142（DLL init failed），而 `Git\bin\bash.exe`（launcher
   wrapper）正常且 hook 语法检查通过。修法：候选表加入 `bin\bash.exe` 且优先，
   逐个用 `--version` 探活，取第一个真能跑的；全部不可用才 skip。意图不变
   （仍绕开 System32 的 WSL bash）。

修复后定向复跑：`test_subproc_bounds + test_install_hooks + test_scenario_scripts`
→ 8 passed, 1 skipped（skip 为既有的非 Windows 孤儿探针分支）。

## 6. 后续切片队列（按目的排序）

1. **SP 稳定前缀不变量**（Hermes 16）：✅ 已完成（见 §6.1）。
2. **capability×tool 可见性**（Hermes 11 + Sora skill-growth）：✅ 已完成
   （见 §6.2）。
3. **external_content 流式清洗**（Hermes 10）：任何外部内容源接入时，流式输出侧
   加状态机 scrubber（正则会被 chunk 边界分开）。
4. **工具执行升级**（Hermes 06）：出现每回合多工具需求时再引入分段调度。

### 6.2 capability×tool 可见性（已完成，2026-10-10）

位置与 §6 预告不同但更准确：门不在 `visible_names()`（那是注册表层的同步
探针世界），而在 **ToolRuntime**（它持有 SkillGrowthStore）。`ToolSpec` 增加
`capability: str | None` 字段；`ToolRuntime._capability_hidden_names()` 逐工具查
`SkillGrowthStore.capability_enabled(name)`，`visible_manifest()` /
`visible_openai_tool_defs()` 从 manifest/defs 里剔除被门控的名字；
`RunController`（runs.py:1142）优先调 `visible_openai_tool_defs()`，即**模型
每轮收到的 tool schema 就是门控后的**。app.py:349 装配时传 `skills=skills`。

fail-closed 三路（对齐 spec capability-skill-growth-v1「能力来自注册表，
不由 LLM 自报」）：未注册的能力藏工具；注册但未 enabled 藏工具；能力状态
读不出（异常）也藏。版本化重注册（同名多行）取「任一行 enabled」语义。

**存在 ≠ 可见**（Hermes 注册窄腰的哲学延伸，用测试固定）：被门控藏起来的
工具只是不进模型 schema；IPC 直接 propose（用户发起）仍按注册解析放行——
藏是「模型不能自主伸手拿」，不是「能力被删除」。IPC `tool.manifest`
（server.py:453）因此**有意**用未门控的 `list_tool_manifest()`：manifest 是
存在面（壳展示用），模型 schema 才是可见面；两层分离与 Hermes
existence/visibility 分层一致。

Verification：`tests/test_capability_gating.py` 6 用例（未注册藏/禁用→启用
解除/状态不可读 fail-closed/无 skills store 时门惯性地保持旧形态/
RunController 端到端只发可见工具/存在≠可见）。定向
`uv run pytest -q -c pyproject.toml ../tests/test_capability_gating.py
../tests/test_tool_registry.py ../tests/test_prompt_stability.py`
→ 24 passed。

> **补记（2026-10-17）：本节的「已完成」当时只覆盖了门本身，没有覆盖读数。**
> 上面 6 条用例**全部**直接测 `ToolRuntime.visible_*`，**没有一条**测
> catalog 适配器 `_ToolRegistryAdapter`。而适配器读的是同步的
> `registry.visible_names()`，从未咨询异步的能力门——于是
> `capabilities.list` 把被门控隐藏的工具报成 healthy/visible，
> 与模型实际 schema **反着**。已在
> `capability-diagnostic-agreement-20261017.md` 修复并补 4 条用例
> （含负对照：改回旧写法后 3 条新用例红、8 条旧用例仍绿）。
> 门（`ToolRuntime`）的实现本来就是对的，坏的只有**给用户看的那个数**。
> 教训与本仓既有纪律一致：**集成路径上的一句"已完成"，要用装配后的对象验证，
> 而不是用自建 fixture 验证。**

### 6.1 SP 稳定前缀不变量（已完成，2026-10-10）

现状核查：`persona/assembly.py` 的 base = 静态 profile 文本 + nickname/offline
运行时后缀，无时间戳；`PromptContextBuildResult.rendered = base + "\n" + items`
（动态项只追加在后）。即 Sora **已经满足** Hermes 三层 SP 的稳定前缀形态——
缺的不是实现，是把它固定成不变量，防止未来贡献者把易变字节塞进稳定层
（Hermes 的 prompt 缓存不变量：稳定前缀每变一个字节，全轮缓存全 miss）。

新增 `tests/test_prompt_stability.py`（5 个用例）：
- persona base 对相同输入逐字节确定（离线/在线两模式）；
- base 不含当前日期/时间的任何常见渲染（`datetime.now()` 进 persona 会先红在这里）；
- rendered 以完整 base 字节开头，尾部恰好是选中项按序换行拼接（结构固定）；
- 两个动态内容完全不同的回合，其公共前缀长度 ≥ len(base)（分歧点永不早于
  稳定层末尾）；
- 预算把全部可选项挤掉时 base 原样存活。

Verification：`ruff check` 绿；`uv run pytest -q -c pyproject.toml
../tests/test_prompt_stability.py` → 5 passed。
