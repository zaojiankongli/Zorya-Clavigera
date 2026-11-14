# SoulLink 说话身体表现投影（P2）— 2026-11-02

研究来源：`docs/compose/spec/soullink-emotion-engine-research-20260926.md` §17、§19、§20.5。
前置切片：`soullink-engine-vendoring-20261102.md`（P1：vendoring + profile + contract test）。

本切片让 Live2D 角色说话时头/身体/视线/表情重音跟随真实语音播放：说话开始
时用语义 emotion 与真实音频时长规划一次 `planSpeechPerformance`，播放期间按
真实播放时钟 `sampleSpeechPerformance`，输出经 profile 映射成 Cubism 参数增量，
叠加在既有 drag/mood 写入之上；停止说话即归还全部参数。

## 范围

- `shell/src/audio/speak.ts`：只读播放进度访问器 `getPlaybackProgress()` 与
  `getPlaybackGeneration()`；`stopSpeaking()` 递增 generation 并先暂停元素再执行
  pending cleanup；`appendUtterance`/`appendEncodedUtterance` 在 attach/play 的
  await 之后核对 generation，迟到的段作废。既有 lip envelope 与
  `onSpeakingChange` 语义不变，播放队列未重写。
- `shell/src/avatar/speechOwnership.ts`（新增）：零依赖的所有权参数集合
  `SORA_OWNED_SPEECH_PARAMS`，渲染器与适配器共同引用。
- `shell/src/avatar/soullinkAdapter.ts`（新增）：`SoullinkSpeechAdapter`，
  相对路径 import vendored engine（`../../vendor/soullink-engine/dist/index.js`），
  `loadModelProfile` 加载 `public/live2d/dujiaoshou_4/dujiaoshou_4.profile.json`，
  `begin/emotion + durationMs` 规划、`sample(elapsedMs)` 输出参数增量、`end()` 归零。
  模块零浏览器依赖，node type stripping 可直接运行。
- `shell/src/avatar/cubismRenderer.ts`：`CompanionModel.speechProjection` 增量层
  （update 内叠加在 drag/mood 之后、physics 之前）；`setSpeechProjection()` 唯一
  入口，写入所有权参数就地抛出，未知参数在 update 抛出；`canvas[data-speech]`
  liveness hook 只在状态切换时写 DOM（同 `data-frame` 先例）。
- `shell/src/components/AvatarStage.vue`：`onSpeakingChange` 启动/停止采样帧循环；
  循环内读 `getPlaybackProgress()`，按段规划、按 `currentTime` 采样并喂给渲染器；
  unmount 与重试（generation++）清理循环与计划。
- `shell/src/composables/useCompanion.ts`：`speakUtteranceQueue` 在 `voice.speak`
  返回后与每个段之间核对 playback generation，静音/停止/新回合之后到达的
  TTS 响应被丢弃（§17.2 的迟到音频风险，单窗口部分）。
- `shell/e2e/soullink-speech-adapter.test.mjs`（新增）：node 行为检查。
- `shell/e2e/appearance.e2e.mjs`：新增一条真实播放旅程步骤。
- `tests/test_soullink_speech_adapter.py`（新增）：派生 node 运行的 pytest 门禁。

## 参数所有权表

| 参数 | 所有者 | 写入位置 |
|---|---|---|
| `ParamMouthOpenY` | Sora：播放层 lip envelope 与语义 lip_sync 的 max 合并 | `CompanionModel.update` |
| `ParamEyeLOpen` / `ParamEyeROpen` | Sora：手写 blink | `CompanionModel.update` |
| `ParamBreath` | Sora：手写 breath | `CompanionModel.update` |
| `ParamAngleX/Y`、`ParamEyeBallX/Y` 的基值 | Sora：drag/focus | `update`（weight 0.4 / 0.65） |
| `ParamMouthForm` 的基值 | Sora：moodFace | `update`（weight 0.7） |
| 上述 head/gaze 参数与 `ParamAngleZ`、`ParamBodyAngleX/Y/Z`、`ParamBrow*`、`ParamEyeLSmile/RSmile`、`ParamMouthForm`、`ParamCheek` 的增量 | engine speech projection，仅说话期间 | `setSpeechProjection` → `update` 叠加 |

边界由四层保证：

1. engine 自身白名单（P1 contract test 已固定）：`speechGesture` 只含
   headX/Y/Z、bodyX/Y/Z、gazeX/Y；`expressionAccent` 只含 brow/eyeSmile/
   eyeSquint/mouthSmile/mouthFrown/mouthPucker/blush/tear/sweat，不含
   mouthOpen/eyeOpen/eyeBlinkL/R/breath。
2. 适配器：采样键不在白名单即抛出；映射目标属于 `SORA_OWNED_SPEECH_PARAMS`
   的通道整体不投影——本模型的 `eyeSquint` 复用 `ParamEyeLOpen/ROpen`，
   那两个参数归手写 blink，因此 eyeSquint 在此模型上不生效。
