# Sora / 早空 — Agent 工程约定

## 权威文档

1. `docs/spec/desktop-companion-revival.md` — 产品行为
2. `docs/spec/companion-architecture-v2.md` — 架构契约（ADR）
3. `docs/spec/sora-overall-plan.md` — 阶段顺序与验收（**唯一交付路线图**）
4. `docs/compose/spec/*.md` — 各实现切片（含 `milestone-m0-c5.md`）

冲突时：产品规格 > 架构契约 > 路线图 > 专题 v1 > 实现切片报告。

## 硬约束（不可默默违反）

- SQLite 是单机事实库；对象仓只存字节。
- 零 Provider：未配置不得连接 Chat/TTS/ASR/Embedding/Vision/Omni。
- ADR-06：loopback WS；**token 不进 URL/日志**；鉴权为首条 `auth` 消息。
- ADR-09：Core 默认 PyInstaller onedir；用户数据在 `%LOCALAPPDATA%\Sora\{data,...}`，不写安装目录。
- Vault：convenience = DPAPI current-user；privacy = 密码 KEK。
- 表现层：Core 只发语义 Presentation；渲染通过 `AvatarRenderer` 端口替换。
- 记忆/情绪/关系状态不得由 UI 或 Provider 私自拥有。
- Reflection 必须带 evidence；private inner 不默认外传；disabled 语音不假装出声。

## 结构门禁（改代码结构前先看）

- **分层**：`core/src/sora` 只许向同层或更低层 import（L0 config/protocol → L1 ports/store/continuity
  → L2 cognition/presence/inner/persona/gateway → L3 capability/application → L4 runtime → L5 ipc
  → L6 app）。由 `tests/test_architecture_layers.py` 静态检查，函数内延迟 import 也算；
  例外进 `ALLOWED_UPWARD` 并写理由，只减不增。
- **评测代码**（`evaluation*`、`*_eval`、`performance`、`reporting`、`quality_diagnostics`）
  必须从 `sora.__main__` 不可达，不要在生产包的 `__init__` 里重导出它们。
- **IPC 命令**：新命令加在 `ipc/handlers/<域>.py` 的 `HANDLERS` 表里，不要在
  `handle_command` 里写 if 分支（`tests/test_ipc_dispatch.py` 会拦）。
- **ADR 与依赖**：增删 Python 运行依赖时同步改 `companion-architecture-v2.md` §3.1
  （`tests/test_adr_packages.py` 会拦）。
- **ADR 与表**：新增/改名表时同步改 `companion-architecture-v2.md` §5（ADR-04）表组的
  "实际"列（`tests/test_adr_tables.py` 对照全新迁移出的库双向核对）。
- **建表单源**：每张表在源码里只能有一条 `CREATE TABLE`；迁移和 `ensure_schema` 共用一个
  `ensure_*_tables(conn)`（见 `store/db.py` 的 needs / companion_life），
  `tests/test_ddl_single_source.py` 会拦。
- **CoreContext**：`ctx.X` 必须是 CoreContext 声明过的属性；构造后再赋值只限
  `LATE_BOUND`/`SESSION_STATE` 两张名单（各带理由），声明了没人读的属性要删
  （`tests/test_core_context_contract.py`）。

## 布局

```text
core/     Python 3.12 + uv（src/sora）
shell/    Tauri 2 + Vue 3 + TS
packages/protocol/  schema/fixtures/TS
tests/    pytest（在 core/ 下用 uv run pytest）
docs/     设计与 compose 规格
installer/ NSIS 骨架
```

## 开发命令

```powershell
cd core
uv sync --extra dev --extra vector
uv run python scripts/install_hooks.py  # 可选：装本地 pre-push perf 快门（SORA_SKIP_PERF=1 显式跳过）
uv run ruff check src ../tests scripts ../scripts
uv run pytest -q
uv run python scripts/acceptance_smoke.py
uv run python scripts/eval_all.py  # 统一离线评测与 JSON 报告；Provider 默认跳过
uv run python scripts/eval_all.py --component C1  # 只跑检索/记忆评测 profile
uv run python scripts/eval_c0_chinese.py  # 单独调试 C0 用例
uv run python scripts/compose_offline_report.py `
  --quality-report dist/eval-report.json `
  --performance-report dist/stmt-attribution.json `
  --out dist/offline-profile.json
