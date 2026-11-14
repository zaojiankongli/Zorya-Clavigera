# SoulLink engine vendoring（P1）— 2026-11-02

研究来源：`docs/compose/spec/soullink-emotion-engine-research-20260926.md` §8、§19、§20.5。
本切片只做 P1：vendoring engine dist、生成并校准 dujiaoshou_4 的 ModelProfile、
contract test。P2（SoullinkPresentationAdapter）与 P3（EmotionStateController 事件投影）
不在本片范围。

## 范围

新增文件（全部为新增，未修改任何既有文件）：

- `shell/vendor/soullink-engine/dist/`：上游 `packages/engine/dist` 全部 9 个文件，
  逐字节复制，纯 ESM、零运行时依赖。
- `shell/vendor/soullink-engine/LICENSE`：上游根 LICENSE（Apache-2.0）。
- `shell/vendor/soullink-engine/manifest.json`：上游 commit 与每个产物的 SHA-256。
- `shell/vendor/soullink-engine/SOURCE.md`：来源、升级方式、引用模式说明。
- `shell/public/live2d/dujiaoshou_4/dujiaoshou_4.profile.json`：校准后的 ModelProfile。
- `shell/e2e/soullink-engine.test.mjs`：行为检查（node 直接 import vendored dist）。
- `tests/test_soullink_engine_contract.py`：哈希清单门禁 + 派生 node 行为检查。

引用方式跟随 `vendor/cubism` 先例：应用代码用相对路径
`../../vendor/soullink-engine/dist/index` import；`shell/tsconfig.json`、
`vite.config.ts`、`eslint.config.mjs`、`package.json` 均无需改动
（eslint 已忽略 `vendor/**` 与 `e2e/**`；P1 尚无 src 代码 import engine，
adapter 在 P2 接入）。profile 放 `public/live2d/dujiaoshou_4/`，随 vite build
原样复制进 `dist/live2d/dujiaoshou_4/`（已验证）。

## 上游 commit

本地 checkout `C:\Users\饶策\Desktop\me\soullink-emotion-sdk` 的 HEAD 经
`git rev-parse HEAD` 核对为 `02cd75ac0a085a87d84d1a885f1b33eca8742d53`，
与研究锁定 commit 一致。包版本 `@soullink-emotion/engine@0.2.0-beta.1`。

## 哈希清单（SHA-256）

机器可读版本在 `shell/vendor/soullink-engine/manifest.json`，pytest 逐文件核对，
并双向核对目录与清单的文件集合（多出或缺失都判红）。

- `LICENSE`：`9838629be61bce3130144bc684e0579f687a3cddd024f67de5340a4f25cc5626`
- `dist/chunk-426G5MGT.js`：`745b7c5c3ee42b66c4a2b3528cdab682b676d679adfa902a2315cf19d8721a48`
- `dist/chunk-426G5MGT.js.map`：`f25c721d3aab94fd290d41d32ca95eefce610efa5b58a1256e2b23bd5cf75cf9`
- `dist/index-C2v8HDos.d.ts`：`35f5c8d22078717c92b0423f96a0e909095c6037ac852c34691957ab6e8868f1`
- `dist/index.d.ts`：`293f19c882864eec45441f2d28f11277260fa2c98661f0810f3a9523f3319e38`
- `dist/index.js`：`9b1129decf8a358822333a7080809bf42ad1736e689d6952d2c37e67ea7f66ad`
- `dist/index.js.map`：`cba81f7ad4d5b1b629bf43823f1082e73a10d0c3114c937515e7f8c1047629b3`
- `dist/internal.d.ts`：`957f40b91dbf8c59cf86f64a6e7887a9bf8786088767461af29f8e746029590f`
- `dist/internal.js`：`ca8611380b71c2f3e0c1459bd89d20a1210a361931ce666f6275531dd97740eb`
- `dist/internal.js.map`：`cba81f7ad4d5b1b629bf43823f1082e73a10d0c3114c937515e7f8c1047629b3`

`index.js.map` 与 `internal.js.map` 上游就是字节相同的空 source map
（两个入口都是纯 re-export 模块），哈希相同属正常。

## Profile 生成与 coverage 读数

### generator 离线运行结果

用 SDK 的 `@soullink-emotion/profile-generator`（node 脚本离线运行，未进壳，
未配置任何 Provider）对 `shell/public/live2d/dujiaoshou_4` 执行 `ensure()`，
`modelsBaseUrl="/live2d"`。运行成功，但 `dujiaoshou_4` 没有 `.cdi3.json`，
generator 的参数发现（`buildParameterInfo(cdi3)`）返回空集，启发式映射结果为
`parameterMap={}`，`computeAdaptationCoverage()` 读数：
`facsKeyCount=24`，`mappedKeyCount=0`，24 个键全部 unmapped。
generator 同时产出了有效的 `sourceSignature`（hash
`b376c837cb54f89619ffa370f0559d0955bbf2b4ddc1fd41766c8bf378a37ae8`）与
`nativeAnimations`（14 个 motion，group `""`），这两部分保留进最终 profile。
generator 固定写出的 `soullink.profile.json` 中间文件已删除。

### 人工校准

