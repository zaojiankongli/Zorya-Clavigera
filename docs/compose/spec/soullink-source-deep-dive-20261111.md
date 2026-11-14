# Soullink Emotion SDK 深度源码解析

文件位置：`C:/Users/饶策/Desktop/me/soullink-emotion-sdk/packages/engine/src`。
对应版本：`0.2.0-beta.1`，Git 提交为 `02cd75ac`。

本文直接剖析 `@soullink-emotion/engine` 的底层数学模型、帧循环管道与状态混合算法，作为将自研动作与连续情绪接入 Sora 运行时的代码级依据。

---

## 1. 目录结构与底层职责划分

`packages/engine/src` 内部包含 11 个功能目录，彼此通过单一职责的数学与时序控制器构建：

| 目录 | 文件数 | 核心职责 | 核心类与函数 |
| :--- | :--- | :--- | :--- |
| `runtime/` | 2 | 引擎主循环总控、动作风格参数声明 | `SoullinkRuntime`、`MotionStyle` |
| `emotion/` | 9 | VAD 连续情绪向量演化、预设检索、情绪到 FACS 映射 | `EmotionStateController`、`VADExpressionMapper`、`VADGestureController` |
| `facs/` | 6 | 24 通道 FACS 状态、32 通道 ActionUnit 状态声明与线性运算 | `FACSUtils`（`addFACS`、`clampFACSState`、`lerp`） |
| `expression/` | 5 | 离散表情原型、时序关键帧生成、ActionUnit 几何求解器 | `RuntimeExpressionGenerator`、`ActionUnitSolver` |
| `idle/` | 8 | 呼吸、眨眼、视线游移、身体微动、低频离散待机动作调度 | `IdleEngine`、`IdleActionScheduler`、`BreathingController` |
| `speech/` | 5 | 语音动作规划、音量口型平滑、音量重音计算、等待语音姿态 | `SpeechPerformancePlanner`、`LipSyncController`、`VoiceWaitingMotionController` |
| `mixer/` | 3 | 多层表情混合策略、最终参数逐帧平滑阻尼滤波 | `MotionMixer`、`LayeredParameterMixer`、`PriorityRules` |
| `profile/` | 10 | 模型参数规则映射、模型能力自动探测、模型动作降级计算 | `ModelProfileAdapter`、`ParameterTransform`、`FallbackStrategy` |
| `reaction/` | 7 | 消息即时分类、回复参数动作编排、情绪恢复控制器 | `MessageReactionClassifier`、`ReactionSequencer`、`ParameterPlanSequencer` |
| `state/` | 2 | 角色顶层生命周期有限状态机（IDLE、LISTENING、THINKING、SPEAKING） | `CharacterStateMachine` |
| `utils/` | 6 | 确定性随机数发生器、缓动函数、数值平滑阻尼公式 | `seededRandom`、`smoothDamp`、`clamp` |

---

## 2. 逐帧执行管道：`SoullinkRuntime.update()` 完整时序

引擎的核心驱动入口是 `SoullinkRuntime.update(timeSeconds, deltaSeconds)`（位于 `runtime/SoullinkRuntime.ts:502`）。整个更新流程在单个 JavaScript 线程内同步完成，严格按以下 12 个顺序步骤执行：

```mermaid
flowchart TD
    A[时间步推进 advanceState] --> B[VAD 状态演化 EmotionStateController.update]
    B --> C[情绪基础层生成 VADExpressionMapper.toFACS]
    C --> D[待机层合成 IdleEngine + IdleActionScheduler]
    D --> E[反应与反思层收集 ReactionSequencer + Reflection]
    E --> F[口型层计算 LipSyncController.update]
    F --> G[语音动作采样 SpeechPerformancePlanner]
    G --> H[FACS 多层混合 MotionMixer.mix]
    H --> I[口型门禁过滤 applyLipSyncMouthGate]
    I --> J[Profile 规则映射 ModelProfileAdapter.apply]
    J --> K[私有参数与外部 Overlay 叠加]
    K --> L[逐帧平滑滤波 LayeredParameterMixer.smooth]
    L --> M[构建输出快照 RuntimeSnapshot]
```

### 步骤 1：状态机推进（`advanceState`）
读取 `this.stateMachine.current`。当处于 `LISTENING`、`THINKING`、`SPEAKING` 时，`focusLevel` 设为 `1`；当处于 `IDLE` 或 `RECOVERING` 时，`focusLevel` 设为 `0`。这个参数将用于约束后续视线游移与身体晃动的幅度。

### 步骤 2：连续 VAD 演化
调用 `EmotionStateController.update(deltaSeconds)`。通过指数逼近朝向目标值移动，同时根据衰减率向基准值平息。

