# 情绪外化三档天气 UI — 2026-11-02

调研来源：`starlit-survey-20261102.md` §4 第 5 条（情绪按阈值外化，UI 只给
三档「天气」，解决「面板有数值、聊天感受不到」）。Sora 的情绪已经进话
（mood_line）、上面容（presentation_from_mood）、进日记（mood_label）；缺一个
用户一眼能读的紧凑档位。本片补三档天气徽章。

## 范围

- `core/src/sora/presence/mood_vocab.py`：`mood_weather(presentation)` 把语义
  情绪映射成三档——happy→晴（sunny）、sad→雨（rainy）、surprised/neutral→
  多云（cloudy）；None 或未知情绪返回 None（不声称）。档位唯一决定在 Core。
- `core/src/sora/ipc/handlers/self_model.py`：`emotion.get` 增 `weather` 字段，
  与 `suggested_presentation` 共用同一个 `mood_if_current` 判定，陈旧行一起安静。
- `shell/src/composables/useCompanion.ts`：`moodWeather` ref；`emotion.state`
  回包存储 weather；hello.ack 与 `emotion.updated` 广播时请求 `emotion.get`。
- `shell/src/App.vue`：把 `moodWeather` 传给 CompanionLifeCard。
- `shell/src/components/CompanionLifeCard.vue`：`weather` prop + 三档图标
  （Sun/Cloud/CloudRain）+ `life-mood-weather` 徽章（`data-band`）。
- `tests/test_mood_weather.py`（新增）：三档映射、无当前情绪不声称、
  emotion.get 陈旧行 weather 与 suggested_presentation 一起安静。
- `shell/e2e/appearance.e2e.mjs`：难过旅程后断言徽章读成「雨」。
- testid 账本：300 钩子 / 211 被旅程引用。

## 诚实语义

- 壳只渲染 Core 给的档位，不自行从数值推导情绪（记忆/情绪/关系归 Core）。
- 陈旧 mood 行（超过 MOOD_FRESH_MINUTES）不声称现在的天气，与面容、语气
  同一纪律（P-337/P-338）。
- 三档是倾向词，不是身体或临床状态；惊讶与平常都归多云。

## Verification（真实跑过的命令与读数）

- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_mood_weather.py
  ../tests/test_ipc.py` → 通过（三档映射、陈旧行安静、存储事实仍可读）。
- `cd core && uv run ruff check src ../tests` → All checks passed。
- `cd core && uv run python scripts/shell_lint.py && uv run python scripts/shell_build.py`
  → SHELL_LINT_OK / SHELL_BUILD_OK。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_shell_testid_inventory.py`
  → 通过（账本 300/211）。
- `cd core && uv run python scripts/e2e_appearance.py` → 21 步全 PASS，含新增
  「mood weather: a frown reads as rain on the life card」（真实浏览器，难过
  旅程后徽章 data-band="rainy"）。

## 诚实清单（未做项）

- 天气徽章只在主窗生活卡片；浮窗不显示（浮窗只有面容）。
- 真模型情绪分布未校准；档位阈值沿用 presentation_from_mood 的既有 bands。