---
feature: provider-config-ui
status: delivered
updated: 2026-09-26
branch: master
commits: working tree (uncommitted at time of writing)
---

# Provider 应用内配置（网关/语音/Embedding，落地为环境变量注入）

## Report

**What was built** —

此前对话网关、MiMo TTS、Embedding 只能靠用户手动设系统环境变量
（`SORA_OPENAI_*` / `SORA_VOICE_PROFILE` + `SORA_MIMO_*` / `SORA_EMBEDDING_*`），
应用内没有任何配置入口。本片按"用户在界面里自己配、但为安全只落成环境变量"的约定实现：

1. **本机配置文件（白名单 JSON）**（`shell/src-tauri/src/core_process.rs`）：
   - 路径 `%LOCALAPPDATA%\Sora\config\provider-env.json`（跟随 `SORA_DATA_ROOT`）。
   - `PROVIDER_ENV_ALLOWLIST` 12 个键：模型档位、网关地址/模型/Key、语音档位、
     MiMo Key/Base/模型/音色、Embedding 地址/模型/Key。
   - `sanitize_provider_env` 只保留白名单内非空字符串值——手工编辑文件也无法
     把任意环境变量塞进 Core；`read_provider_env` 对损坏/缺失文件返回空表不报错。
2. **启动注入**：`CoreSupervisor::start()` 每次 spawn Core 时读该文件并
   `cmd.envs(...)`——子进程环境变量，语义与用户手动 `export` 完全一致；
   "保存并重启"即刻生效（`core_restart` = stop + start，重新读文件）。
   密钥不进 SQLite、不进 IPC 消息、不进日志。
   - **注册表回退**：壳是长驻进程，只会继承自己启动那一刻的环境快照，用户
     之后在系统里新设的变量它看不到（实测复现："第一次启动读不到环境变量"）。
     每次 spawn 时改为直接读注册表当前值（HKCU\Environment → HKLM Session
     Manager\Environment，HKCU 优先，白名单内 12 键），合并优先级
     **配置文件 > 壳进程继承环境 > 注册表最新值**；被进程环境或文件覆盖的键
     不注入，让继承值自然透传。Windows 外为空实现。
3. **Tauri 命令**：`provider_config_get` / `provider_config_set`（写盘前后都过
   白名单净化，返回实际写入的键）。
4. **设置页表单**（`shell/src/components/ProviderConfig.vue`）：
   - 对话模型（档位选择 + 网关地址/模型名/Key）、语音（关闭 / MiMo + Key + 音色）、
     Embedding（可选项，三项全填才启用）。
   - Key 输入默认掩码，"显示密钥明文"勾选切换；保存 = 整份表单状态生效
     （清空某项即从配置移除），保存后自动重启 Core 并回读。
   - 浏览器预览（非 Tauri）显示"请在桌面应用内配置"。
   - 设置页原 env 变量提示行改为指向该表单。
5. **e2e 桥接 mock** 补 `provider_config_get/set`（未知 invoke 命令会 throw 的老坑，
   AGENTS.md 有案）。

**安全属性（诚实边界）** —

- **2026-09-26 二次增量：密钥 DPAPI 加密后写入磁盘。** 配置文件中名字含
  KEY/TOKEN/SECRET/PASSWORD 的值以 `{"dpapi": "<base64>"}` 形式存储——原始
  CryptProtectData（当前用户作用域，`CRYPTPROTECT_UI_FORBIDDEN`），与项目
  Vault 便捷模式同一系统 API；Python 侧导出 `dpapi_protect/unprotect_current_user`
  公共 seam（`continuity/vault.py`），Rust 侧 windows-sys FFI 同语义实现，
  密文互通（描述串只是标签不是熵）。非敏感值（地址/模型名/档位）保持明文可读。
  - 写入 fail-closed：加密失败整个保存报错，**绝不静默写入明文**；写前先
    解密回读校验（round-trip lost values 拒写）。读取 fail-closed：坏 blob
    （换用户/损坏）丢弃该值不崩溃，其余值不受影响。
  - 敏感名判定与评测报告脱敏同模式（KEY/TOKEN/SECRET/PASSWORD 子串）。
- 未加密的历史遗留：仍支持读旧格式明文值（向后兼容），本机文件已重加密；
  修复过程中发现并修掉一个实现错误（曾把解密后的 `sanitized` 而非密文
  `raw` 写入——被"写出不含明文"的测试当场抓住）。
- 白名单是唯一注入通道：Core 永远只可能看到这批变量来自壳层注入。
- Vault（密码 KEK 隐私模式）继续用于原有用途，两者不混用；跨用户迁移
  provider-env.json 时加密值会失效（需在设置页重填），这是 DPAPI 的语义。

