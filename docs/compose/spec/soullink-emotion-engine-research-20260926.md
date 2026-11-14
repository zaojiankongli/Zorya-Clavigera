---
feature: soullink-emotion-engine-research
status: research-in-progress
updated: 2026-09-27
source_repository: https://github.com/nanlingyin/soullink-emotion-sdk
source_commit: 02cd75ac0a085a87d84d1a885f1b33eca8742d53
scope: engine, runtime-core, live2d-pixi
---

# Soullink Emotion SDK 研究记录

这是一份持续追加的源码研究记录，不代表 Sora 已经接入，也不代表
11.7/11.8 的产品验收已经完成。当前结论基于本地仓库
`C:\Users\饶策\Desktop\me\soullink-emotion-sdk` 的固定提交
`02cd75ac0a085a87d84d1a885f1b33eca8742d53`。

## 1. 当前结论

Soullink 最有价值的部分不是它的聊天、Reflection 或 Provider 编排，而是
`@soullink-emotion/engine` 的连续表现管线：

```text
情绪意图 / VAD
  -> FACS/AU 与反应时间线
  -> Idle / VAD gesture / speech performance
  -> 分层混合
  -> ModelProfile 参数映射
  -> Cubism 参数
```

它可以补足 Sora 当前形象层的几个核心缺口：

- 呼吸、眨眼、注视和微动组成的持续生命感；
- 情绪不是一次性切换，而是有强度、回落和动作避重；
- 说话时头部、身体、视线与表情重音可以跟随语音片段；
- 同一套语义动作可以通过模型 Profile 适配多个 Live2D 模型；
- 主要计算在本地完成，不新增每轮 Provider 调用。

但不能直接把完整 Soullink runtime 当作 Sora 的情绪权威。Soullink runtime
内部有自己的 VAD current/target、衰减、ambient drift、dominant emotion 和
proactive/reflection 状态。Sora 的记忆、关系、情绪仍必须由 Core 持有。
因此接入目标应是：

```text
Sora Core 决定语义状态与反应意图
  -> Soullink engine 作为短时、非持久的身体表现投影
  -> Sora 的 AvatarRenderer / Cubism 绘制
```

`runtime-core` 不应作为 Sora 的第二个对话运行时接入。它适合独立的
Soullink 应用，但会同时拥有 conversation、planner、TTS、Audio、reflection
和 proactive 生命周期，与 Sora Core 的职责重叠。

## 2. 源码结构与职责

### 2.1 `@soullink-emotion/engine`

入口是 `packages/engine/src/public.ts`。公开 API 明确暴露了两条使用路线：

1. `SoullinkRuntime`：完整的本地表现运行时；
2. `SpeechPerformancePlanner` / `sampleSpeechPerformance`：只规划和采样说话动作。

引擎本身不依赖 DOM，也不会自行发起网络请求。主要模块如下：

| 模块 | 责任 | 对 Sora 的意义 |
|---|---|---|
| `EmotionStateController` | VAD current/target、趋近、衰减、环境微漂移 | 只能作为表现投影，不能替代 Core 情绪 |
| `VADExpressionMapper` | 连续 VAD 到基础 FACS | 提供持续情绪底色 |
| `RuntimeExpressionGenerator` | 一次反应的表情和时间线 | 提供有起止的即时反应 |
| `IdleEngine` | 呼吸、眨眼、注视、微动 | 提供安静陪伴时的生命感 |
| `IdleActionScheduler` | 低频点头、歪头、侧看等动作 | 提供非周期动作和避重 |
| `VADGestureController` | VAD 变化时的身体手势 | 让情绪变化不只体现在脸上 |
| `LipSyncController` | RMS/peak 或本地程序路径的口型 | 必须和唯一音频 owner 对齐 |
| `SpeechPerformancePlanner` | 说话期间的头/身/视线/表情重音 | 最适合接入真实 TTS 播放时间线 |
| `MotionMixer` | Idle、emotion、reaction、speech 等层混合 | 需要和 Sora 参数 owner 对齐 |
| `ModelProfileAdapter` | FACS/custom channel 到 Cubism 参数 | 模型可移植性的核心 |
| `LayeredParameterMixer` | 最终参数逐帧平滑 | 避免参数跳变 |
| `NativeAnimationResolver` | expression/motion 原生动作选择 | 可复用模型已有 motion，但要处理冲突 |

### 2.2 `@soullink-emotion/runtime-core`

`createSoullinkSession()` 是一个框架无关的会话编排器，注入：

- `PlannerClient` / `TextModelClient`
- `TtsClient`
- `AudioSink`
- `Clock`
- `MessageClassifier`
- 可选 `MotionPlannerClient`

它负责把分类、回复、TTS、播放和说话动作串起来。它还有 idle reflection、
proactive draft、fallback reply、voice request generation 等状态。

这对研究很重要：Soullink 项目已经把“身体表现”和“完整角色会话”分开了，
Sora 可以只取 engine，而不需要接受 runtime-core 的状态所有权。

### 2.3 `@soullink-emotion/live2d-pixi`

该包使用 PIXI v7 与 `pixi-live2d-display`，负责：

- 加载 Cubism Core；
- 加载 `.model3.json`；
- 读取 CDI 参数元数据；
- 将 engine 输出的 `Record<string, number>` 写入模型；
- 播放原生 expression/motion；
- 屏蔽内部 eye blink，避免和 engine 的眨眼重复；
- 跳过当前模型不存在的参数。

Sora 当前已经有直接使用官方 Cubism Web SDK 的
`CubismAvatarRenderer`，因此首期没有必要引入 PIXI renderer。可复用的是
engine 的语义和 Profile 思路，而不是强行替换渲染栈。

