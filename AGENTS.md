# Sora 项目约定（项目级）

语言与行为规则在全局 `~/.dsh/AGENTS.md`，这里不重复。本文件只写这个仓库独有的事实：
文档层级、不能默默违反的约束、结构门禁、布局、环境注意、性能约定与完成定义。

## 权威文档

1. `docs/spec/desktop-companion-revival.md` — 产品行为
2. `docs/spec/companion-architecture-v2.md` — 架构约定（ADR）
3. `docs/spec/sora-overall-plan.md` — 阶段顺序与验收；交付状态只在这里维护，别处只做链接
4. `docs/spec/memory-architecture-v2.md` — 记忆架构（当前实现；旧版 v1 只保留追溯价值）
5. `docs/compose/spec/*.md` — 各实现切片

冲突时：产品规格 > 架构约定 > 路线图 > 专题 v1 > 实现切片。

## Agent skills

工程流程按 `C:\Users\饶策\Desktop\matt-skills` 的技能走，三份约定文件在 `docs/agents/`。

### Issue tracker

待办与工单是仓库内的 markdown 文件，位置 `.scratch/<feature>/`。见 `docs/agents/issue-tracker.md`。

### Triage labels

五个默认角色名用作工单文件顶部的 `Status:` 取值。见 `docs/agents/triage-labels.md`。

### Domain docs

单上下文；ADR 在 `docs/spec/companion-architecture-v2.md`，`GLOSSARY.md` 尚未创建。见 `docs/agents/domain.md`。

## 硬约束

- SQLite 是单机事实库；对象仓只存字节。
- 零 Provider：未配置不得连接 Chat、TTS、ASR、Embedding、Vision、Omni。
- ADR-06：loopback WS；token 不进 URL 与日志；鉴权是第一条 `auth` 消息。
- ADR-09：Core 默认 PyInstaller onedir；用户数据在 `%LOCALAPPDATA%\Sora\{data,...}`，不写安装目录。
- Vault：convenience = DPAPI current-user；privacy = 密码 KEK。
- 表现层：Core 只发语义 Presentation；渲染通过 `AvatarRenderer` 端口替换。
- 记忆、情绪、关系状态不得由 UI 或 Provider 私自持有。
- 记忆 provider 只有一套：`independent`（独立库 `memory-independent.db`），共用 `MemoryPort` 契约。native provider 已于 2026-11-22 删除，`SORA_MEMORY_PROVIDER` 开关不再存在。
- 记忆作用域是十维 `MemoryScope`；检索必须经过 `AccessEngine` 与 `Projection`，不允许绕过 scope 与 privacy 直接读表。
- 独立记忆库不在 `state.db` 的迁移清单；备份与恢复需要同时覆盖 `memory-independent.db`。
- Reflection 必须带 evidence；private inner 不默认外传；语音 disabled 时不假装出声。

## 结构门禁

改代码结构前先看。每条都有对应的 pytest 门禁，测试文件名就是定位入口。

- **分层**：`core/src/sora` 只能向同层或更低层 import（L0 config/protocol → L1 ports/store/continuity → L2 cognition/presence/inner/persona/gateway → L3 capability/application → L4 runtime → L5 ipc → L6 app）。`tests/test_architecture_layers.py` 静态检查，函数内延迟 import 也算；例外进 `ALLOWED_UPWARD` 并写理由，只减不增。
- **IPC 命令**：新命令加在 `ipc/handlers/<域>.py` 的 `HANDLERS` 表里，不在 `handle_command` 里写 if 分支；`tests/test_ipc_dispatch.py`。
- **建表单源**：每张表在源码里只有一条 `CREATE TABLE`；迁移与 `ensure_schema` 共用一个 `ensure_*_tables(conn)`；`tests/test_ddl_single_source.py`。
- **ADR 与依赖**：增删 Python 运行依赖时同步改 `companion-architecture-v2.md` §3.1；`tests/test_adr_packages.py`。
- **ADR 与表**：新增或改名表时同步改 `companion-architecture-v2.md` §5 的「实际」列；`tests/test_adr_tables.py`。
- **CoreContext**：`ctx.X` 必须是 CoreContext 声明过的属性；构造后赋值只限 `LATE_BOUND` 与 `SESSION_STATE` 两张名单；`tests/test_core_context_contract.py`。
- **记忆**：`memory` 包属于 L2；`independent` 是唯一 provider，共用 `MemoryPort`。记忆、作用域、图、不变量、矩阵与 IPC 的测试入口是 `tests/test_memory_*.py`；改记忆代码后同时跑 `tests/test_architecture_layers.py`、`tests/test_ddl_single_source.py`、`tests/test_adr_tables.py`、`tests/test_core_context_contract.py` 与 `scripts/doc_claims.py`。
- **评测代码**（`evaluation*`、`*_eval`、`performance`、`reporting`、`quality_diagnostics`）必须从 `sora.__main__` 不可达。

