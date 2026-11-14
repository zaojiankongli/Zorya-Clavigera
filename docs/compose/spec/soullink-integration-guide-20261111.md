# Soullink Emotion SDK：学习与接入指南

日期 2026-11-11。上游仓库 `nanlingyin/soullink-emotion-sdk`，本地 checkout 与 `origin/main`
都是 `02cd75ac0a085a87d84d1a885f1b33eca8742d53`（2026-09-21），工作区干净。全部包版本
`0.2.0-beta.1`，Apache-2.0。

本文是「怎么读懂它、怎么往 Sora 里加东西」的入口。引擎逐模块的分析在
`soullink-emotion-engine-research-20260926.md`（879 行，20 节），本文不重复那部分。

## 1. 它解决的问题

Live2D 桌宠的常见做法是「收到一句高兴的话，播一段高兴的动画」。这种做法在长对话里会露馅：
情绪没有强度、不会自己平息、动作之间没有呼吸，两次同一情绪的反应完全相同。

Soullink 把角色表现分成持续状态与一次性事件两类，各自由独立的层负责：

- 连续情绪由 VAD 三轴维护（Valence 愉快度、Arousal 唤醒度、Dominance 掌控感），带强度，且会随时间自行平息。
- 表情走 FACS/AU 这套模型无关的语义（微笑、皱眉、注视、姿态），再由 ModelProfile 换算成某个模型真实的 Cubism 参数 ID 与范围。
- 动作按来源分层（Idle、VAD 手势、反应、语音表现），各层独立混合，互不覆盖。
- 口型由音频音量驱动，且对嘴部开合参数保留独占。

输入是消息、外部事件、语音状态；输出是每帧一份 `Record<CubismId, number>` 加一组原生动画指令。

## 2. 九个包

| 包 | 源码规模 | 职责 | 运行环境 | Sora 使用 |
| --- | --- | --- | --- | --- |
| `engine` | 71 files / 10,520 行 | VAD、FACS/AU、Idle、反应时序、口型、参数混合 | Browser / Node | 使用（vendored） |
| `runtime-core` | 9 / 1,997 | 会话编排：消息队列、三个模型端口、TTS、Audio、Clock | Browser / Node | 不用 |
| `planner-openai` | 13 / 2,762 | OpenAI 兼容的反应、反思、主动消息、说话动作规划 | Browser / Node | 不用 |
| `classifier-embedding` | 13 / 1,492 | Embedding 情绪分类，1,400 条中文语料，规则降级 | Browser / Node | 不用 |
| `profile-generator` | 6 / 2,183 | 扫描模型文件生成 `soullink.profile.json` | Node | 用过产物 |
| `live2d-pixi` | 13 / 858 | PIXI v7 + `pixi-live2d-display` 渲染 | Browser | 不用 |
| `devtools-vue` | 24 / 5,532 | Vue 校准面板：覆盖率、参数 sweep、映射编辑 | Browser / Vue 3 | 未接 |
| `api-client` | 10 / 1,241 | Soullink HTTP API 客户端与 runtime adapter | Browser / Node | 不用 |
| `sdk` | meta | 一次安装全部子包 | — | 不用 |

`engine` 有两个入口：根入口 `@soullink-emotion/engine` 是策展过的稳定面（85 个符号），
`@soullink-emotion/engine/internal` 是完整内部面。Sora 两个都用——内部面拿
`EmotionStateController`、`VADExpressionMapper`、`defaultFACSState`、`neutralVAD`、
`SUPPORTED_SPEECH_PERFORMANCE_EMOTIONS`。

`0.2.0-beta.1` 没有发布到 npm（npm 上只有 `0.1.0-beta.1`，2026-07-18），Sora 因此用 vendoring。

## 3. 五层与每帧顺序