## 3. 每帧数据流

`SoullinkRuntime.update(timeSeconds, deltaSeconds)` 的主要顺序是：

```text
advanceState
  -> EmotionStateController.update
  -> emotion FACS layer
  -> IdleEngine
  -> VAD micro motion
  -> IdleActionScheduler
  -> VAD gesture
  -> reaction / reflection / voice waiting
  -> LipSyncController
  -> SpeechPerformance sample
  -> manual layer
  -> MotionMixer
  -> ActionUnitSolver
  -> ModelProfileAdapter
  -> private VAD parameters
  -> speech parameter overlay
  -> LayeredParameterMixer.smooth
  -> RuntimeSnapshot
```

这条链路说明了几个实际边界：

1. Soullink 输出最终的 Live2D 参数，不只是一个 emotion label。
2. 口型是在 FACS 混合后被 `applyLipSyncMouthGate()` 再次约束的，
   `mouthOpen` 只在 `voicePlaybackActive && lipSyncEnabled` 时有效。
3. speech performance 层主动排除了 `mouthOpen`、`eyeOpen`、
   `eyeBlinkL`、`eyeBlinkR`，不会抢嘴部开合和眨眼所有权。
4. manual 层优先级最高，适合调试和用户校准，但生产接入时必须避免把调试
   参数长期留在运行态。
5. 最终参数不是立即写入模型，而是经过按参数 speed 配置的平滑器。

`MotionMixer` 的层顺序是：

```text
idle
  -> emotion
  -> reaction
  -> speech
  -> speechPerformance
  -> manual
```

这比“收到 happy 就播放 happy 动画”更接近 Sora 需要的身体模型：
持续状态、一次反应和语音强调是不同层，能够同时存在但有明确优先级。

## 4. 情绪状态的关键限制

`EmotionStateController` 不是一个纯函数映射器。它维护：

- `current`：正在表现的 VAD；
- `target`：事件推动后的目标 VAD；
- `baseline`：角色基线；
- `ambientDrift`：低强度环境漂移；
- `holdRemainingSeconds`：情绪保持时间；
- `decayRate`：回到基线的速度；
- `dominantEmotion`：由当前 VAD 重新推断的情绪名。

公开方法主要是：

- `runtime.triggerIntent(...)`
- `runtime.applyVADTarget(...)`
- `runtime.applyVADDelta(...)`
- `runtime.setVADDecayRate(...)`
- `runtime.reset(...)`

这里没有一个公开的“把当前 VAD 精确设置成 Core 快照”的稳定入口。
`applyVADTarget()` 是向目标值插值，不是无损同步；每帧调用它还可能不断
延长 hold。`ambientDrift` 也会让输出在没有新事件时产生微小变化。

因此 Sora 有三种接入模式：

| 模式 | 做法 | 判断 |
|---|---|---|
| 事件投影 | Core 事件到达时调用 `triggerIntent`，之后让 engine 自然表现 | 最容易先跑通；表现会有独立衰减/微漂移 |
| 外部 affect 模式 | 扩展 engine，使 Core 提供 current/target VAD，engine 只做插值和表现 | 最符合 Sora 的状态所有权，建议作为正式目标 |
| 只接 speech performance | Core 自己维护 Idle/情绪，Soullink 只生成说话动作 | 最小风险，但无法充分发挥 SDK 的连续表现能力 |

正式接入应采用“外部 affect 模式”作为目标，先用“事件投影”做原型。
如果不扩展 engine，必须把其 VAD 明确标注为**非持久的表现缓存**，
不能让它参与 Core 的情绪、关系、记忆或主动性决策。

## 5. FACS 与参数所有权

### 5.1 FACS 是模型无关层

`FACSLikeState` 包含 24 个语义通道，包括：

- 眉毛：`browInnerUp`、`browOuterUp`、`browDown`
- 眼睛：`eyeOpen`、`eyeSmile`、`eyeSquint`、左右眨眼
- 嘴部：`mouthSmile`、`mouthFrown`、`mouthOpen`、`mouthPucker`
- 注视：`gazeX`、`gazeY`
- 头部/身体：`headX/Y/Z`、`bodyX/Y/Z`
- 效果：`blush`、`tear`、`sweat`
- 呼吸：`breath`

方向通道通常限制在 `-1..1`，眼睛开合允许到 `0..1.25`，其他强度通道
通常限制在 `0..1`。引擎在每层混合后都会 clamp。

### 5.2 Profile 才是跨模型契约

`ModelProfile` 记录：

- 模型身份、版本和资源路径；
- 参数映射 `parameterMap`；
- 自定义通道 `customParams`；
- 私有视觉效果 `privateEmotionMap`；
- 中立参数 `neutralParams`；
- 参数平滑 `parameterSmoothing`；
- 原生 expression/motion catalog；
- 模型能力和自动 Profile 来源。

`ModelProfileAdapter` 先按 FACS 语义求值，再按 rule 的
`set/add/subtract/inverse` 和范围写入真实参数。schema v2 还支持：

- 输入/输出范围；
- deadzone；
- gamma；
- ease 曲线；
- invertAround；
- 多目标参数。

这使得“同一个情绪映射复用于不同模型”成为可能，但前提是 Profile 真实、
经过校准，不能只相信自动猜测。

### 5.3 缺失能力的降级

`FallbackStrategy` 已实现三类实用降级：

- 模型没有 `eyeSmile` 时，用 `eyeOpen` 轻微收眼；
- 模型没有 `gazeX/Y` 但有头部控制时，把注视折算到头部；
- 模型没有 `breath` 但有 `bodyY` 时，把呼吸折算成身体上下微动。