任务允许 generator 无法产出可用映射时手写最小 profile。真实参数 ID 的证据来自
模型自带 14 个 `motion3.json` 的 `Curves`（`Target="Parameter"`，去重后 248 个
参数 ID），其中包含全部所需的标准 Cubism ID。校准脚本
（`output/soullink-vendoring/calibrate-profile.mjs`，gitignored 中间目录）对每个
映射目标断言 `realIds.has(target)`，缺失立即崩溃；`neutralParams`、
`parameterSmoothing`、`capabilities` 全部用 engine 自己的
`deriveNeutralParams` / `deriveParameterSmoothing` / `detectCapabilities` 计算；
`validateModelProfile`（internal 入口导出）返回 `ok=true`、零 warning。
最终 profile 的 `autoProfile.provider="manual"`，notes 记录了上述证据链。

### 校准后 coverage（engine `computeAdaptationCoverage` 真实读数）

- `facsKeyCount=24`，`mappedKeyCount=21`，`lowConfidenceKeys=[]`
- unmapped：`mouthPucker`、`tear`、`sweat`（模型没有可靠目标）
- `usedCdiParameterCount=22`（21 个键共享部分目标，如 `ParamMouthForm` 同时服务
  mouthSmile/mouthFrown，`ParamEyeLOpen/ROpen` 服务 eyeOpen/eyeSquint/eyeBlinkL/R）
- capabilities：headControl/bodyControl/eyeBlink/eyeSmile/gazeControl/mouthOpen/
  mouthSmile/browControl/blush/breath 为 true；tear/sweat 为 false
- 映射形状沿用 generator 启发式：head scale 30（±30）、body scale 12（±12）、
  eyeOpen max 1.2、eyeSquint subtract 0.22、browDown scale -0.85、
  mouthFrown subtract 复用 ParamMouthForm

模型里的私有参数（`lei`、`xingxingtmd`、`jingyatmd` 等拼音命名）未经视觉确认，
不进 `privateEmotionMap`；`tear` 键保持未映射，候选 `lei` 留待人工核对。

## contract test 固定住的边界

`shell/e2e/soullink-engine.test.mjs`（由 `tests/test_soullink_engine_contract.py`
派生 node 运行，模式同 `test_run_error_text_status.py`）：

1. `CURRENT_SCHEMA_VERSION === 2`、`profile.schemaVersion === 2`、
   `validateModelProfile(profile).ok`、`modelPath` 等于壳的 public 路径；
2. `parameterMap` 与 21 键校准结果 deep-equal；每个目标被 motion Curves 证明存在；
   coverage 读数 21/24、unmapped 三键、lowConfidence 为空；
3. `validateSpeechPerformanceRegistries().valid`；对
   `SUPPORTED_SPEECH_PERFORMANCE_EMOTIONS` 全部情绪 plan + 多时间点 sample：
   `expression.facs`、`speechGesture`、`expressionAccent` 均不出现
   `mouthOpen`/`eyeOpen`/`eyeBlinkL`/`eyeBlinkR`；gesture/expression 通道各自
   落在 `speechGestureChannels`/`speechExpressionChannels` 白名单内；
   500ms 短段 gestures 为空。即使 profile 的 `capabilities.mouthOpen=true`，
   speech performance 也不取得 mouth 所有权（上游同语义测试的边界）。

pytest 另外纯 Python 核对 vendor 哈希清单与文件集合双向一致，不依赖 node。

## Verification（真实跑过的命令与结果）

- `git -C C:/Users/饶策/Desktop/me/soullink-emotion-sdk rev-parse HEAD`
  → `02cd75ac0a085a87d84d1a885f1b33eca8742d53`（与研究锁定一致）
- `node output/soullink-vendoring/generate-profile.mjs`
  → 运行成功，`mappedKeyCount=0`（无 CDI3，读数见上）
- `node output/soullink-vendoring/calibrate-profile.mjs`
  → `validationOk=true`，`mappedKeyCount=21`，unmapped 三键，零 warning
- `cd shell && node e2e/soullink-engine.test.mjs`
  → 退出 0，输出 `SOULLINK_ENGINE_CONTRACT_OK`
- `cd core && uv run pytest ../tests/test_soullink_engine_contract.py -q`
  → `2 passed in 0.47s`
- `cd core && uv run ruff check ../tests/test_soullink_engine_contract.py`
  → `All checks passed!`
- `cd shell && pnpm build`
  → 退出 0，`✓ built in 1.45s`；`dist/live2d/dujiaoshou_4/dujiaoshou_4.profile.json`
  存在（public 原样复制）
- `cd core && uv run python scripts/shell_lint.py`
  → `shell sources pass the ESLint contract` / `SHELL_LINT_OK`
- `git status --short` 核对本片改动：全部为新增文件，
  `vite.config.ts`/`tsconfig.json`/`eslint.config.mjs`/`package.json` 零 diff。

## 诚实清单（未做项）

- P2（SoullinkPresentationAdapter 接 SpeechPerformancePlanner、参数 owner 表）
  与 P3（EmotionStateController 事件投影）未做；engine 目前没有任何 src 代码
  import，尚未进入运行时渲染路径。本片交付的是 vendoring + profile + 门禁，
  不构成 11.7/11.8 任何验收条款的通过。
- 真实多窗实测未做；播放 owner 生命周期（P0）与 RMS 口型未接通。
- profile 的表情效果未经真实渲染视觉确认（尤其 browDown 的负 scale 方向、
  blush 用 ParamCheek 的表现）；`lei` 等私有参数候选未确认。
- 未做干净机安装、签名、真实 Provider 音频验证。
- generator 的 LLM 精修路径未启用（零 Provider 约束）；本片映射全部来自
  标准 ID 与 motion 证据。