uv run python scripts/generate_protocol.py
# 性能与规模：跑全部测量脚本（--quick 跳过长场景）
uv run python scripts/perf_all.py
uv run python scripts/perf_all.py --quick --component ai-runtime
uv run python scripts/perf_all.py --quick --json-out dist/perf-suite.json
uv run python scripts/first_token.py --json-out dist/first-token.json
uv run python scripts/turn_cost.py --json-out dist/turn-cost.json
uv run python scripts/cancel_latency.py --json-out dist/cancel-latency.json
uv run python scripts/perf_baseline.py --only turn --json-out dist/turn-baseline.json
uv run python scripts/startup_time.py --json-out dist/startup.json
uv run python scripts/db_growth.py --turns 50 --json-out dist/db-growth.json
uv run python scripts/compose_offline_trend.py `
  --profile dist/offline-profile.json `
  --label current `
  --json-out dist/offline-trend.json `
  --html-out dist/offline-trend.html
uv run python scripts/compose_offline_trend.py `
  --profile dist/offline-profile-previous.json `
  --profile dist/offline-profile.json `
  --label previous --label current `
  --json-out dist/offline-trend-comparison.json
uv run python scripts/compose_offline_report.py `
  --baseline-profile dist/offline-profile-previous.json `
  --baseline-label historical-salience `
  --fail-on-gate
# 壳必须能构建（改了 shell/ 就跑）
uv run python scripts/shell_build.py
# 壳的前端契约（改了 shell/src 就跑）：ESLint flat config 在 shell/eslint.config.mjs，
# 开发时等价命令是 `cd shell; pnpm lint`（= eslint . --max-warnings 0）。
# 它管的是 build 管不到的那一类：Options API、模板引用写法、非 scoped 样式、
# 非空断言、`any`，以及**类型感知**的那一类（悬空 promise、`[object Object]` 字符串化、
# 模板字面量里的 unknown）。排版类规则刻意不开（见 spec 文档）。
# 注意：`no-unnecessary-type-assertion` 是**故意关掉**的——ESLint 走 .vue shim 会误报，
# 而 vue-tsc 会拒绝它的 autofix（配置里有理由，tests/test_shell_lint_contract.py 钉着）。
uv run python scripts/shell_lint.py
# 浏览器 e2e：真实 Core + 真实 WS + 真实浏览器（改了 shell/ 或协议就跑）
# 五条旅程都在 perf_all 的门里（e2e_memory / e2e_ui / e2e_appearance /
# e2e_life_project / e2e_model_failure）；单跑某一条：uv run python scripts/e2e_ui.py
uv run python scripts/e2e_memory.py
# 原生层自检（量打包后浮窗的原生行为：置顶/不占任务栏/穿透/拖动）：
#   uv run --project core python scripts/native_selfcheck.py --package dist\sora-portable-N
#   打包流程自带这一步：scripts/package_portable.py（--selfcheck auto|on|off）；
#   退出码 0=全过 / 1=有没过 / 2=没量到 / 3=有跳过 —— 「没量到」不是「通过」
# 冻结：powershell -ExecutionPolicy Bypass -File scripts/build_core_exe.ps1
#   （不带 -ExecutionPolicy Bypass，默认策略会以「not digitally signed」拒绝，
#     构建根本没开始；这条命令 2026-10-17 实测才补上）
#   然后：uv run python scripts/frozen_smoke.py —— 冻结产物**能起且能服务**才算数，
#     只构建不等于能跑。产物残缺（有 exe、无 _internal/）会报 FROZEN_SMOKE_INCOMPLETE

cd ..\shell
pnpm install
pnpm build
pnpm tauri dev
# Rust 侧（Provider 白名单、DPAPI 落盘、Core 进程监督）的门：
# cd shell/src-tauri && cargo test —— 已由 perf_all 的 shell-cargo-test 组件跑，
# 但该组件自己数通过数：cargo test 在一个 target 里 0 个测试时照样退 0。
```

## 环境注意（sync 与 lint 版本）

- `uv sync --extra dev --extra vector` 会**剪掉不在 `uv.lock` 里的按需安装**：
  `pyinstaller`、`sqlcipher3`、`setuptools`、`pywin32-ctypes` 都会被移除。
  `build_core_exe.ps1` 会自己重装 pyinstaller，但 `sqlcipher3` 不会自己回来——
  同步后若需要它，按原版本装回：`uv pip install sqlcipher3==0.6.2`（先 `uv pip list` 核对）。