## 布局

- `core/`：Python 3.12 + uv，源码在 `src/sora`（记忆包在 `src/sora/memory/`）
- `shell/`：Tauri 2 + Vue 3 + TS
- `packages/protocol/`：schema、fixtures、TS
- `tests/`：pytest，在 `core/` 下用 `uv run pytest`
- `docs/`：设计与 compose 规格
- `installer/`：NSIS 骨架

命令写在脚本自己的文件头里：`verify_tree.py` 点名的那批脚本每份都写了运行方式（`tests/test_script_run_lines.py` 钉住），照那里跑。改壳或协议时至少跑 `scripts/shell_build.py`、`scripts/shell_lint.py`，以及对应的 `scripts/e2e_*.py`。

## 环境注意

- `uv sync --extra dev --extra vector` 会移除不在 `uv.lock` 里的按需安装：`pyinstaller`、`sqlcipher3`、`setuptools`、`pywin32-ctypes`。`build_core_exe.ps1` 会自己装回 pyinstaller；`sqlcipher3` 不会，需要时按原版本装回（先 `uv pip list` 核对）。
- venv 里可能装了 ruff 包却没有 `Scripts/ruff.exe`，此时 `uv run ruff` 会用到 PATH 上别的 Python 的旧 ruff（本机曾见 0.12.4 报出已在 0.16 移除的规则）。修法是补 shim：`uv pip install --reinstall "ruff==<锁版>"`。报 lint 回归之前先 `uv run ruff --version` 与 `uv.lock` 核一次。
- pnpm 常只以 corepack 形式存在；`sora.toolchain` 负责定位（`SORA_PNPM` > PATH > corepack），并准备一份纯 ASCII 的转发脚本，让 `pnpm build` 内部的 `pnpm` 子调用也能跑。

## Provider 配置与生成物

- Provider 变量白名单与设置页表单是生成的，唯一声明是 `core/src/sora/provider_env.py`
  （`PROVIDER_ENV_FIELDS`）。新增一个 Provider 变量只改这一处，然后跑
  `uv run python scripts/generate_provider_env.py`（在 `core/` 下）。
- 它写出两个签入仓库的产物：`shell/src-tauri/src/provider_env_generated.rs`（注入白名单）
  与 `shell/src/composables/providerEnvSchema.generated.ts`（设置页表单），两者都标了
  DO NOT EDIT；`tests/test_provider_env_schema.py` 会在任何一面与声明不一致时变红。
- 密钥类变量名（含 KEY、TOKEN、SECRET、PASSWORD）以 DPAPI 当前用户加密写到磁盘；
  解析优先级：环境变量 > 本机配置文件 > 注册表最新值。密钥不进数据库、IPC 与日志。
- 记忆相关开关：`SORA_MEMORY_INJECT`、`SORA_EMBEDDING_BASE_URL`、`SORA_EMBEDDING_MODEL`、`SORA_EMBEDDING_API_KEY`、`SORA_VECTOR_RETRIEVAL`。直接读环境变量的开关必须登记在 ADR §3.4。

## 性能与规模

- 门禁成员必须有硬期限，并且用 `sora.subproc.run_bounded` 起子进程：它停整棵进程树，输出写临时文件而不是管道（管道读端会被后代继承）。
- 报告里引用 SQL 语句条数与查询计划，不引用毫秒。
- 不给性能测试写绝对毫秒断言；要断言时间就用同进程内的比值，并先用负对照量出阈值。
- 审保留与清理相关改动时，数据量开到真实规模以上（至少 50000 行）。
- lint 范围包含 `scripts/`；`scripts/lint_scripts.py` 是 `perf_all.py` 的一道门。
- 改测量脚本后跑 `scripts/tool_reliability.py`；用 `TemporaryDirectory` 必须带 `ignore_cleanup_errors=True`。
- 临时根由每个可直跑的建库脚本自己固定（`sora.scratch.pin_scratch_root()`）；`tests/test_temp_root.py` 的谓词门会拦住新的裸脚本。
- 改热路径、保留策略或索引后跑 `scripts/doc_claims.py`，确认文档里的索引名、脚本名、测试文件名仍然存在。

## 改壳或协议时

- 判断「回合还在跑」看消息 `status === "streaming"`；成功的回合以 `conversation.delta(done=true)` 收尾，不发终态 `conversation.run_state`。
- e2e 选择器用稳定钩子（`.connection-state[data-state]`、`textarea.composer-input`、`button.send-button`），不用会变的用户文案。
- 桥接 mock 要覆盖壳会发的每条 `invoke` 命令。
- 写了就要跑：构建、lint、对应 e2e 都跑过再报绿。

## 完成定义

- 测试与 lint 绿，并在切片文档里写 Verification。
- 不把「设计完成」说成「应用验收通过」。
- 未做的干净机、签名、真模型必须写明。
- 新能力必须进 IPC 或运行时，不能只存在于测试。