**2026-09-26 增量：注册表明文清理 + 文件成为共享配置源** —

- Python 侧新增同一配置文件的回退读取：`sora.config.provider_env_file_settings()`
  （路径解析与壳 `data_root()` 一致：`SORA_DATA_ROOT` → 用户应用数据目录），
  `embedding_settings_from_env` / `openai_settings` / `mimo_settings` /
  `active_profile_id` 均为 **环境变量优先、本地文件回退**。
- 统一评测 runner（`evaluation.run_evaluations`）把文件值合并进子进程 env
  （env 优先），`--include-provider` 的门禁检查与 `_redact` 脱敏因此覆盖
  文件来源的密钥；`eval_embedding_chinese.py` 单独运行也走同一解析。
- Rust 白名单补 `SORA_RERANK_MODEL`（评测脚本专用；防止设置页保存时把
  手工加入文件的评测配置冲掉）。
- **实机迁移**：本机 `HKCU\Environment` 里的 `SORA_EMBEDDING_*` 与
  `SORA_RERANK_MODEL` 已迁入 `%LOCALAPPDATA%\Sora\config\provider-env.json`
  并从注册表删除（原先每个新进程都能读到该明文 Key）。验证：
  - 应用以 **清空 4 个环境变量** 启动（注册表已无值），Core 日志仍
    `embedding: 'configured'`——唯一来源是壳注入的配置文件；
  - `env -u` 清空后跑 `eval_all.py --include-provider`：
    **embedding-chinese-provider 7/7 PASS，209 cases / 0 failed**——脚本侧
    纯文件链路成立。
- 残留边界：已开着的终端/Explorer 可能仍缓存注册表快照（Windows 不广播
  删除事件），重新登录前 `reg query` 之外的旧会话变量可能残存；本地文件
  仍是明文 JSON，DPAPI 加密为后续可选项。

**未做（明确声明）** —

- 真机 GUI 全流程（填 Key → 保存 → 语音出声）待用户实测；自动化只覆盖到
  cargo 单测 + 构建 + e2e（e2e 不进设置页）。
- Omni/ASR 档位仍无 UI（本来也未实现）。
- 配置文件的**导入/导出**仍开放。（订正：同一条里原本还写着"DPAPI 加密留待后续"，
  这句已经过期——密钥类名字现在以 DPAPI 当前用户加密后写入磁盘，实现是
  `sora.config.encode_provider_secret`（坏 blob 丢弃、写入 fail-closed），
  由 `tests/test_provider_env_file.py::test_secret_values_are_dpapi_encrypted_at_rest`
  固定"密文里读不出明文"。）

## Verification

- `cargo test`（shell/src-tauri）：**18 passed**（白名单净化/写读回环/缺失文件
  空表/合并优先级；新增：敏感名模式判定、**密钥写入磁盘加密且文件不含明文**、
  坏 blob 丢弃其余值保留、round-trip lost values 拒写）
- 新增 `tests/test_provider_env_file.py` 6 项：缺失/损坏文件返回空表；文件值
  喂满全部 Provider 设置函数；环境变量覆盖文件；部分条目 fail-closed；
  **DPAPI 加密值写入不含明文且可解密回读**；坏 blob 丢弃其余值保留。
- `pnpm build`：通过（含 vue-tsc）；`uv run ruff check src ../tests scripts`：PASS
- `uv run python scripts/e2e_memory.py`：SHELL_E2E_OK（6 步，mock 含新命令）
- **端到端（加密后实机）**：注册表无 SORA 值、`env -u` 清空 4 变量启动应用，
  Core 日志 `embedding: 'configured'`（**Rust 解开 Python 加密的 blob**）；
  同条件 `eval_all.py --include-provider`：**embedding-chinese-provider 7/7
  PASS，209 cases / 0 failed**（**Python 解密 + 真实请求**成立）。
- conftest autouse `SORA_DATA_ROOT` 隔离：测试不再读到本机真实配置文件
  （曾导致 4 个密闭性失败，其中 1 个会用真实密钥触网，已修复）。

## [S1] Problem

网关等 Provider 无法在应用内配置，必须手动设系统环境变量并重启，普通用户无法完成。

## [S2] Design

- UI 只写本机 JSON；Core 侧零改动（仍然只认环境变量），复用 `openai_settings() /
  mimo_settings() / embedding_settings_from_env()` 全部现有语义。
- 注入点放在 spawn 处而非写用户注册表/系统环境：卸载即消失，不污染系统。

## [S3] Out of Scope

- 密钥 DPAPI 加密后写入磁盘、多套 Provider 方案切换、连接测试按钮（"测试网关连通性"）。
- Omni / ASR 配置。