脸红、泪和汗如果 Profile 没有相应能力会被移除，而不是写入不存在的
参数。这是 Sora 支持多模型和低配模型时应保留的行为。

### 5.4 原生 motion 的边界

引擎可以根据 `expressionMap` / `motionMap` 返回原生动画指令，
渲染器再播放 `.exp3.json` / `.motion3.json`。同时它会返回
`suppressParamIds`，让渲染器在原生动画生效时暂时不写冲突参数。

这解决了“程序化参数和模型原生动作同时写同一个参数”的一部分问题，
但 Sora 接入时仍需为每个模型定义 owner 表。至少要明确：

| 参数/动作 | 首选 owner |
|---|---|
| `mouthOpen` | 音频播放电平 / LipSync |
| 眨眼 | engine 或原生 motion，二选一 |
| 呼吸 | engine 或模型 physics，二选一 |
| 基础情绪表情 | engine FACS |
| 明确挥手/触摸动作 | 模型原生 motion |
| 头部/身体说话重音 | engine speech performance |
| 模型私有效果 | Profile 的 private effect |

不能让 Sora 当前 `CubismAvatarRenderer` 的手写呼吸/眨眼逻辑、Cubism
motion、Soullink engine 三者同时写同一参数。

## 6. 语音与说话动作

### 6.1 `SpeechPerformancePlanner`

规划器的输入包括：

- emotion；
- VAD；
- intensity/confidence；
- 语义 cue，例如 question、reassurance、emphasis；
- delivery hint，例如 ask、reflect、celebrate；
- 语音时长；
- 当前姿态；
- 模型支持的 gesture/expression channels；
- 音频 peak；
- lifecycle token 和 seed。

输出包括：

- 表情变体及其 FACS accent；
- 稀疏的 gesture beats；
- 每个 beat 的 start/duration/peak；
- head/body/gaze 通道；
- gaze 与 head 的跟随关系；
- motion budget 和使用密度。

它没有发网络请求，可以在语音开始前规划一次；播放期间只调用
`sampleSpeechPerformance(plan, elapsedMs)`。

### 6.2 计划的生命周期

`SoullinkRuntime.startSpeechPerformance()` 支持：

- `replace`：替换当前计划；
- `append`：排队下一个语音片段；
- `interrupt`：由宿主先清理旧计划，再开始新的表现。

计划可携带单调 `lifecycleToken`，runtime 会拒绝较旧 token 的迟到计划。
这对 Sora 的 utterance generation、取消、重连和迟到 TTS frame 很有价值。

### 6.3 `runtime-core` 的真实语音路径

`createSoullinkSession().speak()` 的顺序是：

```text
stopVoice
  -> primeSpeakingEmotionState
  -> voice waiting motion
  -> TTS synthesize
  -> 可选并行 speaking-motion planner
  -> audio.play
  -> 取得 playbackStart
  -> startSpeechMotion
  -> setVoicePlaybackActive(true)
  -> 等待 playback.finished
  -> 清理 speaking / lip sync / motion
```

如果 TTS 没有提供真实时长，runtime-core 会按文本长度估算时长。
这可以作为降级，但不能作为 Sora 追求高质量同步的最终方案。
生产接入应以音频容器或播放器报告的实际时长和播放时钟为准。

需要特别注意当前实现的一个同步缺口：`AudioSink.play()` 返回
`AudioPlayback.durationSec`，但 `createSoullinkSession().speak()` 在调用
`runtime.startSpeechMotion()` 时使用的是此前从 TTS 结果或文本估算得到的
`durationSec`，没有重新采用 `playback.durationSec`。因此不能仅因为
`AudioSink` 有时长字段，就认为当前 runtime-core 已经使用了真实播放器时长。
Sora 接入时应由唯一播放 owner 提供实际播放时钟，或者先修正这一生命周期
契约，再启动与音频绑定的 speech performance。

`createBrowserAudioSink()` 还负责：

- 单一当前 HTMLAudioElement；
- 新片段开始前停止旧片段；
- Blob URL 回收；
- ended/error/stop 都 settle；
- 浏览器不可用时无音频降级。

Sora 不能直接复制这一套成为第二个音频 owner；应把 Sora 的
`AudioPlaybackCoordinator` 作为唯一播放方，将播放开始、结束、取消、
RMS/peak 和 generation 提供给表现适配器。

## 7. 性能和预算证据

当前源码显示，纯 engine 的主要热路径是：

- FACS 层对象合并；
- 小规模固定通道 clamp；
- Profile 参数映射；
- 参数平滑；
- 少量动作候选排序；
- 语音计划的局部采样。

它不在每帧发网络请求，也不依赖数据库、Embedding 或模型推理。
因此接入后新增成本主要是：

1. Shell 的 TypeScript bundle 和模型 Profile；
2. Cubism 参数写入与渲染负载；
3. Profile 校准和回归测试维护；
4. 可选的外部 TTS/Planner 费用，而不是 engine 本身的费用。

SDK 已提供几个可用的性能控制：

- `performanceTier: "low" | "medium" | "high"`；
- `reducedMotion`；
- `gestureLimit`；
- `maxSimultaneousAxes`；
- `maxMotionDensity`；
- `minRestWindowMs`；
- `motionStyle` 的 spontaneity、gestureFrequency、microMotionGain、
  idleActionGain；
- `setIdleEnabled(false)` 和 `setLipSyncEnabled(false)`。

