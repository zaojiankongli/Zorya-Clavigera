# 形象表现力：心情映射与引擎级区分（2026-11-12）

- 状态：**实现完成，验证见 §4**。对应差距文档 G8 的头两片：心情到语义情绪的映射、
  四个新情绪在渲染层的形状区分。3D 渲染器与真资产验证尚未做。
- 上游：`docs/plans/2026-11-12-neuro-gap-solutions.md`（G8）、
  `docs/compose/spec/presentation-vocabulary-20261112.md`（R6a 的词表）。

## 1. 心情有两个维度

R6 把词表扩到十个情绪，而 `presentation_from_mood` 仍然只产四个（happy/sad/
surprised/neutral）：它只看愉悦度，兴奋与满足都变成 happy、窘迫与难过都变成 sad。
四个新词于是只存在于类型定义里。

情绪是两个维度的产物：愉悦度说好不好，唤醒度说激不激动。现在的映射：

| 愉悦度 | 唤醒度 | 语义情绪 |
|---|---|---|
| 高 | 高 | `excited` |
| 高 | 低 | `happy` |
| 中 | 高 | `amused` |
| 中 | 中 | `neutral` |
| 低 | 高 | `confused` |
| 低 | 中 | `embarrassed` |
| 低 | 低 | `sad` |

缺唤醒度时按低处理，所以只给了愉悦度的老调用方行为不变。

## 2. 四个新形状

`faceShape` 是「她的脸在做什么」的唯一判定（占位渲染器与 Cubism 都读它）。它原来
把四个新情绪都退到旧形状上，现在各有自己的：

| 情绪 | 形状 | 含义 |
|---|---|---|
| `excited` | `grin` | 笑得更开，眉梢抬起 |
| `amused` | `laugh` | 嘴角上扬、眼睛眯起来 |
| `confused` | `puzzled` | 一边嘴角下沉、一边眉抬起（不对称才是困惑的样子） |
| `embarrassed` | `bashful` | 嘴角微收、两边眉压低 |

两个渲染器都跟着变：

- **Cubism**（`cubismRenderer.ts`）用 `ParamMouthForm`、`ParamBrowLY/RY`、
  `ParamEyeLOpen/ROpen` 的组合。这些参数名在这个模型上都存在——`parameter()` 对
  缺席的名字静默跳过，写错一个名字不会崩、只会安静地少一个表情，这正是四个新情绪
  之前看起来一模一样的机制。
- **占位渲染器**（`stubRenderer.ts`）按形状上色并改嘴形与眉毛。它的颜色表原来按
  emotion 索引，四个新情绪没有条目就全退到 neutral 的肤色——e2e 用 canvas，那是
  唯一能看到差别的渲染器。

## 3. 与词表门的关系

`tests/test_presentation_vocabulary.py` 仍然对着 `shell/src/avatar/types.ts` 的三个
联合类型逐项比对 Core 的三个集合。这一片没有增删词，只改映射与形状，所以那道门不变。

## 4. Verification

`cd core` 下执行：

- `uv run pytest -q -c pyproject.toml ../tests/test_mood_to_emotion.py` → **25 passed**。
  七种取值逐一钉住；缺唤醒度按低处理；返回的值都在 `EMOTIONS` 里；心情平面上
  15 个采样点每一个都有答案（`@parametrize` 各一行）。
- `node shell/e2e/moodFace.test.mjs` → `MOOD_FACE_OK`。覆盖：旧词表形状不变、四个
  新情绪各有形状、**四个映射到四个不同形状**（这条直接对着「新情绪看起来跟以前
  一模一样」那条缺陷）、显式表情仍优先、空状态与未知情绪退到中性。
- 心情与表现相关合跑（五个 mood 测试 + 词表门 + 消费者声明门 + CoreContext）→
  **51 passed**。
- `uv run ruff check src ../tests` → `All checks passed!`。
- `vue-tsc --noEmit` 通过（`FaceShape` 的联合类型扩展后所有消费点都对上）。

## 5. 诚实清单

- **没有真机截图对比**：形状有 node 行为检查与类型检查，但「兴奋看起来像兴奋」
  需要在一台带 GPU 的机器上看真实 Live2D 模型。参数名是按这个模型已验证存在的
  名字挑的，参数的具体幅值是估计值。
- **没有 3D**：`AvatarRenderer` 端口能容纳 VRM 渲染器，但没有实现。
- **四个新情绪还没有生产者**：心情能产出它们了，但语料与口头表达还没跟上——
  她不会因为兴奋而在文字上更兴奋。
- **`laugh` 的眯眼是常驻的**：真实的笑是一瞬间的，这里是持续状态。要做时间曲线
  需要一条短暂的表达通道，属于渲染侧的动画设计。
