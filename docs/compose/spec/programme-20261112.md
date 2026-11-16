# R7a：节目单与段落规则（2026-11-12）

- 状态：**实现完成，验证见 §5 与 §6**。R7 分两片：节目单、推进与规则（§1–§5），
  休息段真的不出声（§6）。
- 上游：`docs/plans/2026-11-12-live-presence-plan.md`（R7）、
  `docs/compose/spec/cadence-policies-20261112.md`（stage 节奏）。

## 1. 节目单是什么

一份声明式的段落表：这一段做什么、多长时间、允许什么形状的输出。八小时的直播
由循环达到——节目单只写一轮（145 分钟），跑完从头再来，不需要把八小时切成一段段，
也不会在第 N 小时空转。

```
开场 5 分钟      打招呼，说清今天这一段要做什么
主段一 45 分钟   把第一件事讲完
答疑 20 分钟     只回答观众的问题
主段二 60 分钟   第二件事，或者接着第一件往下做
歌回 5 分钟      唱一首准备好的歌，说话静音
休息 10 分钟     喝水，不说话
```

## 2. 段落规则

规则是声明值，集中在一处，不散在提示词里：

| 段落类型 | 一次最多几句 | 主动抛话题 | 接观众问题 | 说明 |
|---|---:|---|---|---|
| `open` | 2 | 是 | 否 | 开场 |
| `talk` | 4 | 是 | 否 | 主段 |
| `respond` | 2 | 否 | 是 | 回应段 |
| `break` | 0 | 否 | 否 | 休息 |
| `song` | 0 | 否 | 否 | 歌曲段（G4 加入）：说话静音，这一段有事发生 |

`song` 是规则表里的第五类。`STAGE_PROGRAMME` 在主段二与休息之间用它
（歌回，5 分钟）：歌曲驱动在这一段唱一首（见
`song-driver-and-lyric-events-20261116.md`），说话静音由 `max_sentences=0` 强制。

`break` 的 0 句是硬规则：休息段落里她不出声，节目单不靠「提示词里说一句轻一点」。

## 3. 推进

`ProgrammeRunner` 按注入的时钟算「现在是哪一段、这一段走了多久、还剩多久、第几轮」。
纯时间比较，没有数据库、没有模型调用。

`render()` 生成一段给提示词用的话，只描述当前段落，不复述整份节目单：
标题、目的、剩余分钟数、这一段允许的输出形状。

## 4. 运行时接线

`app.py` 在 `SORA_CADENCE=stage` 时建一个 `ProgrammeRunner` 挂到 `ctx.programme`；
companion 节奏下它是 `None`——陪伴没有节目单，也不需要。`autonomy.status` 增加
`programme` 一节报当前段落、序号、已用与剩余秒数、第几轮。

## 5. Verification

`cd core` 下执行：

- `uv run pytest -q -c pyproject.toml ../tests/test_programme.py` → **15 passed**
  （2026-11-16 复核：歌回段加入默认节目单，新增歌回渲染用例）。
  覆盖：节目单总时长 145 分钟且段落顺序与类型正确；非法段落（时长为 0、未知类型、
  空节目单、重复 id）当场抛错；开场段剩余 300 秒；跨过 5 分钟后进入主段一且已用
  60 秒；循环节目单在第 146 分钟回到开场并记第 1 轮；不循环的节目单走完之后停在
  最后一段且剩余为 0；提示词段落只描述当前段（开场说 2 句、主段说 4 句且不限制
  换话题）；休息段与歌回段都说「不说话」；答疑段说「观众的问题优先回答」；
  status 的字段与取值（六段）。
- 与 CoreContext 契约门、自动化诊断合跑 **54 passed**。
- `uv run ruff check src/sora/application/programme.py src/sora/app.py
  src/sora/ipc/server.py src/sora/ipc/handlers/autonomy.py` → `All checks passed!`

## 6. 休息段真的不出声

节目单的第一条消费点：`InitiativeSpeaker.maybe_speak_on_tick` 在候选判定之前读
当前段落，规则说 `max_sentences == 0` 就直接记 `programme_break` 并返回。这样
休息段不是「提示词里请轻一点」，而是一条会留下记录的门。

`SILENCE_REASONS` 增加 `programme_break`；壳侧的沉默原因文案表同步加一行
「这一段在休息」——那条门要求 Core 的每个沉默原因在页面上都有中文，漏一个就会
静默落进兜底句。

验证：`tests/test_programme_break.py` **2 passed**（休息段记下 `programme_break`；
说话段不使用这个原因），与主动性测试合跑 **47 passed**。

### 6.1 复核（2026-11-15）

`test_programme.py` 复跑 **14 passed**、`test_programme_break.py` **2 passed**（两文件共 16）。
规则表五类（含新增的 `song`）、`MappingProxyType` 只读视图、`STAGE_PROGRAMME` 的 140 分钟
五段结构、`SILENCE_REASONS` 里的 `programme_break` 都与当时的代码一致。

### 6.2 歌回段加入默认节目单（2026-11-16）

`STAGE_PROGRAMME` 在主段二与休息之间插入歌回段（5 分钟，`song` 类），一轮
145 分钟、六段。`DEFAULT_SCENES` 同步加 `song → 歌曲`（OBS 场景本身是布置
工作，与其余四段同一条边界）。歌曲驱动与歌词事件见
`song-driver-and-lyric-events-20261116.md`。复核：`test_programme.py`
**15 passed**、`test_programme_break.py` **2 passed**、`test_soak_invariants.py`
**3 passed**（八小时浸透见过全部六段）。

## 7. 代码审查

`programme.py` 走完一轮 `ocr scan`（session `c51530fc`，3 条，全部核验为真并修复）：

1. **剩余时间为 0 时渲染成「还剩大约 1 分钟」。** 不循环的节目单走完之后
   `remaining_s=0`，`max(1, ...)` 把「这一段已经结束」说成了「还剩一分钟」，这段
   文本会直接进提示词。改成按分钟取整，0 分钟时说「这一段已经结束」。
   回归用例：`test_the_prompt_block_says_the_segment_is_over`。
2. **`Segment.rules` 直接返回模块级 dict。** 任何调用方都能改写整份节目单的规则，
   而 `frozen` 对 dict 内容毫无保护。改为 `MappingProxyType` 只读视图。
   回归用例：`test_the_rules_view_cannot_be_mutated`。
3. 第 1 条的代码形态修正（把「分钟」拼两遍），一并按第 1 条的方式改掉。

## 8. 诚实清单

- **节目单已进提示词**：`programme.segment` 是提示词的一项（序号 97，优先级 34，
  非必需，仅 stage），见 `output-filter-and-stage-pacing-20261112.md` §2。
  它约束的是输出形状；真正说什么仍由人格与上下文决定。
- **节目单是写死的**：`STAGE_PROGRAMME` 是代码里的常量，没有编辑界面，也不能按天
  不同。
- **没有真实直播读数**：145 分钟与各段长度都是声明值，没有跑过一场真实直播。
- **没有 persona 评测**：R7 的出口是 persona 评测与盲评，本片没有做。