长语音的 speech performance 不是无限动作流，而是有限数量的 beats。
这有利于桌面端预算控制，也避免动作持续累积。

尚未有 Sora 目标硬件上的实际 CPU/GPU/内存数据，因此本报告不宣称具体
毫秒或内存预算。后续应把同一模型、同一窗口、同一帧率下的 engine 开关
对照纳入 Sora 的性能脚本。

## 8. 测试和工程成熟度

源码测试覆盖了以下关键行为：

- Speech performance registry 合法性；
- 短/长语音段的 gesture 数量；
- low-tier / reduced-motion budget；
- 缺少模型通道时的安全降级；
- 最近历史避重复；
- gaze/head 协调；
- speech performance 不抢 `mouthOpen` 和眨眼；
- replace/append/interrupt 生命周期；
- Profile compose 语义；
- 参数变换和范围；
- private emotion parameter；
- measured audio 与 procedural lip-sync fallback；
- MotionStyle 的 seed 可复现性。

仓库还提供不需要 Provider 的本地 smoke test。本轮按锁定的
`package-lock.json` 执行了 `npm ci`，没有配置或调用任何 Provider。
实际验证结果：

- `npm run packages:build`：所有 workspace 包构建通过；
- `npm run packages:typecheck`：所有 workspace 包类型检查通过；
- `npm run packages:test`：8 个包、27 个测试文件、160 个测试通过；
- `node .\test-engine.mjs`：classifier、Profile 能力覆盖和 runtime smoke
  全部通过；
- smoke 输出显示：happy/sad/confused 分类通过，12 个 FACS 通道映射，
  14 个 Live2D 参数被使用，120 帧运行态参数保持有限且变化。

这些结果证明固定提交在当前 Windows 环境下可以完成离线构建、类型检查和
本地行为测试；不证明真实模型资产、真实 Cubism Core、真实 TTS 播放、
真实 Provider、Sora IPC 或干净机器安装已经验收。

项目版本为 `0.2.0-beta.1`。正式接入应固定 commit/lockfile，并把公开 API
与关键行为用 Sora 自己的 contract test 再固定一次，不能把 beta 包的内部
行为当成长期兼容承诺。

## 9. 对 Sora 的接入判断

### 推荐目标

建立一个 Sora-owned 的 `SoullinkPresentationAdapter`，职责是：

1. 接收 Core 的语义 Presentation、情绪强度、VAD/反应意图和状态 revision；
2. 将 Sora 的有限状态映射为 Soullink `EmotionIntent` / VAD；
3. 管理一次反应和一次语音片段的 generation；
4. 只在语音段开始时规划 speech performance；
5. 每帧采样 engine 输出；
6. 把已校验的参数交给 `AvatarRenderer`；
7. 在取消、锁定、隐藏、切换模型时清理 engine 状态。

### 首期不要接入

- `runtime-core` 的 conversation/reflection/proactive；
- `planner-openai`；
- `classifier-embedding`；
- `api-client`；
- Soullink 自己的 TTS/Audio；
- `live2d-pixi` renderer；
- `engine/internal` 深层私有 API；
- 将 `privateEmotionMap` 当成 private inner；
- 将 SDK 的 Reflection thought 发送给 Sora Provider。

### 必须补齐的 Sora 能力

- 版本化的 affect/presentation 快照；
- 真实播放开始/结束/取消和音频时钟；
- 一个跨主窗/浮窗、受 body lease 约束的 AudioPlaybackCoordinator；
- 已有 primary body lease 与音频播放、表现 generation 的联动；
- 逐模型 Profile 和参数 owner 表；
- Cubism 原生 motion 与程序化参数冲突处理；
- hidden/secondary view 的停止渲染；
- 低性能与 reduced-motion 选项；
- 无 TTS、无模型、Profile 失败时的明确降级。

## 10. 研究结论的优先级

当前最值得继续验证的不是“SDK 能不能安装”，而是以下三个问题：

1. **状态一致性**：Soullink 的内部 VAD 投影能否在不成为第二情绪权威的
   前提下长期运行；是否需要增加外部 affect mode。
2. **真实模型效果**：Sora 现有模型的参数覆盖率、私有参数、原生 motion
   和 Profile 校准后，连续表现是否明显优于当前手写 renderer。
3. **真实语音同步**：TTS 真实播放时钟、打断和重连下，speech performance、
   LipSync 和 Core speaking state 能否同代次清理。

在这三个问题得到证据前，不应把 Soullink 接入称为“完美效果已实现”。
但从代码结构看，它足以作为 Sora 身体表现层的候选基础，并且纯本地 engine
符合 Sora 的零 Provider 默认和性能/预算目标。

## 11. Profile 自动生成研究

`Live2DProfileAutoGenerator` 不是简单地扫描参数名后写 JSON，而是一个带
源签名、启发式映射、可选 LLM 修正、参数校验和手工校准回写的流程。

### 11.1 生成与失效

生成器会读取：

- `.model3.json`；
- CDI3 DisplayInfo / `.cdi3.json`；
- expression 文件；
- motion 文件；
- 模型参数及参数组。

它为模型生成 `sourceSignature`。签名包含 model3/CDI3 内容、moc 文件的
尺寸和修改时间、expression 内容，以及 motion 文件的尺寸和修改时间。
已有 Profile 只有在源签名、模型 URL 和 generator revision 都一致时才被
视为 current，否则会重新生成。

这适合 Sora 的模型资源管理：Profile 不应被当作永远有效的静态配置，
而应和模型资源版本绑定。需要注意 motion 当前主要按尺寸/修改时间参与
签名，不是对每个 motion 文件内容做完整 hash；极端情况下内容变化但文件
元数据未变，可能无法触发 stale。

