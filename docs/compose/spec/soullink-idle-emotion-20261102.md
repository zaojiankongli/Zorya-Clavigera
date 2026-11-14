# SoulLink 情绪事件投影与 Idle 生命感（P3）— 2026-11-02

研究来源：`docs/compose/spec/soullink-emotion-engine-research-20260926.md` §1、§13、
§19.5、§20.5。前置切片：`soullink-engine-vendoring-20261102.md`（P1）、
`soullink-speech-performance-20261102.md`（P2）。

本切片让安静时的角色有低频 idle 动作（点头、侧视、重心移动等），并让 Core 的
语义情绪事件在面容上留下短时投影。Core 的 `PresentationState.emotion` 是唯一
权威：engine 的 ambient drift 关闭（`ambientDriftStrength: 0`），VAD 只随 Core
事件移动，engine 不自己产生用户可见的心情变化，因此无需 fork engine。

## 范围

- `shell/src/avatar/soullinkIdleAdapter.ts`（新增）：`SoullinkIdleAdapter`。
  `EmotionStateController`（drift 关闭）+ `IdleActionScheduler`（默认间隔
  4.8–11.5 s，seed 固定）+ `VADExpressionMapper`。`setEmotion` 接收 Core 情绪
  变化事件（同一情绪不重复触发）；`setSpeaking` 说话退让；`sample(dt)` 输出
  Cubism 参数增量。模块零浏览器依赖，node type stripping 可直接运行。
- `shell/src/avatar/cubismRenderer.ts`：`CompanionModel.idleProjection` 增量层
  （update 内叠加在 drag/mood 之后）；`setIdleProjection()` 唯一入口，写入
  所有权参数就地抛出；`canvas[data-idle]` liveness hook 只在状态切换时写 DOM。
- `shell/src/components/AvatarStage.vue`：mount 时加载适配器并以当前情绪初始化；
  `watch(props.state?.emotion)` 转发事件；idle 帧循环与渲染帧循环同源的 dt 上限
  （0.1 s，后台标签页恢复不一次性推进几分钟）；说话分支停 idle 循环、
  `setSpeaking(true)`，队列排空后 `setSpeaking(false)` 并恢复调度；
  `visible=false` 与 unmount 停止循环并归还投影。
- `shell/e2e/soullink-idle-adapter.test.mjs`（新增）：node 行为检查，真实 engine
  与真实 dujiaoshou_4 profile。
- `tests/test_soullink_idle_adapter.py`（新增）：派生 node 运行的 pytest 门禁
  （marker 自证，模式同 P2）。
- `shell/e2e/appearance.e2e.mjs`：新增一条真实浏览器旅程步骤（idle 生命感 +
  说话退让 + 排空恢复）。

## 情绪事件语义

- 非 neutral 事件：`emotion.nudge({emotion, intensity: 0.6})`，engine 把 VAD
  target 朝 preset 移动 62.8% 并 hold；投影幅度由 preset 与强度决定，同输入确定。
- neutral 事件：`emotion.blendTo(neutralVAD, 1)`，target 立即归零，current 以
  approach rate 1.35 逼近基线（约 2–3 s 面容安静）。nudge 只走 62.8% 且重新
  延长 hold（6 + 0.6×18 = 16.8 s），hold 结束后 decay rate 0.018 的时间常数
  约 55 s——Core 宣布安静后面容会继续保持情绪几十秒，与「短时、非持久的身体
  投影」相矛盾，因此 neutral 走 blendTo。
- 投影是相对安静面容的变化量：`VADExpressionMapper` 输出减去 neutral VAD 的
  mapper 输出作为参考，Core neutral 时投影精确归零。

## 参数所有权

与 P2 同一张表（见 `soullink-speech-performance-20261102.md`）：idle/情绪增量只
投影到 profile 映射目标中不属于 `SORA_OWNED_SPEECH_PARAMS` 的通道；本模型的
eyeBlinkL/R 复用 `ParamEyeLOpen/ROpen`，这些通道整体不投影，眨眼与 breath 仍归
Sora 手写逻辑。边界由三层保证：适配器对不在 FACS 词表的键就地抛出；
`applyProfileRule` 跳过所有权目标；渲染器 `setIdleProjection` 对所有权参数键
就地抛出。说话期间 speech projection 优先，idle 退让（suppressed、输出归零）。

## Verification（真实跑过的命令与读数）

- `cd shell && node e2e/soullink-idle-adapter.test.mjs` → `SOULLINK_IDLE_ADAPTER_OK`。
  覆盖：drift 关闭（200 s 无事件 VAD 保持 neutral）、idle 动作通道边界与多样性
  （head/body 移动、≥2 种动作）、happy 抬 `ParamMouthForm`/`ParamEyeLSmile`、
  sad 压 `ParamMouthForm`、neutral 事件后投影收敛、说话退让与恢复、同 seed
  同输入逐步确定。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_soullink_idle_adapter.py`
  → 通过（派生 node，marker 自证）。
- `cd core && uv run python scripts/e2e_appearance.py` → 20 步全 PASS，含新增
  `idle life: scheduler reaches the renderer, yields to speech, resumes after drain`
  （真实 Core + 真实 WS + 真实浏览器；16 s 观察窗内 `canvas[data-idle]` 出现
  active；2 s 真实播放期间 idle 投影归零；排空后调度恢复；AvatarStage 的情绪
  转发与说话退让接线以 served source 固定住，同 E8 先例）。

## 诚实清单（未做项）

- 情绪投影的像素级断言未做（GPU 方差，E8 先例）；行为断言在参数增量层。
- idle 动作的 `focusLevel` 固定 0（不猜测用户注意力）；手动在场状态接入是
  backlog 的独立候选项。
- 干净机与签名未做。