```mermaid
flowchart LR
    A[消息 / 外部事件 / 语音状态] --> B{表情语义来源}
    B -->|engine 本地规则| C[EmotionIntent]
    B -->|classifier-embedding| C
    B -->|planner-openai| C
    C --> D[VAD 连续情绪]
    C --> E[FACS / AU 表情]
    C --> F[Idle / 手势 / 反应 / 语音动作]
    D --> G[分层混合]
    E --> G
    F --> G
    G --> H[ModelProfile 参数映射]
    H --> I[逐帧平滑]
    I --> J[渲染器写 Cubism Core]
```

每帧的处理顺序是固定的八步：

1. `MessageClassifier` 先给出即时 `EmotionIntent`，角色不必等大模型就开始反应。
2. 对话模型的 `planReaction()` 返回回复、`vadTarget`、是可选动作计划；
   没有单独的 `motionPlanner` 时，回复计划里的 `parameterPlan` 随语音一起启动。
3. `EmotionStateController` 更新连续 VAD，`VADExpressionMapper` 把当前 VAD 换算成基础 FACS。
4. engine 把 Idle、VAD 微动、VAD 手势、反应、反思、等待语音动作、LipSync、语音表现混合成当前 FACS。
5. `ModelProfileAdapter` 把 FACS 与自定义通道映射成当前模型的真实 Cubism 参数。
6. `privateEmotionMap` 按情绪与 VAD 追加脸红、泪、阴影这类模型私有效果。
7. 外部参数计划作为说话 overlay：只覆盖计划里出现的真实参数 ID，这些 ID 以计划为准。
8. `LayeredParameterMixer` 按 `parameterSmoothing` 逐帧平滑，交给渲染器写入。

各层职责边界：动作模型负责「这段台词里做什么独特动作、幅度多大」，VAD/FACS 负责持续情绪底色，
Idle 负责始终存在的生命感，LipSync 负责嘴部开合。
## 4. 核心概念

### 4.1 EmotionIntent

一次即时反应的语义输入。这是 engine 与上游语义层之间唯一的接头。

```ts
interface EmotionIntent {
  emotion: string;
  variant?: string;
  naturalEmotion?: string;
  naturalVariant?: string;
  naturalVAD?: Partial<VADVector>;
  intensity: number;
  contextTags: string[];
  sourceMessage?: string;
}
```

`naturalVAD` 比离散情绪更细腻：分类器或 Planner 给出连续坐标时，engine 走它而不是查预设表。

### 4.2 VAD 三轴

| 轴 | `-1` 方向 | `+1` 方向 |
| --- | --- | --- |
| Valence | 消极、不愉快 | 积极、愉快 |
| Arousal | 平静、疲惫 | 兴奋、紧张、高能量 |
| Dominance | 退缩、顺从、不确定 | 自信、主动、强势 |

`anger` 与 `anxiety` 都可能是负 Valence、高 Arousal，前者 Dominance 高、后者低。这个差异会
分别影响眉形、视线、身体前倾与动作力度。内置预设 15 个：`neutral`、`calm`、`happy`、`excited`、
`shy`、`affectionate`、`curious`、`confused`、`tired`、`sad`、`anxiety`、`anger`、`angry`、
`concerned`、`surprised`，用 `getVADPreset(emotion, variant)` 取。

engine 的说话表现词表（`SUPPORTED_SPEECH_PERFORMANCE_EMOTIONS`）是另一套 16 个词，
与 VAD 预设不完全重合：`neutral`、`happy`、`sad`、`anger`、`fearful`、`surprised`、
`disgusted`、`calm`、`excited`、`affectionate`、`shy`、`curious`、`concerned`、`tired`、
`anxiety`、`confused`。说话动作按这套词选模板，越界的词会被 `normalizeSpeechPerformanceEmotion`
归到 `neutral`。

### 4.3 FACS / AU

