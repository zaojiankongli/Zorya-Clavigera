# 送出前模型复核（Starlit 借题）— 2026-11-03

调研来源：`starlit-survey-20261102.md` §4 第 1 条后半（「到期不等于授权发送」，
送出前按当前上下文重判）。确定性的一半——n-gram 重复拦截——已在
`initiative-repeat-interception-20261102.md` 实现；本片补模型复核的一半。

## 范围

- `core/src/sora/application/initiative_speaker.py`：
  - `_rejudge(line, reason, now)`：一句话、无工具、`REJUDGE_MAX_OUTPUT_TOKENS=16`、
    `REJUDGE_DEADLINE_S=4s` 的受控调用，问「这句话此刻说是否合适」；只有回答
    含明确的「不合适」才返回 False。
  - `_write` 在 compose 与重复比对之后、写入之前调用；否决时记
    `silence reason="rejudged_out"` 并返回 None——不写消息、不占额度。
  - 离线 profile、无模型、超时、调用失败一律放行（fail-open）：确定性的门
    已经过了，坏掉的复核不该让她变哑；复核只做否决，不改写。
  - `SILENCE_REASONS` 增 `rejudged_out`。
- `shell/src/composables/useCompanion.ts`：文案 `这句话这会儿不合适`。
- `tests/test_initiative_rejudge.py`（新增 6 条）。

只记录模式不经过 `_write`，因此不触发复核（记录的是她本来会说的句子，
复核属于发送保护）。只记录模式本身从 `_send_or_record` 分叉。

## 成本边界

主动消息有每日额度（依关系阶段 1～5 条），复核只在真正要发的那一刻发生，
因此配置了模型时每天最多几个 16-token 的小调用；零 Provider 安装零调用。

## Verification（真实跑过的命令与读数）

- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_initiative_rejudge.py
  ../tests/test_initiative_speaker.py ../tests/test_initiative_mode.py` → 47 passed
  （否决不发且原因可查、通过照常发送、坏模型放行、离线不调用、无模型不调用、
  壳文案在）。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_initiative_rewrite.py`
  → 通过。既有改写测试按新行为更新：改写成功时模型被调用两次（改写 + 复核），
  字面句只调用一次（仅复核），断言「不改写」的判据改为句子与改写标志。
- `cd core && uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- `cd core && uv run python scripts/shell_lint.py && uv run python scripts/shell_build.py`
  → SHELL_LINT_OK / SHELL_BUILD_OK。
- `cd core && uv run pytest -q` → **4297 passed, 0 failed**（10 skipped）。

## 诚实清单（未做项）

- 复核不接入自主预算账本（调用次数受每日额度天然限制；更细的预算维度未做）。
- 真模型下「合适/不合适」的判定质量未校准；提示词要求只回答两个字，解析
  以「包含不合适」为否决，其余一律放行。
- 只记录模式不展示「复核本会否决」的影子结果。