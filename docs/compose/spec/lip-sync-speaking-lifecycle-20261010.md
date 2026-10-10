# E8 设计：口型与 speaking 生命周期——播放即张嘴，停播即闭嘴（2026-10-10）

- 状态：设计-待实现（波次二批 3；完成后回填 [S5]）
- 服务目标：11.7 增量尾部「口型与 speaking 生命周期（依赖 11.8）仍开放」；
  plan-review §2.1 E8 行
- 前置（全部在位，本片只接线）：`AvatarStage` 每帧调
  `renderer.apply(state)`，Cubism 渲染器已把 `state.lip_sync.active ?
  this.lip : 0` 写进 `ParamMouthOpenY`（cubismRenderer.ts:70）且暴露
  `setLipLevel`（:239，stub 渲染器同构）；Core 的
  `PresentationState.lip_sync`（presence/presentation.py:33）与
  `presentation.set` patch 通道在位；`speak.ts` 是壳内唯一播放 owner
  （`stopSpeaking/clearUtterances/appendUtterance` + `queueToken` 代际）
- 不做：音素级口型（viseme）——PCM 音量包络驱动的张合度是本片边界；
  Core 侧 TTS 边界不改（MiMo 整段返回的既有边界照旧）；浮窗 AvatarStage
  的第二渲染实例不另接（同一 speak.ts 状态天然共享）

## [S1] Problem

三个已就位的半成品互相断开：

1. **音频在播，嘴不动**。`speak.ts` 用 `<audio>` 元素播 WAV，渲染器的
   lip 参数只有 `state.lip_sync`（Core 的静态 Presentation patch）一个
   来源，而 Core 从不下发 active=true（TTS 合成在 shell 播放，Core 不
   知道播放时刻）。结果：链式语音九步全过，形象嘴始终闭着——
   「disabled 语音不假装出声」的反面：**enabled 语音也不张嘴**。
2. **没有 speaking 生命周期**。「她在说话」这个事实没有任何单一可信
   来源：消息 streaming 不等于出声（静音模式仍 streaming）、
   `voice.state` 应答只表示合成完成、`queueToken` 是代际不是状态。
   E9（共同阅读高亮）需要一个权威的 speaking 信号来决定「念到哪」。
3. AGENTS.md 硬约束「表现层：Core 只发语义 Presentation」被现有
   `lip_sync` 字段卡在中间：字段在 Core、驱动事实在壳。本片把驱动
   放在壳的播放层（音频事实的 owner），Core 的语义字段保持默认
   （Core 语义地声明「她处于说话状态」的路径仍是 presentation.set，
   但本片不让 Core 猜播放进度）。

## [S2] Design

**一句核心**：`speak.ts` 在播放时用 AnalyserNode 采样音量包络驱动
`setLipLevel`，并以一个模块级 `speaking` 订阅源暴露生命周期
（segment 开始→active，队列清空/出错/stopSpeaking→inactive）；
`AvatarStage` 订阅它，把 level 灌进渲染器实例（绕过 Core 的
`PresentationState`，因为这是播放层事实不是语义 Presentation）。

### 契约细节

1. **口型驱动**（speak.ts 内）：`appendUtterance` 建音频时改走
   `AudioContext` + `AnalyserNode`（`getByteTimeDomainData` → RMS →
   平滑后 clamp 0..1），rAF 循环调注册的 level 回调。段间静音
   （queue gap）level 衰减到 0 但 speaking 保持 active（见 2）。
   `stopSpeaking/clearUtterances` 停 rAF、level 归零。
   - 已知妥协：`<audio>` 元素换 `AudioContext` 播放，自动播放策略下
     `resume()` 失败时**降级为静默播放**（出声不出型），不抛错——
     与「voice is best-effort」一致。
2. **speaking 生命周期**（speak.ts 导出）：
   `onSpeakingChange(cb: (speaking: boolean) => void)` 与
   `isSpeaking(): boolean`。active 的定义：**至少一个 segment 已开始
   播放且队列未清空**（合成中不算、streaming 不算、段间 gap 算）。
   inactive 触发点：最后一 segment `onended/onerror`、`stopSpeaking`、
   `clearUtterances`、页面卸载。
3. **AvatarStage 接线**：`onMounted` 时订阅 `onSpeakingChange` +
   level 回调（渲染器 ready 前丢弃回调值即可），`onUnmounted` 退订。
   渲染器的 `state.lip_sync`（Core 语义）与播放层 level 的合成规则：
   `ParamMouthOpenY = max(coreSemanticLevel, playbackLevel)`——语义
   声明（Core 说她在说话）不被播放层压掉，播放层事实也不被静默认
   压掉。这个 max 在 cubismRenderer 已天然成立（:70 用
   `this.lip`，:234 用 state.level——两路都写同一参数，取后写者；
   本片把两路改为在渲染器内 max，一处计算）。
4. **零 Core 改动**：`PresentationState.lip_sync` 字段、`presentation.set`
   patch、协议零变化。Core 照旧只发语义。

### 测试（预注册）

壳无 vitest（仓现状：vue-tsc + e2e）。验证面：

1. **vue-tsc + build**（shell_build.py）：类型与构建绿。
2. **单元级**：无框架，不写 .ts 单测；逻辑收敛在 speak.ts 的纯函数
   （RMS→level 平滑）导出为 `computeLipLevel(samples: Uint8Array):
   float` 以便 e2e 断言（e2e 里用 evaluate 调用它做 sanity）。