### 步骤 3：VAD 映射为基础 FACS 表情
调用 `VADExpressionMapper.toFACS(this.currentVAD.current, weight, options)`。基于当前 VAD 坐标三轴数值，通过预设计算公式得出 24 维 FACS 的初始数值。

### 步骤 4：待机动作组合（`idleLayer`）
待机层由 4 个独立的子系统相加构成：
1. `idleBaseLayer`：`IdleEngine` 产出的周期性呼吸正弦波、随机视线坐标、基础微动。
2. `vadMicroLayer`：`VADMicroMotionController` 计算的由 Arousal 和 Dominance 驱动的高频细小颤动。
3. `idleActionLayer`：`IdleActionScheduler` 触发的低频离散动作（如轻轻点头、侧头）。
4. `vadGestureLayer`：`VADGestureController` 在 VAD 大幅度变化时计算的过渡手势。
四者通过 `addFACS` 顺序累加。

### 步骤 5：即时反应、反思与等待语音姿态
1. `reactionLayer`：从 `ReactionSequencer` 获取当前时间点的表情关键帧。
2. `reflectionLayer`：待机时偶发的心思脉冲表情。
3. `voiceWaitingLayer`：TTS 合成等待期间的角色轻微倾斜动作。
三者通过 `addFACS` 组合成即时表现集合。

### 步骤 6：音量口型计算（`speechLayer`）
调用 `LipSyncController.update(timeSeconds, options)`。若注入了音频电平（RMS 与 Peak），走双指数平滑通道（Attack 与 Release）；若未提供音频采样，走正弦双频合成通道。

### 步骤 7：语音动作规划采样（`speechPerformance`）
若当前有处于播放阶段的 `SpeechPerformancePlan`，调用 `sampleSpeechPerformance(plan, elapsedMs)`，得到该时刻的 `speechGesture`（头部与身体通道）和 `expressionAccent`（表情增强）。

### 步骤 8：FACS 多层混合策略（`MotionMixer.mix`）
调用 `MotionMixer.mix()`，依据各通道的优先级矩阵对 `idle`、`emotion`、`reaction`、`speech`、`speechPerformance`、`manual` 六个层级进行合并。

### 步骤 9：口型强门禁隔离（`applyLipSyncMouthGate`）
这是整个引擎最关键的安全过滤：
```ts
private applyLipSyncMouthGate(facs: FACSLikeState, speechLayer: PartialFACSLikeState): FACSLikeState {
  return {
    ...facs,
    mouthOpen: this.voicePlaybackActive && this.lipSyncEnabled ? speechLayer.mouthOpen ?? 0 : 0
  };
}
```
无论前面的 `emotion` 或 `reaction` 是否计算了 `mouthOpen`，最终的 `mouthOpen` 只能来自 `speechLayer`。只要没有在播放声音，`mouthOpen` 被强制清零。

### 步骤 10：ActionUnit 投影
通过 `ActionUnitSolver.project()`，将 24 维 FACS 线性组合映射为 32 维的解剖学 ActionUnit 状态，供高级动作捕捉或诊断观察。

### 步骤 11：模型参数映射（`ModelProfileAdapter.apply`）
调用 `ModelProfileAdapter.apply(this.currentFACS, this.customChannels)`。根据模型的 `soullink.profile.json`，将标准 FACS 转换为具体 Live2D 模型的真实参数 ID。在此处乘以全局 `parameterGain`。随后叠加私有 VAD 参数与外部覆盖计划（如 JEV 动作）。

### 步骤 12：逐帧平滑阻尼（`LayeredParameterMixer.smooth`）
调用 `paramSmoother.smooth(targetParams, deltaSeconds, smoothingConfig)`。使用各参数独立的阻尼系数（`speed`）进行滤波，消除抽动，生成最终送入 Live2D 渲染器的 `live2dParams`。

---

## 3. 情绪状态机与连续数学原理

### 3.1 VAD 三维状态演化方程
在 `EmotionStateController.ts` 中，情绪不是离散的标签切换，而是三维空间中的向量运动：
* `valence`（愉悦度）：范围 `[-1, 1]`。
* `arousal`（唤醒度）：范围 `[-1, 1]`。
* `dominance`（支配度）：范围 `[-1, 1]`。

每一帧的数值计算由两个并行的微分方程驱动：
1. **向目标逼近（Approach）**：
   $$	ext{approachFactor} = 1 - e^{-Delta t 	imes 	ext{targetApproachRate}}$$
   $$	ext{current} = 	ext{lerp}(	ext{current}, 	ext{target} + 	ext{ambientDrift}, 	ext{approachFactor})$$
   默认 `targetApproachRate = 1.35`。