### 11.2 启发式映射优先级

单个 FACS 通道的映射优先级是：

```text
模型声明的标准参数组
  -> 规范 Cubism 参数 ID
  -> CDI 参数名/组名 needle 匹配
  -> unmapped
```

标准表对成对参数采取全量存在策略。例如左右眼、左右眉不是只找到一边
就强行生成不对称映射，而是回退到名称匹配或保持未映射。这是正确的
保守策略，但也意味着自动 Profile 覆盖率不能直接等价于视觉质量。

`provenance` 会记录 `standard-group`、`standard-id`、`name-match`、
`derived` 等来源，`computeAdaptationCoverage()` 输出每个 FACS 通道的
映射状态、置信级别和未使用 CDI 参数。这些信息适合直接成为 Sora 的
模型校准工具输入。

### 11.3 LLM 与手工校准的边界

LLM Profile 只有在显式提供 OpenAI-compatible 配置且目标端允许时才会调用。
即使调用成功，生成器仍会把目标参数限制到真实 CDI 参数 ID，并重新清洗
mode、scale、range、curve 和 privateEmotionMap。

`saveCalibratedProfile()` 的设计更适合生产：

- 只覆盖传入的有效规则；
- 无效参数不会写入 Profile；
- 保留原模型 source signature；
- 重新计算 neutralParams、parameterSmoothing 和 capabilities；
- private emotion 映射不能指向嘴部开合/jaw-open 参数；
- 手工来源被标记为 `provider: "manual"`。

这说明模型调校应是“自动生成 -> 人工确认 -> 固化版本”，而不是每次
启动都让模型临时猜参数。

## 12. Live2D 参数读取与渲染研究

`live2d-pixi` 的参数元数据链路比 Sora 当前硬编码 renderer 更完整：

```text
model3 DisplayInfo
  -> CDI3 parameter name/group
  -> Cubism Core min/max/default/current
  -> Live2DMotionParameterInfo
```

`buildMotionParameters()` 优先读取 Cubism Core 的真实参数范围和默认值，
CDI3 只补充名称和分组；Core API 不完整时再读取内部 raw parameter arrays，
最后才使用按参数名推导的默认范围。

渲染时 `beforeModelUpdate` 先写入最新参数，再记录 native motion/physics
更新后的当前姿态。它还会：

- 关闭 `pixi-live2d-display` 内置 eye blink；
- 用 `suppressParamIds` 暂时跳过被原生 expression/motion 占用的参数；
- 对模型不存在的参数调用 `onMissingParameter` 并跳过；
- 在销毁和重新加载时清空 native animation 状态。

对 Sora 的直接启示是：模型 Profile 的静态 range 和运行时 Cubism Core
的实际 range 应在加载时做一次一致性检查。当前 Sora 的
`CubismAvatarRenderer` 没有这套 CDI/Core 参数目录，也没有同等级的
native parameter suppression，直接叠加 Soullink 参数可能导致动作互相覆盖。

## 13. Idle 与长期陪伴表现

Idle 不是单一循环动画，而是多个低成本控制器叠加：

- Breathing；
- MicroMotion；
- BodySway；
- Gaze；
- Blink；
- IdleBias；
- 低频 IdleActionScheduler。

IdleActionScheduler 默认用约 4.8 到 11.5 秒的间隔选择动作，并维护最近
动作和方向窗口。候选动作会根据模型能力、VAD、性格和当前 focus level
加权选择；用户交互或语音开始时可以 interrupt。

`VADExpressionMapper` 只把连续 VAD 转成较小的 FACS 底色，并额外叠加
emotion archetype 的弱风格；它不是把 VAD 直接放大成夸张表情。这种设计
适合 Sora 的安静陪伴目标：平时有微动，情绪事件才出现更明显的反应。

但是长期陪伴仍需要 Sora 自己决定：

- 用户忙碌时是否降低动作密度；
- 浮窗隐藏时是否停止 update，而不只是跳过绘制；
- Vault locked/private 时是否完全冻结敏感表现；
- 当前 speaking/listening/engaged 状态是否抑制 Idle；
- ambient drift 是否允许产生用户可见的独立“心情变化”。

这些不是单纯 Profile 参数问题，而是 Presence/Embodiment 生命周期问题。

## 14. 本轮新增接入判断

1. **Profile 是最值得复用的资产链路。** Sora 不应继续在
   `CubismAvatarRenderer` 内写死单模型参数；应引入模型资源签名、Core
   参数目录、Profile 版本和 coverage 报告。
2. **动作效果不能只看 FACS 覆盖率。** 还要检查真实模型的 expression/motion、
   参数 owner、范围、中立值和原生 physics 交互。
3. **语音同步不能直接照搬当前 runtime-core。** 必须修正或绕过
   “TTS/文本估算时长与播放器真实时长分离”的路径。
4. **自动 Profile 只能是起点。** Sora 的正式模型包应保存人工校准结果，
   并在模型源签名变化后重新进入校准状态。
5. **最省预算的高质量路线仍是本地 engine + 已有 Cubism renderer。**
   先不引入远程动作模型和第二套 PIXI 渲染器，把预算留给模型校准和真实
   音频体验验证。

## 15. 下一阶段研究

- 建立 Sora 当前模型与 Soullink `ModelProfile` 的字段映射草案；
- 比较 Sora 直接 Cubism renderer 与 `live2d-pixi` 的参数写入时序；
- 设计外部 affect mode 所需的最小 engine API；
- 从 `runtime-core` 测试提取 Sora 播放 owner 的生命周期契约；
- 研究 Soullink package 的 bundle 依赖和 Sora Shell 的引入方式；
- 在不调用 Provider 的前提下做一个最小“Core Presentation -> engine ->
  renderer”离线适配原型。