`facsKeys` 共 24 个键：`browInnerUp`、`browOuterUp`、`browDown`、`eyeOpen`、`eyeSmile`、
`eyeSquint`、`eyeBlinkL`、`eyeBlinkR`、`mouthSmile`、`mouthFrown`、`mouthOpen`、`mouthPucker`、
`gazeX`、`gazeY`、`headX`、`headY`、`headZ`、`bodyX`、`bodyY`、`bodyZ`、`blush`、`tear`、
`sweat`、`breath`。另有 `actionUnitDefinitions` 一组 32 个 AU 键（`au01InnerBrowRaiser` 等），
是 FACS 之外的第二套更细的语义。

### 4.4 ModelProfile

跨模型的唯一接头。关键字段：

| 字段 | 作用 |
| --- | --- |
| `modelPath` | `.model3.json` 的公开 URL |
| `parameterMap` | FACS 键到 Cubism 参数规则 |
| `idleConfig` | 该模型的待机参数范围 |
| `neutralParams` | 参数中性值，用于增益与恢复 |
| `parameterSmoothing` | 参数平滑速度 |
| `nativeAnimations` | 扫描到的 exp3 与 motion3 目录 |
| `expressionMap` | 情绪与变体到原生 expression 的映射 |
| `motionMap` | 语义动作名到原生 motion 的映射 |
| `privateEmotionMap` | 模型私有效果参数与情绪/VAD 的声明式映射 |
| `capabilities` | 12 个能力位（`headControl`、`eyeBlink`、`blush`、`tear`、`sweat` 等） |

一条规则的形状：

```json
"headX": { "target": "ParamAngleX", "mode": "set", "scale": 30, "min": -30, "max": 30 }
```

`mode` 有 `set` / `add` / `subtract`。`min` / `max` 描述通道幅值的值域，先按它把幅值钳住再按
`mode` 取号——先取号再钳会把 `subtract` 规则的合法负增量整段夹成 0。

`motionMap` 的键是语义名（与 Core 表现层 `MOTIONS` 同一套：`idle` / `nod` / `shake` / `wave`），
值里的 `file` 才是模型文件。渲染器按这套语义名注册与播放，写成文件名会查不到。

### 4.5 RuntimeSnapshot

每帧输出：`live2dParams`（`Record<CubismId, number>`）、`nativeAnimation`（原生动画指令）、
以及当前的 VAD、FACS、plan 等诊断字段。渲染器要同时消费两份：

```ts
renderer.applyNativeAnimation(snapshot.nativeAnimation);
renderer.setParameters(snapshot.live2dParams);
```

只调 `setParameters` 会让 exp3 表情永远不播。

### 4.6 两类 seed，不要混

| seed | 控制范围 | 建议 |
| --- | --- | --- |
| `triggerIntent(..., { seed })` | 这一次反应的 FACS 采样、时序、头歪、细微变体 | 正常省略，让每次反应有变化 |
| `motionStyle.seed` | 整个会话的眨眼、注视、Idle 动作序列 | 省略；录像回放与测试固定 |

即使反应 seed 固定，画面仍受当前 VAD、上一帧 FACS、触发时刻与持续运行的 Idle 层影响。完整复现
需要三段一致：`motionStyle.seed`、输入顺序、帧时间。

`SpeechPerformancePlanner` 另有 `createSpeechPerformanceSeed({ turnOrdinal, segmentOrdinal, emotion,
durationMs, revision })`：按回合派生 seed，同一输入必得同一段说话动作。这条性质是浏览器旅程
能复现舞台计划的依据。
## 5. engine 的接口分组

根入口导出的 85 个符号按用途分七组。写新代码时先在这一组里找，找不到再进 `./internal`。

