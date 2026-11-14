# Live2D 动作映射（2026-11-12）

- 状态：**实现完成，验证见 §4**。对应 G8 的「形象表现力」与 Live2D 路线的收尾：
  14 个动作全部登记，情绪变化会触发一次性动作。
- 上游：`docs/compose/spec/presentation-g8-20261112.md`（情绪到形状）、
  `docs/compose/spec/broadcast-g5-20261112.md`（叠图层与 OBS）。

## 1. 选择动作的依据是可测量的

模型 `dujiaoshou_4` 自带 14 个动作。要判断每个动作是什么手势，我量了每条曲线的
摆幅（`max - min`，值在 `Segments` 的奇数位——取偶数位会把时间轴当成值）：

| 动作 | 时长 | AngleX / AngleY / AngleZ / BodyAngleZ（lafei 实测） |
|---|---|---|
| `touch_head` | 6.5s | 6.5 / 15 / **60** / 10.5 |
| `main_1` | 2.2s | 9.1 / **36** / 11.2 / 2.2 |
| `mission_complete` | 6.5s | 与 `touch_head` 同一段（字节相同） |
| `wedding` | 11.0s | 15 / 29.1 / 11 / 11（包络与 `idle` 相同） |
| `home` | 6.5s | 与 `touch_head` 同一段（字节相同） |
| `main_2` | 5.6s | **29.6** / **29.6** / 18.6 / 5.6 |
| `main_3` | 3.0s | **24** / 19.5 / 15 / 3 |
| `mail` | 6.5s | 与 `touch_head` 同一段（字节相同） |
| `idle` | 11.0s | 15 / 29.1 / 11 / 11（循环） |
| `login` | 5.4s | **35** / 28.4 / 33 / 5.4 |
| `mission` | 6.5s | 与 `touch_head` 同一段（字节相同） |
| `complete` | 6.5s | 与 `touch_head` 同一段（字节相同） |
| `touch_body` | 2.7s | 10 / 5 / **20** / 2.7 |
| `touch_special` | 6.1s | 16.1 / **20** / 6.1 / 6.1 |

幅度取每条曲线 `Segments` 取值位的 `max - min`，时长取 `Meta.Duration`。

`lafei` 的 `complete`、`home`、`mail`、`mission`、`mission_complete`、`touch_head` 六个
文件字节完全相同（sha256 前缀 `93E23D9F`，19013 字节）：它们之间按时长与幅度的区分
不存在，配到哪个语义或情绪只是名字上的分配。`xuefeng` 是同名的另一套动作，读数与
上表不同（它的 `touch_head` 是 4.9s），换默认模型时要按上表重测。

配对规则：先看主轴（X 水平 / Y 垂直 / Z 倾斜），再看幅度与时长。文件名只作辅助
线索。

## 2. 14 个动作的登记（两段声明）

`dujiaoshou_4.profile.json` 从 3 个动作扩到 14 个，分成两段：`motionMap` 放
Core 表现层 `MOTIONS` 里的六个语义动作，`emotionMotionMap` 放八个情绪手势。
分开是因为 `test_motion_lease.py` 要求 `motionMap` 的键必须属于动作词表，
情绪名混进去会让那道门变红；装载时两段合并成一张表，渲染器按名字查表即可。

| 语义名 | 文件 | 依据 |
|---|---|---|
| `idle`（循环） | `idle` | 常驻，11 秒循环 |
| `nod` | `touch_head` | Z 60（倾斜主导） |
| `shake` | `main_1` | Y 36（垂直主导），2.2 秒 |
| `wave` | `login` | X 35、Z 33（原有映射） |
| `tilt` | `mission_complete` | 与 `touch_head` 同一段 |
| `shrug` | `touch_body` | Z 20、X 10 |
| `happy` | `mission` | 与 `touch_head` 同一段 |
| `sad` | `complete` | 与 `touch_head` 同一段 |
| `surprised` | `main_2` | X 与 Y 各 29.6 |
| `thinking` | `main_3` | X 24、Y 19.5 |
| `excited` | `wedding` | 11 秒，包络与 `idle` 相同 |
| `amused` | `touch_special` | Y 20、X 16.1 |
| `confused` | `home` | 与 `touch_head` 同一段 |
| `embarrassed` | `mail` | 与 `touch_head` 同一段 |

## 3. 两处代码改动

**动作触发改成数据驱动。** `cubismRenderer.apply` 原来只有两条固定分支：`wave` 播
`wave`、`nod` 播 `nod`。Core 词表里的 `shake`/`tilt`/`shrug` 因此永远不会发生，而画面
看起来只是「模型没动」。现在按 `state.motion` 的名字去合并后的动作表查，查不到就
静默跳过（`play()` 本来就对未装载的名字返回）。切回 `idle` 不重播——它本来就在循环。

**情绪变化触发一次性动作。** `avatar/emotionMotion.ts` 的 `gestureForChange` 三条
不播的场合：第一次拿到状态不播（启动时不该跳一支舞）、情绪没变不播、这个情绪没有
配对不播。动作名就是情绪名，渲染器按 `state.emotion` 去合并后的动作表里查。

## 4. Verification

`cd core` 下执行：

- `node shell/e2e/emotionMotion.test.mjs` → `EMOTION_MOTION_OK`。覆盖：启动不播、
  八个情绪各自没变时不重播、情绪变化时播对应动作、`neutral` 与 `listening` 不播、
  清单是八项且无重复。
- `uv run pytest -q -c pyproject.toml ../tests/test_presentation_vocabulary.py` →
  **5 passed**。新增两条：模型的 `motionMap` 必须覆盖 Core 的每个语义动作；
  情绪手势的每一项都必须在合并后的动作表里有条目**且文件真实存在**（配置写了而文件不在，
  装载期才会失败）。`test_motion_lease.py` 另行钉住 `motionMap` 的键只能来自动作词表。
- `../tests/test_stream_overlay.py` → **14 passed**（含新的手势行为检查）。
- `uv run ruff check src ../tests` → `All checks passed!`。
- `vue-tsc --noEmit` 通过。

## 5. 诚实清单

- **六个语义动作是同一段字节**：`nod`/`tilt`/`happy`/`sad`/`confused`/`embarrassed`
  在 `lafei` 上播出来完全一样，情绪之间的身体差别并不存在。要让它们不同，需要替换
  这六份素材。
- **没有在画面里逐一看过这 14 个动作**：主轴与幅度是实测的，配到哪个情绪是推断。
  `excited` 配 `wedding` 的依据是「最大的全身动作」，而 `wedding` 这个名字暗示的
  内容可能完全不合适。要确认只能把每个动作播一遍看，那需要人在屏幕前。
- **`amused`/`confused`/`embarrassed` 三个没有专属动作**：它们借用了 `touch_special`、
  `home`、`mail`，而那三个文件本来是为别的用途做的。
- **没有动作时长的退避**：情绪快速切换会连续触发动作，后一个打断前一个。真实使用
  中「情绪快速切换」不常见，但聊天里连续两句反差很大的话会触发。
- **`touch_body` 借给 `shrug`** 同样是按 BodyAngle 摆幅挑的，实际是什么手势未知。