2. **向基线平息（Decay）**：
   只有当保持时间 `holdRemainingSeconds <= 0` 时才启动平息：
   $$	ext{decayFactor} = 1 - e^{-Delta t 	imes 	ext{decayRate}}$$
   $$	ext{target} = 	ext{lerp}(	ext{target}, 	ext{baseline}, 	ext{decayFactor})$$
   默认 `decayRate = 0.018`。一次强烈刺激（如 `intensity = 1.0`）会使保持时间延长 `18` 秒，随后以指数规律平缓回到基线。

3. **环境游移（Ambient Drift）**：
   内部有一个低频随机目标发生器，在没有外界输入时，使情绪微弱浮动。
   **Sora 的工程处理**：Sora 在创建适配器时显式传入 `ambientDriftStrength: 0`。因为在 `updateAmbientDrift` 中：
   ```ts
   if (this.ambientDriftStrength <= 0) return;
   ```
   只要强度小于等于零，整个游移计算立即短路，保证角色的主观情绪完全由 Sora Core 控制，引擎不会私自产生可见的情绪漂移。

### 3.2 距离计算与主导情绪判定
在 `weightedVADDistance` 中，三轴的距离计算并非标准欧氏距离，而是加入了加权因子：
$$	ext{dist} = 1.08 	imes (Delta V)^2 + 0.88 	imes (Delta A)^2 + 1.28 	imes (Delta D)^2$$
支配度（Dominance）的权重最高（1.28），因为支配度的改变最直接决定了眉弓和视线是自信还是畏缩。

---

## 4. 动作分层与混合矩阵（`MotionMixer`）

位于 `mixer/MotionMixer.ts`。当多个图层对同一个 FACS 通道输出数值时，引擎依据通道属性执行分类混合：

```ts
// PriorityRules.ts 声明的分类
export const additiveFACSKeys = new Set([
  "headX", "headY", "headZ",
  "bodyX", "bodyY", "bodyZ",
  "gazeX", "gazeY"
]);

export const maxFACSKeys = new Set([
  "eyeSmile", "mouthSmile", "mouthFrown",
  "blush", "tear", "sweat"
]);
```

1. **累加通道（Additive Channels）**：
   包含所有的位移与旋转通道（头部三轴、身体三轴、视线两轴）。
   混合逻辑：`result[key] += value`。
   例如：Idle 层的微弱呼吸引起 `headY = 0.02`，说话手势产生 `headY = 0.15`，两者直接累加为 `0.17`，使手势动作叠加在呼吸动作之上。

2. **极值竞争通道（Max Channels）**：
   包含情绪类表情通道（微笑、皱眉、脸红、眼泪、出汗）。
   混合逻辑：`result[key] = Math.max(result[key], value)`。
   例如：情绪底色要求微笑 `0.2`，而即时反应要求大笑 `0.6`，取极值 `0.6`，避免表情被无限加深而导致变形。

3. **覆盖通道（Override Channels）**：
   如 `manual` 手动调试层，直接执行 `result[key] = value`，覆盖所有计算结果。

4. **语音动作排除名单**：
   在 `mode === "speechPerformance"` 分支中，引擎明确写道：
   ```ts
   if (key === "mouthOpen" || key === "eyeOpen" || key === "eyeBlinkL" || key === "eyeBlinkR") continue;
   ```
   说话动作规划器绝对不允许干预嘴部开合与眨眼通道。

---

## 5. 语音动作规划器（`SpeechPerformancePlanner`）底层时序

位于 `speech/SpeechPerformancePlanner.ts`。它的职责是为一段给定时长的台词，自动生成连贯的头部动作、身体前倾与视线配合。

### 5.1 动作预算控制（`motionBudget`）
为避免角色说话时像机械人一样频繁大幅度晃动，规划器通过两道刚性约束限制动作生成：
1. **动作密度上限（`maxMotionDensity`，默认 0.58）**：
   如果台词时长为 `4000ms`，动作总时间不得超过 `4000 * 0.58 = 2320ms`。
2. **最小静止间隙（`minRestWindowMs`，默认 180ms）**：
   前一个动作结束与后一个动作开始之间，必须留出至少 180 毫秒的平稳停顿。
3. **姿态余量自适应衰减**：
   当角色当前身体已经向右倾斜时，下一个手势如果继续向右，其幅度会自动按余量进行衰减计算：
   ```ts
   const postureHeadroom = posture * Math.sign(contribution * lateral) > 0 
     ? 1 - Math.abs(posture) * 0.72 
     : 1;
   ```
   这保证了动作永远不会把模型参数推到边界极端位置导致画面卡滞。