| 组 | 符号 |
| --- | --- |
| 运行时编排 | `SoullinkRuntime`、`RuntimeSnapshot`、`SoullinkRuntimeOptions`、`motionStylePresets`、`MotionStyleOptions` |
| 语音表现 | `SpeechPerformancePlanner`、`planSpeechPerformance`、`sampleSpeechPerformance`、`sampleSpeechPerformanceCurve`、`deriveSpeechPerformanceCapabilities`、`createSpeechPerformanceSeed`、以及 `SPEECH_PERFORMANCE_CURVES` / `SPEECH_GESTURE_TEMPLATES` / `SPEECH_EXPRESSION_VARIANTS` / `speechGestureChannels` / `speechExpressionChannels` |
| 情绪与 VAD | `getVADPreset`、`emotionVADPresets`、`EmotionIntent`、`VADVector` |
| FACS / AU | `facsKeys`、`actionUnitDefinitions`、`actionUnitKeys`、`FACSKey`、`PartialFACSLikeState` |
| Profile | `loadModelProfile`、`detectCapabilities`、`deriveNeutralParams`、`deriveParameterSmoothing`、`computeAdaptationCoverage`、`isStandardId`、`CURRENT_SCHEMA_VERSION`、`ModelProfile`、`ParameterMap`、`ParameterMapRule` |
| Idle 与原生动画 | `IdleActionScheduler`、`resolveNativeAnimation`、`NativeAnimationDirective`、`IdleActionSchedulerState` |
| 消息分类与数学 | `MessageReactionClassifier`、`clamp` |

`./internal` 提供根入口没有的控制器：`EmotionStateController`（VAD 状态机）、`VADExpressionMapper`
（VAD 到 FACS）、`VADGestureController`、`VADMicroMotionController`、`VADPrivateParameterOverlay`、
`defaultFACSState`、`neutralVAD`、`SUPPORTED_SPEECH_PERFORMANCE_EMOTIONS`（16 个词）、
`ModelProfileAdapter`、`LayeredParameterMixer`。

## 6. Sora 当前的接入

### 6.1 引入方式

`shell/vendor/soullink-engine/` 里放的是上游 `packages/engine/dist` 的逐字节拷贝（五个文件
SHA-256 全等），加一份 `manifest.json` 记录来源提交。`tests/test_soullink_engine_contract.py`
比对哈希，上游一换版本就会红。

### 6.2 四个适配器

| 文件 | 行数 | 职责 |
| --- | --- | --- |
| `shell/src/avatar/soullinkAdapter.ts` | 88 | 说话期间按 `SpeechPerformancePlanner` 生成头/身/视线动作 |
| `shell/src/avatar/soullinkIdleAdapter.ts` | 159 | 安静期间的 idle 动作与情绪底色投影 |
| `shell/src/avatar/soullinkProjection.ts` | 65 | 语义 emotion 映射与 profile 规则换算，两条路径共用 |
| `shell/src/avatar/speechOwnership.ts` | 21 | 参数所有权声明与 `ProjectionViolationError` |
| `shell/src/avatar/soullinkProfile.ts` | 24 | 部署根与 `motionMap` 加载 |

`shell/src/components/AvatarStage.vue` 是装配处：说话边沿启停 speech 循环，`visible` 变化启停
idle 循环，两条循环各自熔断（连续 3 帧失败按违约处理并显示错误）。

### 6.3 参数所有权的不变式

`SORA_OWNED_SPEECH_PARAMS` 声明四个参数永远归 Sora 手写逻辑：

```ts
"ParamMouthOpenY",   // 播放层与语义 lip_sync 合并出的口型
"ParamEyeLOpen",     // CompanionModel.update 的 blink
"ParamEyeROpen",
"ParamBreath",       // CompanionModel.update 的呼吸
```

任何一条 profile 规则的目标属于这四个参数时，`applyProfileRule` 整条通道跳过；engine 的投影
写出白名单通道之外的值时，`ProjectionViolationError` 就地抛出。渲染器入口与适配器采样都抛这一类，
舞台据此把「接线错误」与「单帧数值异常」分开处理：前者停循环并显示错误，后者只丢那一帧。

engine 把说话期的语义通道分成四组声明（`speechPerformanceSemanticChannels`）：