- venv 里可能**装着 ruff 包却没有 `Scripts/ruff.exe`**，此时 `uv run ruff` 落到 PATH 上
  别的 Python 的旧 ruff（本机是 0.12.4，仍跑已在 0.16 移除的 UP038，于是在上百个未触碰的
  历史文件上报错）。修法是补上 shim 而不是改代码：`uv pip install --reinstall "ruff==<锁版>"`。
- 报 lint 回归之前先 `uv run ruff --version` 与 `uv.lock` 对一次；
  两者不一致时，任何"违规"读数都不算证据。

## 可选环境变量

| 变量 | 作用 |
|---|---|
| `SORA_CORE_CMD` | 覆盖 Core 启动命令 |
| `SORA_CORE_DIR` | Core 项目目录 |
| `SORA_DATA_ROOT` | 数据根（默认 LOCALAPPDATA\\Sora）；与 Core 的 `--data-dir` **等价**，两者都同时决定数据库与 Provider 配置（含 DPAPI 密钥文件）落在哪个根 |
| `SORA_MODEL_PROFILE` | offline-v1 / pydantic-ai-test / openai-compatible-default |
| `SORA_OPENAI_API_KEY` | OpenAI 兼容网关（无则回退 offline） |
| `SORA_OPENAI_DISABLE_THINKING` | 受控调用附带 `enable_thinking:false`（默认关）。思考型网关把思维链算进 `completion_tokens` 且不受 `max_tokens` 约束，于是记在预算里的输出上限是假的；仅受控路径发送，普通聊天不带 |
| `SORA_DECISION_PROFILE` | System One 分类模型（disabled 默认；clef 启用） |
| `SORA_CLEF_ACCOUNT_ID` / `SORA_CLEF_API_TOKEN` / `SORA_CLEF_MODEL` | Cloudflare Clef 决策模型（token 不进日志；默认 clef-flash） |
| `SORA_EMBEDDING_PROFILE` | Provider 评测 profile 标签（未设时从 base URL 主机名派生；不影响运行时配置） |
| `SORA_EMBEDDING_API_KEY` / `SORA_EMBEDDING_BASE_URL` / `SORA_EMBEDDING_MODEL` | 显式 Provider 评测与可选 embedding 适配器配置 |
| `SORA_VOICE_PROFILE` | disabled / mimo-tts-template |
| `SORA_MODEL_PROFILE=omni-compatible` + `SORA_OMNI_BASE_URL/MODEL/API_KEY/VOICE` | Omni 语音模型（chat audio 阶段一；OpenAI/DashScope 同构） |
| `SORA_OMNI_REALTIME_BASE_URL/MODEL/API_KEY/VOICE` | Omni Realtime WS 会话（阶段二；voice.omni.* IPC） |
| `SORA_MIMO_API_KEY` | MiMo TTS（无则不连接） |
| `SORA_QQ_APP_ID` / `SORA_QQ_APP_SECRET` | QQ 官方机器人适配器（**无凭据即禁用**：不开出站连接、`native_adapters` 为空）。`APP_SECRET` 按 DPAPI 落盘；密钥不进日志/状态/IPC |
| `SORA_QQ_ALLOWED_SENDERS` / `SORA_QQ_API_BASE` / `SORA_QQ_SANDBOX` / `SORA_QQ_TOKEN_BASE_URL` | QQ 适配器可选项：允许的发送者（缺省复用 `SORA_GATEWAY_ALLOWLIST` 里 `channel=="qq"` 的 sender）、业务 API 基址（**明文 `http://` 只允许 loopback**）、沙箱开关、取 token 的独立主机（默认 `https://api.bot.qq.com`） |
| `SORA_QQ_PAIRING` | **默认关**。开窗（truthy）且**尚无允许名单**时适配器才连接，好让用户收到自己第一条消息、从桌面看到自己的 openid 并一键采纳；**陌生人仍不进 Core**（只进有界候选，不落记忆）。采纳时会同时清空该键（采纳即关窗） |
| `SORA_SQLITE_VEC` | 1 启用 sqlite-vec |