### 5.2 视线与头部协同（`coordinateGazeAndHead`）
在 `SpeechPerformancePlanner.ts:679` 中，视线和头部的协同包含三种模式：
* `follow`：视线先动，头部在 `80ms ~ 180ms` 后跟随转向同一方向（人类最自然的看人习惯）。
* `noFollow`：只动视线，头不动。
* `reverseFollow`：视线朝向一方，头部由于羞怯或思考微微转向另一方。
模式选择依据历史记录加权惩罚，避免连续两句话采用相同的动作模式。

---

## 6. 模型适配层与参数变换算法（`ModelProfileAdapter`）

位于 `profile/ModelProfileAdapter.ts`。当混合完成的 FACS（标准 24 维）准备输出为 Live2D 参数时，由本模块应用具体模型的规则。

### 6.1 变换管道（v2 规范）
在 `applyV2` 中，参数的处理分为两趟（Two-Pass）执行：
1. **第一趟：收集并执行基础赋值（非 add/subtract）**：
   先处理所有 `mode: "set"` 规则。此时将计算值钳制在规则声明的 `[min, max]` 范围内并赋值给目标参数。
2. **第二趟：执行累加与相减（add/subtract）**：
   再处理 `mode: "add"` 与 `mode: "subtract"`。
   取目标参数已有数值，叠加变换后的数值，再次进行钳制。

### 6.2 变换公式（`transformRuleValue`）
位于 `profile/ParameterTransform.ts`：
* `mode: "set"` 或 `"add"`：
  $$	ext{mapped} = 	ext{clamp}(	ext{value} 	imes 	ext{scale}, 	ext{min}, 	ext{max}) + 	ext{offset}$$
* `mode: "subtract"`：
  $$	ext{mapped} = -	ext{clamp}(	ext{value} 	imes 	ext{scale}, 	ext{min}, 	ext{max}) + 	ext{offset}$$
* `mode: "inverse"`：
  $$	ext{mapped} = 1 - 	ext{clamp}(	ext{value} 	imes 	ext{scale}, 	ext{min}, 	ext{max}) + 	ext{offset}$$

注意：**必须先钳制幅值再取符号**。若先取负号再按 `[0, 1]` 钳制，负值会被直接截断为 `0`，导致所有相减规则失效。

---

## 7. 逐帧平滑滤波（`LayeredParameterMixer`）

位于 `mixer/LayeredParameterMixer.ts`。从规则计算出来的参数是阶跃或线性的，若直接传入渲染器，模型会出现颤抖。

滤波函数采用物理临界阻尼平滑算法：
```ts
// utils/smoothing.ts
export function smoothingFactor(speed: number, deltaSeconds: number): number {
  return 1 - Math.exp(-speed * deltaSeconds);
}

export function smoothDamp(current: number, target: number, factor: number): number {
  return current + (target - current) * factor;
}
```
在 `profile.parameterSmoothing` 中，每个参数可以指定独立的 `speed`：
* 头部旋转（`ParamAngleX/Y/Z`）：通常 `speed = 8 ~ 10`，表现出骨骼的惯性。
* 眼睛张开与视线（`ParamEyeLOpen`、`ParamEyeBallX`）：通常 `speed = 20 ~ 25`，表现出肌肉的高速响应。
* 身体摆动（`ParamBodyAngleX`）：通常 `speed = 6`，动作最为稳重。

---

## 8. Sora 工程接入的四个关键切入点

在将这套系统引入 Sora 桌面端时，不需要照搬上游的 `runtime-core`，直接利用这套底层算法即可实现更精细的控制：

1. **情绪投射通道**：
   在 `shell/src/avatar/soullinkIdleAdapter.ts` 中，利用 `EmotionStateController` 计算情绪平息。Sora Core 只需要在发生明确对话事件时发送事件，渲染层以此推进 VAD。
2. **动作租借机制（Motion Lease）**：
   当角色播放模型自带的 `.motion3.json`（如特定挥手动作）时，利用 `motionLease.ts` 从动作曲线提取被占用的参数集合，在播放期间暂停对应通道的程序化叠加，播放完毕后平滑恢复。
3. **安全隔离屏障**：
   坚守 `speechOwnership.ts` 中的所有权划分。无论引入引擎的何种算法，嘴部开合（`ParamMouthOpenY`）、眨眼（`ParamEyeLOpen/R`）和呼吸（`ParamBreath`）必须由本地最高优先级逻辑独占。
4. **外部动作计划扩展（JEV 动作接入点）**：
   若后续接入外部大模型生成的说话关键帧，接入点应位于 `SoullinkRuntime.update` 的步骤 11。将计划作为 overlay 覆盖对应的具体 Cubism ID，再统一经过步骤 12 的 `paramSmoother`，即可在完全保留呼吸与情绪底色的同时呈现独特的特定动作。