## 16. 状态机与抢占研究

### 16.1 Soullink 的状态机是表现时序器，不是对话事实机

`CharacterStateMachine` 只保存当前状态和进入时间，`transition()` 接受任意
下一状态，没有状态图校验、事件来源、utterance ID、Core run ID 或取消代次。
真正的阶段逻辑分散在 `SoullinkRuntime.advanceState()`：

```text
triggerIntent
  -> LISTENING (默认约 0.46 秒)
  -> REACTING (reaction/action timeline 完成)
  -> SPEAKING (按 speechDuration 计时)
  -> IDLE
```

这是一个适合驱动演示和本地动作序列的状态机，但它不等同于“麦克风确实在
听”“Core 正在推理”或“播放器确实在播”。例如 `triggerIntent()` 会根据
source text 估算 `speechDuration`；没有 TTS/audio sink 时，runtime 仍可能按
阶段时钟进入 SPEAKING。Sora 不应将 `RuntimeSnapshot.state` 直接映射为
权威 PresenceMode。

Sora 已有的权威事实分别在 Core run/message、Voice 播放器和 Rust
BodySurface lease 中。Soullink 的 state 可以作为动画调度提示，不能覆盖这些事实。

### 16.2 取消时的状态分离

`runtime-core` 有两种单调请求编号：

- `reactionRequestId`：新用户回合、stop/reset 后丢弃迟到的回复/反思结果；
- `voiceRequestId`：新语音、stopVoice 后丢弃迟到 TTS/动作计划结果。

这类 generation fence 值得 Sora 借鉴。它可以在异步请求完成后阻止旧结果
播放或发布，而不必假定 Provider 能取消已发出的 HTTP 请求。

但 runtime-core 的 `stopVoice()` 当前只做：

```text
voiceRequestId++
setVoicePlaybackActive(false)
clearVoiceWaitingMotion()
audio.stop()
clearSpeechMotion()
settle current playback waiter
```

它没有立即把 `CharacterStateMachine` 转成 IDLE/RECOVERING，也没有直接
清除 `SpeechPerformancePlanner` 的 plan。后者属于 engine 的另一个 API，
不是 runtime-core 当前 JEV 参数计划路径。引擎仍依据 `speechDuration` 在后续
tick 中自然结束 SPEAKING 并清理表现。正常播放时长一致可能掩盖这个差异；
用户打断、静音、窗口失去 owner 或播放器提前结束时，状态与音频会暂时分离。

此外，`voiceRequestId` 让迟到 TTS 结果不播放，但 `TtsClient.synthesize()`
没有 AbortSignal/cancellation port，所以它并不证明网络合成请求已停止，
也不能保证取消后不再产生 Provider 用量。

### 16.3 proactive / reflection 不是纯表现信号

`ProactiveController` 会从 idle silence、VAD settled、cooldown 规则生成包含
`suggestedMessage` 和 `systemPrompt` 的事件；`runtime-core` 可继续把它变成
实际 assistant turn 并 TTS 播放。这不只是“偶尔眨眼/抬头”的身体模块。
Sora 的主动候选由 Core 的 Initiative、预算、证据和打扰政策控制，不应移植
Soullink 的 proactive decision 或自然语言模板。

`ReflectionPulseController` 是数秒级的局部 FACS pulse，可作为短时动画概念
研究；它不是有 evidence/source/revision 的 Sora Reflection 对象。不能把 SDK
的 `thought/reason` 当作 Sora 的反思事实，也不能因为本地视觉 pulse 就生成、
保存或外发一条 reflection。

## 17. Sora 当前语音与 Body Lease 对照

本节记录 2026-09-26 当前工作区源码形状。工作区当时存在未提交改动；
下面是代码路径审查，不是 11.7/11.8 验收结论。

### 17.1 已存在的实现

- Core `voice.speak` 目前会返回整段 PCM16 mono Base64、采样率和
  `utterance_id`；它仍是一个完整 WS 请求/响应，不是 PCM frame stream，
  也没有 voice cancel command。
- Shell 新增了 `shell/src/audio/speak.ts`，将 PCM 包装成 WAV 并通过
  `HTMLAudioElement` 播放；`useCompanion.ts` 在 assistant message complete 后
  调 `voice.speak` 再播放。相较历史的“只返回字节数”状态，这是实际接线原型。
- `useBodySurface.ts` 会读取 `primary + epoch`。Rust 的
  `BodySurfaceState` 在一个 mutex 内串行化 switch，先确认目标窗口显示、
  原窗口隐藏，再 commit primary；失败会尝试 rollback，rollback 也失败时
  撤销 lease 并隐藏两个窗口。窗口可见性读回、body-surface 事件和
  `body_status` 轮询用于恢复状态。
- 主窗只有 `active && chat` 时挂载 AvatarStage；浮窗根节点也受 `active`
  控制。因此 renderer 的创建已基本受 primary body lease 约束，不能再把
  “完全没有 body lease”描述为现状。

### 17.2 lease 尚未约束音频

`useCompanion()` 在主窗与浮窗分别创建；两个窗口各有自己的 WebView 模块状态、
`spoken` 集合和 WS 连接。自动播报 watcher 只检查 TTS configured、muted 和
WS authenticated，不检查 `useBodySurface.active` 或 `epoch`。因此两个窗口都
可能对同一 complete assistant message 发 `voice.speak` 并启动各自的
HTMLAudioElement。Rust primary lease 当前保护窗口和 AvatarStage，没有保护
播放器。此项是基于独立 WebView 与 watcher 调用路径的源码风险，应以双窗
自动化场景复现，不把 UI lease 当成音频单例的证据。