Provider 类变量（模型/网关/语音/Embedding）推荐在应用「设置 → 自定义 Provider
配置」里填写：保存到本机 `<数据根>/config/provider-env.json`，壳在每次启动
Core 时按白名单注入为进程环境变量（见 `core_process.rs` 的
`PROVIDER_ENV_ALLOWLIST`）。密钥类名字（含 KEY/TOKEN/SECRET/PASSWORD）以
**DPAPI 当前用户加密**落盘（`{"dpapi": "<b64>"}`，Python/Rust 共用格式，
见 `sora.config.encode_provider_secret`），坏 blob 丢弃、写入 fail-closed。
解析优先级为 环境变量 > 该配置文件（Python 侧
`sora.config.provider_env_file_settings()` 对脚本/评测同样生效）> 注册表
最新值（HKCU→HKLM，解决壳长驻后看不到新设系统变量的坑）。**密钥不要写进
注册表**（每个新进程都能读到）；密钥不进数据库/IPC/日志。

## 壳启动 Core 顺序

1. `SORA_CORE_CMD`
2. `core/dist/sora-core/sora-core.exe`
3. `uv run --project core python -m sora`

## 性能与规模约定

改到热路径、保留策略、索引或启动路径时：

- **门自己不能有"永不返回"这个失败方式**：`perf_all.py` 执行每个成员都带硬期限
  （`PerformanceSpec.timeout_s`，默认 1800s，非正值直接被 `__post_init__` 拒）。
  以前 `subprocess.run()` 不带 `timeout`，一个组件卡住整套门就永远停着，
  而"还在跑"和"已经过了"从外面看是同一个样子。新增成员时期限跟着注册一起写。
  光有期限还不够：`timeout=` 只杀它启动的那一个进程，Windows 上孙进程照活
  （包装杀了、`vite` 还占着端口），所以统一走 `sora.subproc.run_bounded`
  ——它杀整棵进程树，且**把输出落到临时文件而不是管道**：管道读端会被后代继承，
  `communicate()` 能被拖到孙进程的寿命那么久，"有界的收尾"是假的。
- **报告里引用 SQL 语句条数和查询计划，不要引用毫秒。** 条数与计划是代码的属性，
  换机器不变；开发机墙钟在本次会话里漂过 3 倍以上。
- 用 `scripts/perf_all.py` 跑全部测量；`scripts/explain_hotpaths.py` 用
  `EXPLAIN QUERY PLAN` 证明索引被选中。
- **不要给性能测试写绝对毫秒断言**（已有一次因此 flaky）。能断言计划就断言计划；
  非要断言时间就用同进程内的比值，并先用负对照量出阈值。
- **不要用「总量 − 名义值」推算阶段开销**，也不要用标志位判断「某事是否发生在 X 之后」：
  本片在这两处各踩过坑。要在被测代码内部直接打点、比较真实时间戳。
- 审保留/清理相关改动时，**数据量要开到真实规模以上**（至少 50000 行）：
  小数据量掩盖过一个会在积压时抛错的实现。
- **lint 范围包含 `scripts/`。** 文档里长期只写 `ruff check src ../tests`，于是 25 个测量脚本
  一直没被检查，累积了 16 处违规（含 ruff B023：循环里定义、却从外层作用域读循环变量的函数）。
  现在 `scripts/lint_scripts.py` 把它做成 `perf_all.py` 的一道门禁。
- **改测量脚本要先证明门真的生效。** 探针里 `UPDATE retention_policies SET max_rows = 100`
  在策略行还不存在时匹配 0 行，生效的是默认值，于是「归档少了 100 行」被误读成产品缺陷。
  改数据之前把目标读回来断言一次（`SELECT` 期望值），否则整份读数都是假的。
- **解释计划（`EXPLAIN QUERY PLAN`）要在能得到真读数的地方断言。** 空库上
  `COUNT(*) WHERE status='active'` 无论有没有索引都选扫描——把这条放进
  `scripts/explain_hotpaths.py` 就永远是噪声，应在有积压的用例里断言。
- **lint 的门禁版本以 `uv.lock` 为准。** 本机 `uv run ruff` 可能落到 PATH 上的旧 ruff
  （曾因此在上百个未触碰的历史文件上报错）；`venv` 里没有 ruff 可执行文件时先
  `uv sync --extra dev --extra vector`，或用 `uvx ruff@<锁定版本> check ...` 取读数。
- 改测量脚本后跑 `scripts/tool_reliability.py`；用 `TemporaryDirectory` 时必须带
  `ignore_cleanup_errors=True`，否则 Windows 上会假失败（已发生过一次，30% 概率）。