| 组 | 通道 | 归属 |
| --- | --- | --- |
| `speechGesture` | `headX`、`headY`、`headZ`、`bodyX`、`bodyY`、`bodyZ`、`gazeX`、`gazeY` | 说话动作，engine 生成 |
| `expressionAccent` | `browInnerUp`、`browOuterUp`、`browDown`、`eyeSquint`、`eyeSmile`、`mouthSmile`、`mouthFrown`、`mouthPucker`、`blush`、`tear`、`sweat` | 表情重音，engine 生成 |
| `mouthSync` | `mouthOpen` | 口型，归宿主 |
| `idleMotion` | `breath`、`eyeBlinkL`、`eyeBlinkR` | 呼吸与眨眼，归宿主 |

后两组不在 engine 的两份白名单里，所以 engine 不会去写它们。Sora 的
`SORA_OWNED_SPEECH_PARAMS` 就是这三组再加 `ParamBreath` 的模型参数形式：两边的边界一致，
`soullinkOwnership.mjs` 守这条线。

### 6.4 为什么 `ambientDriftStrength: 0`

`EmotionStateController` 没有「精确设置外部情绪」的入口，只有 `nudge`、`blendTo`、`nudgeVAD`。
`nudge` 走 62.8% 且会重新延长 hold，`neutral` 事件之后面容会继续保持情绪几十秒。所以 Sora：

- 安静时用 `blendTo(neutralVAD, 1)` 回基线，不走 `nudge`。
- 配 `ambientDriftStrength: 0` 关掉自发漂移：`updateAmbientDrift` 在 `strength <= 0` 时直接返回，
  engine 的 VAD 只随 Core 事件移动，不会自己产生用户可见的心情变化。

这条是「不改 engine 源码」接入的前提。Core 的语义 emotion 是唯一权威，engine 只做短时、非持久的
身体表现投影。

### 6.5 情绪映射

Core 六种语义 emotion 到 engine 词表的显式映射：

| Core | engine | 说明 |
| --- | --- | --- |
| `neutral` | `neutral` | 同名 |
| `happy` | `happy` | 同名 |
| `sad` | `sad` | 同名 |
| `surprised` | `surprised` | 同名 |
| `thinking` | `curious` | engine 无同名项 |
| `listening` | `calm` | engine 无同名项 |

`tests/test_soullink_speech_adapter.py` 派生的 node 检查会断言每个映射目标都包含在
`SUPPORTED_SPEECH_PERFORMANCE_EMOTIONS` 里——engine 换词表时这里会红。

## 7. 不接入的包与理由

| 包 | 理由 |
| --- | --- |
| `runtime-core` | `createSoullinkSession` 自己拥有对话、反思、主动开口，注入 clock/audio/planner/tts/classifier 五个端口。Sora 的 Core 已经是这些状态的所有者，接管会形成第二套记忆与情绪。 |
| `planner-openai` | 反应、反思、主动消息的规划与 `life_loop` + `InitiativeSpeaker` 重复；说话动作规划（JEV 多帧参数关键帧）是 Sora 唯一没有的能力，但要求一次 OpenAI 兼容调用，与「零 Provider 时不得连接」冲突。 |
| `classifier-embedding` | 与 `SORA_DECISION_PROFILE` 决策链重复，且要 Embedding 服务。 |
| `live2d-pixi` | 与 Sora 已有的官方 Cubism SDK 渲染器重复，且要引入 PIXI v7 与 `pixi-live2d-display` 两个新依赖。 |
| `api-client` | 面向 Soullink 托管服务，Sora 的 IPC 是自己的。 |
| `devtools-vue` | 校准面板有实用价值（见 §9.4），但它是 Vue 3 组件包，进发布产物不合适。 |
## 8. 新增能力的路径

### 8.1 加一个语义动作

动作名的唯一来源是 Core 的表现层词表 `core/src/sora/presence/presentation.py` 的 `MOTIONS`
（当前 `idle` / `nod` / `shake` / `wave`）。加一个动作要同时改四处：

