# 送出前复核：确定性重复拦截 — 2026-11-02

调研来源：`starlit-survey-20261102.md` §4 第 1 条。星伴记录的两次事故
（同话题追问二十余条、一晚复读六次）证明：配额与冷却挡不住复读，发送前
需要与真正说出口的话做确定性硬比对。

## 范围

- `core/src/sora/application/initiative_speaker.py`：
  - `_is_repeat(line, previous)`：规范化（去标点空白、转小写）后取字符
    bigram，containment = 交集 / 较短一方 ≥ 0.75 判定重复；规范化后不足
    4 字的短句退化为精确相等。
  - `_write` 在 `_compose` 之后、`insert_message` 之前，读当前对话最近 50
    条消息，从最新往回比对 72 小时内的 `produced_by="initiative"` 助手消息，
    止于最近一条用户消息：用户开口之后对话已经向前走，新一晚/新一次缺席
    的同一句话是合法的新 episode；有害的复读是朝着沉默重复。命中则记
    `silence reason="repeat"` 并返回 None——不写入、不占当日额度（额度只按
    实际发送扣减）。拦截放在 compose 之后，因为改写本身可能产出重复句。
  - `SILENCE_REASONS` 新增 `"repeat"`。
- `shell/src/composables/useCompanion.ts`：`initiativeSilenceText` 新增
  `repeat: "这句话最近说过了"`。
- `tests/test_initiative_speaker.py`：6 条新测试（含壳侧文案完整性门）。

## 阈值依据（负对照实测）

`output/probe-repeat-threshold.py` 对 24 条语料的全部变体两两计算：
不同变体的最大 containment 为 0.60（「回来了？我还以为你去吃饭了。」vs
「我还以为你今天不回来了。」——两条都必须可以说）；标点变体为 1.00。
0.75 把两者分开，语料的正常多样性不受影响。

## Verification（真实跑过的命令与读数）

- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_initiative_speaker.py
  ../tests/test_time_initiatives.py`
  → 全绿（含：标点变体拦截、0.60 不同变体放行、短句精确匹配、
  重复不写入不占额度且沉默原因可查、用户开口后同一句话放行、72h 窗口外
  放行、非 initiative 消息不拦截、改写产出重复仍拦截、壳侧文案逐键覆盖；
  跨午夜同一晚与几天缺席的 episode 语义保持原样）。
- `cd core && uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- `cd core && uv run python scripts/shell_lint.py` → SHELL_LINT_OK。
- `cd core && uv run python scripts/shell_build.py` → SHELL_BUILD_OK。
- `cd core && uv run python scripts/e2e_memory.py` → 17 步全 PASS。

## 诚实清单（未做项）

- 「发送前按当前上下文由模型重判」未做：发送路径已在写入前重读新鲜状态
  （配额/冷却/episode 标记），模型重判是独立的候选项，需要预算与离线
  行为设计。
- 真模型 e2e 未做；拦截行为在真实 SQLite 与真实 ConversationStore 上验证。