`sendChat()`、mute 和 unmount 会调用本窗口的 `stopSpeaking()`，但这个函数
只 pause 当前 element 并清空模块变量：

- 没有 generation/token 使尚未完成的 `voice.speak` 请求失效；
- `speakReply()` await 返回后不再检查 muted、body lease epoch、新用户回合或
  disposal 状态，旧 TTS 响应可能在这些状态变化后启动播放；
- 主窗的 stop 无法直接停止另一个 WebView 的 audio element；
- 显式 pause 路径没有调用播放完成/error 的 cleanup closure，因此 Blob URL
  的 revoke 不受保证；
- 只有 ended/error/play reject 路径明确 revoke Blob URL。

所以当前音频路径已经能“生成并播放一段语音”，但还没有证明“全应用单一
播放 owner、异步 TTS 迟到丢弃、窗口迁移不双播、静音后不复播”。

### 17.3 声音尚未驱动身体

当前 `playPcmAudio()` 没有暴露 `AudioContext`/RMS/peak、真实 `currentTime`、
duration、ended callback 或 playback generation；`useCompanion` 播放期间也没有
提交 `presentation.lip_sync` 或 speaking lifecycle。Core 返回的 `voice.state`
只是 synthesis result，不是 playback state。因此当前语音和 Live2D 仍是并列
功能，没有形成同一个 turn 的身体/声音闭环。

Core 合成 PCM 的实际时长理论上可由字节长度、采样率、声道数、sample format
推导；目前 response 给出 encoding/sample_rate，但没有显式 duration。
由 WAV/audio element 读取 duration 也可作校验。LipSync 的振幅则需要实际
播放 PCM 的 RMS/peak 或 WebAudio analyser，不能只用总字节数。

## 18. 对接入的复用分类

| 内容 | 分类 | 接入判断 |
|---|---|---|
| `SpeechPerformancePlanner` + `sampleSpeechPerformance` | 可直接复用 | 每个 Sora utterance 规划一次、用播放器单调时钟采样；绑定当前 body epoch 与 audio generation |
| FACS 层混合、动作避重、Profile coverage | 可借鉴/适配 | 保留概念和测试；具体参数 ownership 由 Sora profile + Cubism adapter 确定 |
| `ModelProfile`/Profile generator | 可离线复用思路 | 固定模型资源签名；自动结果经人工校准，不在运行时调 LLM |
| `SoullinkRuntime` full state/VAD | 需要改造 | 没有精确外部 affect snapshot API，内部 fixed phase 和 ambient VAD 不应成为 Sora 权威 |
| `runtime-core` voice lifecycle | 仅借鉴 generation fence | Sora 继续用 Core `voice.speak`/Shell 唯一 coordinator；补全取消代次、实际时钟和播放 ack |
| `runtime-core` conversation/classifier | 不复用 | 会和 Sora Core 的对话、上下文、取消及事实提交重复 |
| Soullink proactive/reflection | 不复用为领域能力 | Initiative/Reflection 必须归 Sora Core，evidence/budget/policy 不由表现 SDK 拥有 |
| `live2d-pixi` renderer | 首期不复用 | Sora 已有官方 Cubism adapter；先补 profile 和参数 suppression，避免引进第二渲染栈 |

## 19. 接入顺序修订

1. **先把 Sora playback owner 做成应用级唯一所有者。** `primary + epoch` 改变、
   新用户回合、mute、Vault lock、Core restart 或 surface unmount 均递增
   playback generation；TTS 返回后和每次播报前核对 generation、utterance ID、
   mute 和当前 owner。inactive WebView 不请求 TTS。显式 stop 必须执行统一
   cleanup 并撤销 object URL。
2. **给播放路径一个生命周期端口。** 最少报告
   `utterance_id / generation / started_at / current_time / duration / ended /
   cancelled / RMS / peak`。Core synthesis request 和 Shell playback 分开取消；
   TTS 若不能中断 provider 请求，标注“停止播放但合成仍在途”，不要把
   generation fence 宣称为 provider cancellation。
3. **将同一个播放生命周期投影到 AvatarRenderer。** 播放开始设 speaking 与
   lip-sync active；实时 RMS 驱动 mouthOpen；播放 ended/error/cancel 和 lease
   变化必须在同一 generation 清掉 mouth、speech plan、wait pose，并进入恢复/
   ambient Presentation。
4. **再接 Soullink speech performance。** 使用实际播放时钟而非文字估时；
   planner 延迟返回时检查 generation 和 body epoch，旧计划无效。Speech plan
   只拥有经过 Profile 校验的 head/body/gaze/expression accent，不写 mouthOpen。
5. **最后才验证完整连续表现。** 再引入 Idle/VAD-affect projection；先确定 Core
   是否提供外部 affect 模式以及环境 drift 能否关闭。若需要私有 fork 才能守住
   这个边界，应把 fork/upstream 维护成本与 speech-only fallback 重新比较。

这一顺序将“先能播放”与“声音、动作、状态一致”区分开。当前 Sora 代码已有
前者的本地原型；跨窗唯一播放、打断 generation、RMS 口型和真实生命周期仍
需要端到端接通与验收。

## 20. 2026-09-27 复核：接入点核对与落地草案