1. `MOTIONS` 加名字，`PresentationState` 的校验就会接受它。
2. 每个模型的 `shell/public/live2d/<模型名>/<模型名>.profile.json` 的 `motionMap` 各加一项，
   `file` 指向真实的 `.motion3.json`。模型清单是 `shell/src/avatar/live2d-models.json`。
3. `shell/src/avatar/soullinkProfile.ts` 的 `PRESENTATION_MOTIONS` 加同一个名字（装载期用它检查
   缺口并报一次警告）。
4. `shell/src/avatar/cubismRenderer.ts` 的 `apply()` 里把状态映射到 `play("<语义名>")`。

`play()` 的唯一合法入参是 `motionMap` 的键。写成模型文件名会查不到，`play()` 静默返回，画面只是
「模型没动」——这一类缺陷不会报错、不会影响其他功能，只能靠装载期的缺口警告发现。

### 8.2 加一个情绪

Core 的 `EMOTIONS` 是六个词的封闭集合。扩它要同时改：`presentation.py` 的 `EMOTIONS`、
`shell/src/avatar/types.ts` 的 `Emotion`、`soullinkProjection.ts` 的 `EMOTION_TO_ENGINE`、以及
`soullinkIdleAdapter.ts` 的情绪事件路径。engine 侧的 16 个词在 `SUPPORTED_SPEECH_PERFORMANCE_EMOTIONS`
里，`EMOTION_TO_ENGINE` 的目标必须包含在其中。

### 8.3 换模型

换模型要重做的是 profile，不是代码：

1. 模型目录放进 `shell/public/live2d/<模型名>/`，含 `.model3.json`、moc3、纹理，尽量补 `.cdi3.json`、
   `.exp3.json`、`.motion3.json`。
2. 用 `profile-generator` 扫描生成 `soullink.profile.json`（`Live2DProfileAutoGenerator.ensure()`）。
   有 `.cdi3.json` 时启发式映射优先级最高；没有时只能从 `motion3.json` 的 Curves 取证明存在的参数。
3. 在 `shell/src/avatar/live2d-models.json` 的 `models` 里登记新模型（`id`、
   `displayName`、`directory`、`profile`）；默认模型由该文件的 `default` 决定。
4. 跑 `tests/test_soullink_engine_contract.py` 与 `tests/test_motion_lease.py`。

profile 的 `capabilities` 必须与 `parameterMap` 一致：`tear: false` 意味着 `tear` 通道会被
`applyFallbackStrategies` 裁掉，留着 `tear` 规则也不会生效。

### 8.4 接 JEV 说话动作（未做，进入前要过的四道门）

JEV 是 Soullink 里 Sora 唯一没有的能力：把当前模型的参数清单与语音上下文交给一个动作模型，
换回一组多帧参数关键帧，由 `ParameterPlanSequencer` 用 `easeInOut` 在帧之间插值。

要接它，四道门必须先过：

1. **零 Provider**：JEV 要一次外部模型调用。当前约束是「未配置不得连接」，所以只能做成可选端口，
   未配置时返回空计划、继续用 VAD/FACS 与 Idle。
2. **口型所有权**：JEV 不得覆盖嘴部开合参数（`MouthOpen`、`JawOpen`），那归 LipSync。
   非开合嘴型（`MouthForm`、smile、pucker）可以交给 JEV。
3. **参数校验**：返回的 ID 必须是当前模型真实存在的参数，值必须在 `min..max` 内，帧数与 `duration`
   要有上限。这三条必须在接收侧再校验一次，不能只信模型输出。
4. **省略语义**：一个参数在某帧出现后，下一帧省略它会被缓动到 `0`。要保持或回到非零中立值，
   必须在后续帧显式重复目标值。这条是最容易出错的地方。

请求与返回的形状见上游 `docs/integration-tutorial.md` §8。

## 9. 容易踩的地方

### 9.1 白名单通道之外的值会抛错

