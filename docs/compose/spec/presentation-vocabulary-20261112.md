# R6a：表现词表扩展与跨端一致性（2026-11-12）

- 状态：**实现完成，验证见 §4**。R6 分两片：本片是语义词表与两端一致性；
  口型时序与推流叠加层（R6b）尚未做。
- 上游：`docs/plans/2026-11-12-live-presence-plan.md`（R6）、
  `docs/compose/spec/soullink-speech-performance.md`（渲染侧投影规则）。

## 1. 为什么先做词表

直播里最常出现的四种状态，旧词表说不出来：她兴奋、她觉得好笑、她困惑、她窘迫。
说不出来就只能全部退到 `happy` 或 `neutral`，观众看到的是同一张脸。

扩展后的词表：

| 类 | 旧 | 新增 |
|---|---|---|
| `EMOTIONS` | neutral, happy, sad, surprised, thinking, listening | excited, amused, confused, embarrassed |
| `EXPRESSIONS` | neutral, smile, blink, frown, wide_eyes | laugh, pout, blush |
| `MOTIONS` | idle, nod, shake, wave | tilt, shrug |

## 2. 两端的翻译

语义层比 engine 的词表细。engine 的词是固定集合，硬塞新词会让整类情绪退到中性，
所以四个新 emotion 落在已有的 engine 词上：

| 语义 | engine |
|---|---|
| excited | happy |
| amused | happy |
| confused | curious |
| embarrassed | sad |

两个语义词共用一个 engine 词是可接受的：语义层负责「她处于什么状态」，engine 负责
「这张脸怎么动」。反过来把新词塞进 engine，会让所有模型都失去这一类表达。

## 3. 一致性门

`tests/test_presentation_vocabulary.py` 直接读 `shell/src/avatar/types.ts` 的三个联合
类型，与 Core 的三个集合逐项比对，两个方向都查：

- Core 多一个词、壳少一个：壳拿到不认识的字符串，`EMOTION_TO_ENGINE[...]` 是
  `undefined`，渲染层静默退到中性，表情坏了而没有任何报错；
- 壳多一个词、Core 少一个：那一类情绪永远发不出来。

同一份测试还解析 `EMOTION_TO_ENGINE`，断言每个语义 emotion 都有 engine 词且非空。
壳侧的 `Record<Emotion, string>` 由 `vue-tsc` 在构建时再查一次：漏一个 key 构建失败。

## 4. Verification

`cd core` 下执行：

- `uv run pytest -q -c pyproject.toml ../tests/test_presentation_vocabulary.py` →
  **2 passed**。
- 与 `test_motion_lease / test_soullink_speech_adapter / test_mood_consumers_decide`
  合跑 **12 passed**。
- `uv run python scripts/shell_lint.py` → `SHELL_LINT_OK`；
  `uv run python scripts/shell_build.py` → `SHELL_BUILD_OK`（`vue-tsc` 检查
  `Record<Emotion, string>` 的完整性）。
- `uv run ruff check src/sora/presence/presentation.py ../tests/test_presentation_vocabulary.py`
  → `All checks passed!`

## 5. 代码审查

`presentation.py` 走完一轮 `ocr scan`（session `e4803060`）：**2 条**，都核验为真。

1. **[高] `apply_patch` 不校验载荷类型。** `{"gaze": {"x": null}}` 抛 `TypeError`，
   `{"gaze": "center"}` 抛 `AttributeError`，而 IPC 处理只捕 `ValueError`——一个坏
   客户端能让错误处理绕过去，变成未处理错误。新增 `_number` 与 `_object` 两个
   校验函数，所有畸形输入统一抛 `ValueError`。回归用例八种畸形载荷。
2. **[中] 三个 Pydantic 模型是死代码。** `Gaze` / `LipSync` / `ListenState` 与
   `PresentationState` 的三个 dict 字段描述同一份数据，却没有任何地方使用它们；
   两份真值源迟早会分叉。模型本身也没有价值（`to_payload` 走 `dataclasses.asdict`，
   它不会把嵌套的 Pydantic 模型转成 dict），直接删掉，dict 字段成为唯一形状。

## 6. 诚实清单

- **新词还没有生产者**：`presentation_from_mood` 仍然只产出六个基础词，四个新词目前
  只能通过 `presentation.set` 或后续的 stage 输出规则到达。心情到表情的映射要单独
  决定，属于 R6b。
- **渲染侧只做了映射，没有做表现**：四个新 emotion 目前落在已有 engine 词上，视觉上
  与 happy/curious/sad 相同；真正的区分要靠 engine 的帧参数，那是渲染侧的活。
- **没有浏览器读数**：词表与映射有静态门，但没有 appearance e2e 的截图对比。
- **口型本片没有改动**：`appearance.e2e.mjs` 的 E8 已经量过嘴部开合与静音闭合
  （响正弦打开、连续静音归零），这条读数此前就在；本轮没有碰它。
- **没有推流**：叠加层与推流一条都没做。
