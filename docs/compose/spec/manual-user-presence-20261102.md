# 手动在场状态作主动性乘数 — 2026-11-02

调研来源：`starlit-survey-20261102.md` §4 第 6 条（用户手动在线状态作为主动性
乘数，不猜测用户在不在电脑前）。Sora 已有屏幕在场（screen.py，自动检测窗口
可见性、活的信号、不写入数据库）与她的作息例外（life.override）；缺用户自己声明的
状态。本片补上：用户显式说「在忙/离开」，主动性退让。

## 范围

- `core/src/sora/presence/user_presence.py`（新增）：`UserPresenceStore`，
  app_meta 键 `user_presence` 持久化（重启后有效，与屏幕在场的活信号不同）。
  闭词汇 available/busy/away；`blocks_initiative` 判定 busy/away 退让。
- `core/src/sora/protocol/messages.py`：`USER_PRESENCE_GET/SET` 命令；协议
  schema/TS/fixtures 重新生成。
- `core/src/sora/ipc/handlers/life.py`：`user_presence_get/set` 处理器，注册进
  HANDLERS；未知状态返回 invalid_request。
- `core/src/sora/ipc/server.py`：CoreContext.user_presence。
- `core/src/sora/application/initiative_speaker.py`：`user_presence` 构造参数；
  maybe_speak_on_tick 在休息谷门之后加手动在场门，busy/away 记
  `user_busy`/`user_away` 并安静。SILENCE_REASONS 增这两个原因。
- `core/src/sora/app.py`：装配 UserPresenceStore，交给 speaker 与 ctx。
- `shell/src/composables/useCompanion.ts`：initiativeSilenceText 增
  user_busy「你说你在忙」/user_away「你说你离开了」。
- `shell/src/components/CompanionLifeCard.vue`：「你的状态」三档选择
  （有空/在忙/离开），load 时读 user_presence.get，点击写 user_presence.set。
- `tests/test_user_presence.py`（新增）；appearance 旅程增状态往返步骤；
  testid 账本 301/212。

## 诚实语义

- 只读用户自己的声明，不监听键盘鼠标、不截图、不推断「你在工作」。
- 声明持久化：Core 重启后状态仍在，直到用户改回有空。
- boot/return 问候不受此门（用户主动打开 app 就是在场）；只约束朝着沉默的
  自主 tick。

## Verification（真实跑过的命令与读数）

- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_user_presence.py
  ../tests/test_initiative_speaker.py ../tests/test_ipc_dispatch.py
  ../tests/test_core_context_contract.py ../tests/test_architecture_layers.py`
  → 51 passed（默认 available、持久化、未知状态拒绝、blocks 映射、IPC 往返、
  speaker 对 busy 用户退让且原因可查、装配接线固定）。
- `cd core && uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- `cd core && uv run python scripts/shell_lint.py && uv run python scripts/shell_build.py`
  → SHELL_LINT_OK / SHELL_BUILD_OK。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_shell_testid_inventory.py`
  → 通过（账本 301/212）。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_command_surface_inventory.py
  ../tests/test_protocol_surface.py` → 通过（命令账本 180/140/40；
  `user_presence.state` 进 EventType；`emotion.get` 因天气切片有了界面，移出
  NO_UI_BY_PUSH 桶）。协议 schema/TS/fixtures 重新生成。
- `cd core && uv run python scripts/e2e_appearance.py` → 22 步全 PASS，含新增
  「user presence: the declared state round-trips through Core」（真实浏览器，
  busy/away/available 依次点开，aria-pressed 读回 Core 声明）。

## 诚实清单（未做项）

- 状态没有自动过期（用户声明离开后一直离开，直到改回）；自动回到有空需要
  屏幕在场信号联动，是后续候选。
- 浮窗不显示状态选择（只在主窗生活卡片）。