`speechGestureChannels` 与 `speechExpressionChannels` 是封闭集合。engine 新增通道而 Sora 的适配器
没跟着更新时，`sample()` 会抛 `ProjectionViolationError`，舞台停循环并显示「形象投影失败」。
这是有意的：接线错误必须可见，60fps 每帧刷 console 不如停一次。

### 9.2 两组通道不在任何规划器可写的白名单内

engine 的四组语义通道（见 §6.3）里，`mouthSync` 与 `idleMotion` 两组不在任何规划器可写的白名单
内。`soullinkOwnership.mjs` 断言「可投影集合 = 白名单通道的映射目标 − Sora 所有权参数」，
任何一侧漂移都会红。

### 9.3 动作预算按语音时长分档

`resolveGestureCount` 的规则是固定的：时长 `< 850ms` 不出手势、`< 1800ms` 一个、`< 3600ms` 两个、
更长三个。短句没有手势是设计，不是配置错误。另外 `motionBudget.maxMotionDensity` 与
`minRestWindowMs` 共同约束总动作量。

### 9.4 Profile 覆盖率是真实缺口

当前的测试模型（`lafei`、`xuefeng`）各覆盖 24 个 FACS 键中的 17 个。未映射的七个是 `bodyY`、
`browDown`、`browOuterUp`、`eyeSmile`、`mouthPucker`、`sweat`、`tear`：模型没有 `.cdi3.json`，
映射目标只能从 `motion3.json` 的 Curves 与真实 moc3 的参数表里取，而这两个模型没有 EyeSmile、
BrowAngle/BrowForm、MouthPucker、Tear、Sweat 参数，bodyY 也没有任何动作动画它。要补这些通道，
用 `devtools-vue` 的校准面板做一次参数 sweep 确认方向与范围，
再写进 profile。

### 9.5 上游不再动了

仓库只有 `v0.1.0-beta.1` 一个 tag，`0.2.0-beta.1` 停在 beta 近两个月没有新提交。这意味着
vendored 的 `dist` 短期不会过期，也意味着上游不会替我们修问题。`EmotionStateController` 缺精确
设置入口这条限制会一直成立。

## 10. 验证

改到 Soullink 相关代码后跑这几道：

```powershell
cd core
uv run pytest -q -c pyproject.toml ../tests/test_soullink_engine_contract.py `
  ../tests/test_soullink_speech_adapter.py ../tests/test_soullink_idle_adapter.py `
  ../tests/test_motion_lease.py ../tests/test_speech_ownership_window.py
uv run python scripts/shell_lint.py
uv run python scripts/shell_build.py
uv run python scripts/e2e_appearance.py
uv run python scripts/e2e_ui.py
```

| 用例 | 守什么 |
| --- | --- |
| `test_soullink_engine_contract.py` | vendored dist 与上游哈希一致；`parameterMap` 的 target 都在真实参数集合里；无映射覆盖率 |
| `test_soullink_speech_adapter.py` | 说话投影只写白名单通道；不出现所有权参数；head 确实移动；停止后归零 |
| `test_soullink_idle_adapter.py` | idle 动作在安静时出现、说话时退让、停止后恢复 |
| `test_motion_lease.py` | 一次性 motion 的曲线确实覆盖手写层参数；租约剔除口型 |
| `test_speech_ownership_window.py` | 所有权窗口的边界 |
| `e2e_appearance.py` | 真实浏览器里的完整链路：加载、情绪、口型、投影违约可见 |

## 11. 与既有文档的分工

| 文档 | 覆盖 |
| --- | --- |
| 本文 | 九个包的用途、核心概念、engine 接口分组、Sora 现状、新增能力的步骤、易错点 |
| `soullink-emotion-engine-research-20260926.md` | 引擎逐模块分析、每帧数据流细节、情绪状态限制、FACS 与参数所有权、性能读数、状态机、接入顺序修订 |
| `soullink-emotion-engine-research-20260926.md` §20 | 2026-09-27 的复核：接线图与 profile 缺口 |
