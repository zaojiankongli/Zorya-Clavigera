# 日记可见产物：Reflection 汇编进日记 — 2026-11-02

调研来源：`ai-companion-market-survey-20261102.md` §3 第 6 条（Replika/Soul-of-Waifu：
把带 evidence 的 Reflection 定期汇编为用户可读日记，增强「被记住」的感知）。
设计约束：`docs/spec/reflection-learning-v1.md` §11（日记引用的事件必须有来源，
日记文本本身不能再被当作独立事实证据）、`docs/spec/inner-life-private-self-v1.md` §4
（private inner 不默认外传）。

日记基础设施（`diary_entries` 表、DiaryWriter、四道 IPC、DiaryCard）此前已存在，
但取材只读 `life_day_events`：她心里形成的想法（reflections 表）没有通道进入
日记。本切片接上这条管道。

## 范围

- `core/src/sora/application/diary.py`：
  - `DiaryWriter` 新增 `reflection` 构造参数（ReflectionStore）。
  - `_reflections_today(now)`：`list_active(limit=8)`（权威读面，provisional
    候选默认排除），按本地日过滤 `created_at`，与日记 day 键同一时区口径；
    读取失败按无素材处理（想法是附加素材，事件是主体）。
  - `_material`：事件与想法都为空才判定空日；素材分两段（「今天真实发生的
    事」「今天她心里形成的想法（归纳自证据，只能引用这些，不能补充）」）；
    只有想法的一天 activity 标签为「想了些事」，锚点取自想法文本。
  - `_write_record`（离线 record 页）：权威想法作为当天记下的事列入，事件
    优先、想法填满剩余展示位（共 8 行）；provisional 同样排除。
- `core/src/sora/app.py`：装配根把 `reflection` 交给 DiaryWriter。
- `tests/test_diary_reflection.py`（新增）：7 条测试。

## 边界

- provisional 候选不进日记：未经确认的观点保持待审，日记是用户可见产物。
- 只取今天形成的想法：旧想法不重复出现在每天的页面里（反刍控制的最简
    形式；想法的权威读面本身已有幂等键，同一归纳不会反复生成）。
- 日记文本不进入事实证据链：diary_entries 不被提取管线读取，既有纪律不变。
- 每日一篇预算不变：UNIQUE(day) 在 schema 层执行，本切片不新增写入时机
    （仍由自主心跳与 `diary.write` 触发）。

## Verification（真实跑过的命令与读数）

- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_diary_reflection.py
  ../tests/test_diary.py ../tests/test_diary_record_page.py ../tests/test_diary_record_gate.py
  ../tests/test_diary_record_polish.py ../tests/test_diary_get_day.py
  ../tests/test_diary_kind_single_home.py ../tests/test_diary_source_kind.py
  ../tests/test_diary_surface.py ../tests/test_diary_write_command.py`
  → 50 passed（7 条新增 + 43 条既有）。
- `cd core && uv run ruff check src ../tests scripts ../scripts` → All checks passed。

## 诚实清单（未做项）

- 真模型散文质量未在本片复测（P-112 已用真实网关验证过 DiaryWriter 的输出
  纪律；本片只改素材组成，受控调用形状不变）。
- 想法在日记中的呈现样式沿用现有 DiaryCard，无 shell 改动。