- **临时根由每个可直跑的建库脚本自己钉**：栅栏实现是 `sora.scratch.pin_scratch_root()`，
  发现 `tempfile.gettempdir()` 落回仓库时把 `TEMP`/`TMP`/`tempfile.tempdir` 指到仓库外
  由本进程创建的目录（`tests/conftest.py` 对测试进程做同一件事）。`perf_all.py`、
  `eval_all.py`、`acceptance_smoke.py` 在派生子进程前钉，其余 25 份建库脚本在入口钉——
  以前只写"门禁入口自己钉"，于是 `eval_all.py` 与 20 多份单跑脚本全是裸的，
  `eval_all.py` 因此把 C0 的真库泄进过 `core/`。新增此类脚本时由
  `tests/test_temp_root.py` 的谓词门拦你（扫 `core/scripts/` 与 `scripts/` 两个根：
  顶层入口或模块级执行 + 建不带 `dir=` 的临时根 + 没调栅栏 = 红）。
  仓库里出现 `pytest-of-*/` 或 `sora-*/`、或批量写报
  `unable to open database file`（SQLITE_CANTOPEN）而纯 sqlite3 复现不出，都是这道栅栏
  被绕过的信号；细节见 `docs/compose/spec/handoff-worktree-cleanup.md` 与交接 §6.97–§6.99。
- 改到热路径、保留策略或索引后，跑 `scripts/doc_claims.py` 确认交接文档没有过时
  （它会核对索引名、脚本名、测试文件名是否仍然存在）。
- 完整交接记录见 `docs/compose/spec/handoff-20260922-perf-polish.md`。

改到 `shell/` 或协议时：

- **壳的状态机不要等终态 `conversation.run_state`**：成功的回合根本不发它，成功以
  `conversation.delta(done=true)` 收尾。判断「回合是否还在跑」看消息 `status === "streaming"`。
  这条已由 `tests/test_active_run_protocol.py` 钉住（一次页面加载只能发一条消息就是这么来的）。
- **e2e 的选择器用稳定钩子**（`.connection-state[data-state]`、`textarea.composer-input`、
  `button.send-button`），不要用会变的用户文案：`getByLabel` 曾经静默匹配到零个元素，
  失败表现成「点击超时」。
- **桥接 mock 要覆盖壳会发的每条 `invoke` 命令**：`shell/e2e/memory.e2e.mjs` 对未知命令直接
  `throw`，漏掉 `body_status` 时整轮测试跑在错误横幅下却不失败。
- **写了就要跑。** 本片补跑 `pnpm build` 与 e2e，两者都当场是坏的（4 个类型错误 + 4 处 e2e
  损坏 + 1 个产品缺陷）。`perf_all.py` 已把壳构建、e2e、冻结烟测都收进去。

## 测试与调试纪律

- **fail-soft catch-all 会把构造期错误伪装成数据形状错误**：运行时有多层
  `except Exception` → 发 unavailable 事件（用户回合不被认知失败拖垮）。集成测试出现
  「父对象在、子对象没了」这类形状时，先在吞点临时 re-raise 拿真实 traceback
  （提交前还原，`git diff` 证明零残留）。实例：同步 `@contextmanager` 放进
  `async with a, b:` 的逗号位抛 TypeError（该位置要求每个 CM 都是异步的），
  表象却是 21 个「episode 没建出来」。
- **held-out 题集必须过近重复自查**：任何声称「数据集之外」的问法，按
  `(subject, predicate, object_scope)` 三元组与 dataset case 分组、组内
  `difflib.SequenceMatcher.ratio() ≥ 0.85` 判红
  （`tests/test_query_interpretation.py::_scan_near_duplicates`，带正/负例对照）。
  整句精确交集是必要不充分条件——这道门抓出过两处一字之差的历史近邻
  （0.875 与 0.93）。新增 held-out（含新测试文件里的探针）先过这道门。
- **required 上下文项的每个字节都参与预算竞争**：`memory.policy`（required=True）
  加一句无条件说明，就在 stress 预算档下挤掉过关键边界断言（LIFE-04 红）。
  新字段的解释文字要「随字段走」：仅当渲染结果真有该字段时才出现。

## 完成定义

- 测试/lint 绿，并在切片 `docs/compose/spec/*.md` 写 Verification
- 不把「设计完成」说成「应用验收通过」
- 未做的干净机/签名/真模型必须写明
- 新能力必须进 IPC/运行时，不能只存在于测试