本轮对壳源码逐文件核对（cubismRenderer.ts、useCompanion.ts、speak.ts、
AvatarStage.vue、avatar/types.ts），并确认本地 SDK 仓库 HEAD 仍为研究锁定
的 `02cd75a`。第 17/19 节的判断与当前代码一致，无过时结论。以下为据此
可执行的接入草案。

### 20.1 引入方式（工程事实）

- `@soullink-emotion/engine` dist 约 248KB、**零运行时依赖**、`sideEffects: false`、
  纯 ESM（tsup 产物 index.js + chunk），Apache-2.0。只接 engine 时 shell 的
  `dependencies` 只增这一个包，不拖入 pixi/runtime-core/api-client。
- 但 SDK 根是 `private: true` 的 npm workspace，未发布到 registry。可选：
  a) `npm pack` 出 tarball 后 `pnpm file:` 引用（固定 lockfile 可复核）；
  b) 直接 vendoring `packages/engine/dist` 到 `shell/vendor/soullink-engine/`
     （与现有 `vendor/cubism` 同模式，无需 npm registry）。
  首期推荐 b：与 Cubism vendor 的先例一致，规避 beta 版本漂移；上游更新时
  整目录替换并跑 contract test。研究文档第 8 节“固定 commit/lockfile”要求
  两种方式都满足。
- engine 是纯 TS/浏览器计算，不需要 Cubism Core；与 Sora 的
  `vendor/cubism`（官方 SDK）无冲突。`live2d-pixi` 不引入。

### 20.2 接线图（对应现有代码位）

```text
useCompanion.ts (presentation ref)
  -> AvatarStage.vue (watch state)
    -> CubismAvatarRenderer.apply(PresentationState)     ← 现有 6 情绪/4 表情/4 动作
       [新增] SoullinkPresentationAdapter（实现 AvatarRenderer 端口，
              内部持有 SoullinkRuntime 或仅 SpeechPerformancePlanner）
         -> engine 每帧 FACS/参数
         -> ProfileAdapter -> 写入 CompanionModel 参数
```

关键改动点（按第 19 节顺序映射到文件）：

| 步骤 | 文件 | 改动 |
|---|---|---|
| 1. 唯一播放 owner | `shell/src/audio/speak.ts` + `useCompanion.ts` | playPcmAudio/appendUtterance 返回句柄（currentTime/duration/ended/RMS via WebAudio analyser）；playback generation 随 body lease epoch、mute、新回合递增；speakUtteranceQueue 检查 token 后再核对 lease epoch（第 17.2 节双窗双播风险） |
| 2. 播放→身体投影 | `cubismRenderer.ts` | apply() 时把 lip_sync.active + 实时 RMS 写 mouthOpen（现已有 lip 字段，缺实时 RMS 与 ended 清理） |
| 3. speech performance | 新文件 `shell/src/avatar/soullinkAdapter.ts` | 每段音频开始时 planSpeechPerformance(语义 cue + 时长)，播放期间 sample；输出经 Profile 校验后只写 head/body/gaze/expression accent，**不写 mouthOpen/眨眼** |
| 4. 连续表现（后期） | 同上 | EmotionStateController 以“事件投影”模式接 Core PresentationState.emotion；VAD 标注为非持久表现缓存 |

### 20.3 Profile 缺口（首期必须人工补）

当前 `dujiaoshou_4` 模型没有 ModelProfile。首期最小路径：

1. 用 SDK 的 `profile-generator`（node 脚本离线跑，不进壳）生成初版
   `dujiaoshou_4.profile.json`，人工核对 `computeAdaptationCoverage()` 的
   unmapped 通道；
2. Profile 放 `public/live2d/dujiaoshou_4/` 与模型同目录；
3. Sora 侧 contract test 固定：profile schema 版本、12 个 FACS 通道映射数、
   mouthOpen 不在 speech performance 输出里（复用上游同语义测试）。

### 20.4 与路线图的关系

- 本工作落在 **11.8（实际形象、窗口迁移与安静共处）**：其验收条款“绑定
  倾听/思考/说话、表情、动作与口型”正是 speech performance + lip sync 的
  范围；11.8 当前增量明确“真实资产口型……仍开放”。
- 第 19 节步骤 1-2 同时是 **11.7 验收**（“迟到音频不复播”“不出现第二音频
  owner”）的必要条件——双窗 lease 不约束音频的风险已在 17.2 节确认。
- engine 引入本身不满足任何验收，先行条件是播放 owner 生命周期，否则
  speech performance 挂在错误的时钟上。

### 20.5 建议切片顺序

1. **P0（先于 SDK）**：`speak.ts` 返回播放生命周期 + generation fence；
   lease epoch/mute/新回合联动；迟到 TTS 丢弃已有 queueToken，补 lease 检查。
   这步零 SDK 依赖，直接服务 11.7/11.8 验收。
2. **P1**：vendoring engine dist + 最小 contract test（第 8 节清单里挑
   speech performance 边界三条固定住）；生成并人工校准独角兽模型 Profile。
3. **P2**：`SoullinkPresentationAdapter` 仅接 `SpeechPerformancePlanner`，
   用 P0 的真实播放时钟采样；CubismRenderer 加参数 owner 表（mouth/眨眼/
   呼吸归 Sora 手写逻辑，head/body/gaze accent 归 engine）。
4. **P3**：事件投影模式接 EmotionStateController（Idle/gesture/micro motion），
   评估 ambient drift 是否可关；若需 fork engine 才能守状态所有权边界，
   按 19.5 重新比较 fork 成本与 speech-only 路线。

每步在 `docs/compose/spec/` 开新切片记录 Verification，按完成定义写明
未覆盖项（真实多窗实测、干净机、Provider 音频）。
