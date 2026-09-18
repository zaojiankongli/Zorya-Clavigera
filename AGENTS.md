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
uv run ruff check src ../tests
uv run pytest -q
uv run python scripts/acceptance_smoke.py
uv run python scripts/eval_c0_chinese.py
uv run python scripts/generate_protocol.py
# 冻结：powershell -File scripts/build_core_exe.ps1

cd ..\shell
pnpm install
pnpm build
pnpm tauri dev
```

## 可选环境变量

| 变量 | 作用 |
|---|---|
| `SORA_CORE_CMD` | 覆盖 Core 启动命令 |
| `SORA_CORE_DIR` | Core 项目目录 |
| `SORA_DATA_ROOT` | 数据根（默认 LOCALAPPDATA\\Sora） |
| `SORA_MODEL_PROFILE` | offline-v1 / pydantic-ai-test / openai-compatible-default |
| `SORA_OPENAI_API_KEY` | OpenAI 兼容网关（无则回退 offline） |
| `SORA_VOICE_PROFILE` | disabled / mimo-tts-template |
| `SORA_MIMO_API_KEY` | MiMo TTS（无则不连接） |
| `SORA_SQLITE_VEC` | 1 启用 sqlite-vec |

## 壳启动 Core 顺序

1. `SORA_CORE_CMD`
2. `core/dist/sora-core/sora-core.exe`
3. `uv run --project core python -m sora`

## 完成定义

- 测试/lint 绿，并在切片 `docs/compose/spec/*.md` 写 Verification
- 不把「设计完成」说成「应用验收通过」
- 未做的干净机/签名/真模型必须写明
- 新能力必须进 IPC/运行时，不能只存在于测试