3. 渲染器：`setSpeechProjection` 对所有权参数键就地抛出；增量目标不在模型
   参数集合内时 update 抛出。停止说话传入 null，update 不再叠加，参数回到
   drag/mood/blink 的值。
4. 检查：node 行为检查遍历全部六个语义 emotion 的 0..4200ms 采样，断言输出
   全部属于「白名单映射目标 − 所有权参数」集合、head 确实移动、停止后归零；
   浏览器旅程断言投影到达渲染器并在播放结束后归还。

语义 emotion 到 engine 词表的映射：neutral/happy/sad/surprised 同名；
thinking → curious，listening → calm（engine 词表没有这两个同名项）。

## 播放时钟形状

```ts
interface PlaybackProgress {
  generation: number;  // 每次 stopSpeaking 递增
  segmentId: number;   // 每个追加的音频段递增
  currentTime: number; // 当前段播放位置（秒），直接读 HTMLAudioElement
  duration: number;    // 当前段时长（秒），metadata 未知时为 0
  ended: boolean;      // 无活跃段或当前段播完（段间空隙也为 true）
}
```

适配器按段规划：`durationMs = duration * 1000`（真实音频时长，来自 WAV
metadata），采样用 `currentTime * 1000`。段间空隙按段尾采样：动作归零、
表情重音保持到下一段（与 envelope 循环「她还没有说完」的语义一致）。
emotion 变化或 segmentId 变化时重新规划；generation 变化时丢弃旧计划。
计划种子由 engine 从 emotion + duration 派生，同输入确定，浏览器旅程用
这一性质在真实时钟上复现舞台的计划并断言 head 增量非零。

generation fence 的三个位置：`stopSpeaking` 递增；append 在 attach/play 的
await 后核对（覆盖播放启动期间发生的停止）；`speakUtteranceQueue` 在合成
返回后与段间核对（覆盖合成期间发生的静音/停止/新回合）。`clearUtterances`
自身递增 generation，队列在清空后重新取计数。

## Verification（真实跑过的命令与读数）

- `cd shell && node e2e/soullink-speech-adapter.test.mjs`
  → 退出 0，`SOULLINK_SPEECH_ADAPTER_OK`
- `cd core && uv run pytest -c pyproject.toml ../tests/test_soullink_speech_adapter.py ../tests/test_soullink_engine_contract.py -q`
  → `3 passed in 0.66s`
- `cd core && uv run ruff check ../tests/test_soullink_speech_adapter.py`
  → `All checks passed!`
- `cd shell && pnpm build`
  → 退出 0，`✓ built in 857ms`；soullinkAdapter 独立 chunk 29.32 kB（gzip 9.24 kB），
  随 AvatarStage 的 mount 动态 import，不进首屏关键路径
- `cd core && uv run python scripts/shell_lint.py`
  → `shell sources pass the ESLint contract` / `SHELL_LINT_OK`
- `cd core && uv run python scripts/shell_build.py`
  → `shell built; 24 js bundles in shell/dist/assets` / `SHELL_BUILD_OK`
- `cd core && uv run python scripts/e2e_appearance.py`
  → 真实 Core（offline-v1、voice disabled）+ 真实 WS + 真实浏览器，19 步全部
  PASS，含新步骤 `speech performance: head moves with the real clock,
  projection returns on drain`（3 秒正弦 PCM 真实播放：`data-speech` 出现、
  head 增量峰值 > 0、播放时钟前进、队列清空后 hook 消失、stopSpeaking 递增
  generation、渲染器所有权检查在 served source 中存在），零 page error
- `cd core && uv run python scripts/e2e_ui.py`
  → 32 步全部 PASS，`SHELL_UI_E2E_OK`（覆盖 sendChat 的 stopSpeaking 路径）

## 诚实清单（未做项）

- P3（EmotionStateController 事件投影、Idle/VAD）未做；engine 目前只接
  SpeechPerformancePlanner，安静时没有任何 engine 写入。
- 真实多窗未实测：自动播报 watcher 仍未核对 `useBodySurface.active`/epoch，
  §17.2 的双窗双播风险仍在；本切片的 generation fence 只覆盖单窗口内的
  停止/静音/新回合与迟到合成响应。
- 真实 Provider 音频未验证（旅程用正弦 PCM，零 Provider）；干净机安装、
  签名未做。
- 表情方向未经视觉确认（browDown 的负 scale、ParamCheek 的 blush 表现，
  沿用 P1 的未确认项）；head 断言走确定性计划复现与 `data-speech` 生命周期
  hook，未做 GPU 像素级断言（E8 先例：像素断言不稳定）。
- `eyeSquint` 在 dujiaoshou_4 上不投影（目标复用 eyeOpen 参数，所有权归
  Sora blink）；这是所有权边界的直接结果。
- `appendUtterance` 在 `play()` 启动时即 resolve，多段同时发声是既有行为；
  本切片未重写播放队列，时钟读取最新段（segmentId 标识）。
- 本片交付不构成 11.7/11.8 任何验收条款的通过。