3. **e2e（e2e_appearance 或新 e2e_lip）**：mock 桥注入伪 PCM（正弦
   波）→ 调 `voice.speak` 桥接路径 → 断言 (a) `isSpeaking()` 变 true；
   (b) canvas 渲染循环跑动（`data-ready` 在）；(c) `stopSpeaking` 后
   `isSpeaking()` 变 false。口型像素级断言不做（Canvas 像素在不同
   GPU 上不稳定，此前 ui e2e 化石判死的教训）。
4. **变异反打（≥2）**：M1 删 speaking inactive 触发（最后一 segment
   onended 不发 false）→ e2e 断言 (c) 红；M2 渲染器 max 改后写者
   覆盖（语义 level 被播放 0 压掉）→ 需可观察：stub 渲染器在
   lip>0.05 时画张嘴（:128-135），e2e 用 stub 渲染器断言 DOM 无
   「closed」类——具体断言以实现时 stub 的可观察面为准，预注册
   「M2 必须有红法，若无则实现可观察面缺口，如实记录」。

## [S3] Verification（计划）

- 定向：`pnpm build`（vue-tsc）；新 e2e 脚本单跑。
- 集成（批 3 全壳门，E8+E9 合并跑一次）：`shell_build.py`、e2e 五旅程
  + 本片新 e2e、`cargo test`（shell/src-tauri，零改动预期绿）、
  全量 pytest（零 Core 改动预期不变）、ruff、doc_claims、perf_all
  完整档（本批收尾）。
- 手动实测边界（如实记录为未做）：真实 MiMo TTS 出声 + 真实 Cubism
  模型张嘴的目视确认需要真机人在场——H 类边界，本片做到 e2e 为止。

## [S4] Limitations / not accepted

1. 音量包络不是音素口型（a/o/e 形状差异不表现）；真 viseme 需
   TTS 时间戳或音素分析，另立项。
2. AudioContext 自动播放策略降级路径（resume 失败静默播放）在 e2e
   里无法真实触发（无真实策略拦截），只实现不验证，如实记录。
3. 浮窗与主窗共用同一 speak.ts 状态：两窗同时渲染时口型一致（同一
   订阅源），但「双窗双 AudioContext」的混音行为不在本片范围。
4. Core 侧 `lip_sync` 语义字段保持存在但 Core 从不激活——这不是死
   字段：语义路径（若未来 Core 判定「她在说话」）仍可 patch，渲染
   端 max 规则保证兼容。

## [S5] Verification（实际执行结果）

- 状态：已实现并收口（2026-10-10）。零 Core 改动（协议、
  PresentationState、presentation.set 全部未动——播放事实的 owner 在
  壳播放层，符合「Core 只发语义 Presentation」约束）。
- 实现落点：`speak.ts`（AudioContext + AnalyserNode RMS 包络 +
  `computeLipLevel` 纯函数 + `onSpeakingChange/onLipLevel/isSpeaking`
  生命周期源；`stopSpeaking/clearUtterances/段结束` 三处 fall 触发）；
  `AvatarStage.vue`（挂渲染器后订阅两源，卸载退订）；两渲染器
  `update/draw` 改 max 合并（语义源与播放源互不压掉，stub 同构）。
- e2e（`appearance.e2e.mjs` 11 步，新增 3 步）：包络数学（静音=0、
  正弦>0.4、40 帧衰减<0.01）；生命周期（真实 0.4s 正弦 PCM 播放，
  during=true、播完轮询至 false、rise/fall 事件都在）；max 合并规则
  源文本 pin（弱栅栏，[S2].4 预注册的诚实选择）。第一版 e2e 曾把
  `await appendUtterance(...)` 当播完信号——它只到 `play()` 开始，
  修为轮询 fall。
- 变异反打（如实记录，含一次未红）：M1 删 cleanup 的 fall 触发
  **未红**——rAF 循环里还有第二条独立 fall 路径，变异被冗余防御救了
  （防御性双路径是好的，但变异没证明「门会抓」）；补 M1b 把 rAF
  fall 一并删掉 → e2e 红，证明两条路径合起来才守得住、也证明单删
  任一条都有另一条兜底。M2 max 改语义覆盖 → 源 pin 红。复原后
  `git diff | grep -c MUTATION` = 0。
- 门（全部实际执行）：`shell_build.py` OK（一处 TS5 泛型报错
  `Uint8Array<ArrayBufferLike>` → 显式 `Uint8Array<ArrayBuffer>` 当场
  修）；`e2e_appearance.py` 11 步；cargo test 18 passed（零 Rust
  改动）；其余四旅程 e2e 全绿（`SHELL_E2E_OK` / `SHELL_UI_E2E_OK` /
  `LIFE_PROJECT_E2E_OK` / `MODEL_FAILURE_UI_E2E_OK`）；全量 pytest 零
  Core 改动预期不变（E6 后 1849/9/3）。
- 未做（H 类边界，如实记录）：真实 MiMo TTS 出声 + 真实 Cubism 模型
  张嘴的真人目视确认；无头浏览器里 AudioContext 真实自动播放策略
  拦截路径。像素级口型断言按预注册不做。

