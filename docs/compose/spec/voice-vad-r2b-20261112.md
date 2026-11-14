# 实时语音 R2b：本地断句与免按键一轮（2026-11-12）

- 状态：**实现完成，验证见 §4**。
- 上游：`docs/plans/2026-11-12-live-presence-plan.md`（R2b）、
  `docs/compose/spec/realtime-voice-r2-20261112.md`（R2a）、
  `docs/spec/voice-architecture-v1.md` §2.1。

## 1. 本片做了什么

链式路径此前只有按键说话：按下录音、松开发送。本片把「什么时候是一句话说完」
交给本地电平判定，于是免按键模式可以自己开一轮、自己收尾。

| 层 | 改动 |
|---|---|
| 壳音频 | 新模块 `shell/src/audio/vad.ts`：`computeRms` 与 `VadGate`（起音连续帧、收尾静音帧、最短段长、她自己说话时抬高门限） |
| 壳组合 | `useCompanion` 增加 `handsFree` / `setHandsFree` / `asrReady`；`startTalk` 可以借用一条已开的麦克风流，收尾时只关自己打开的那条 |
| 壳界面 | 聊天输入区一个「免按键」开关，状态存本地；未配置转写档位时按钮禁用 |
| 门禁 | `shell/e2e/vad.test.mjs` 用真实模块跑行为检查，`tests/test_vad_gate.py` 派生 node 运行并认 `VAD_GATE_OK` |

## 2. 判定规则

声明在 `VAD_DEFAULT_CONFIG` 里，不是调出来的魔法数：

| 参数 | 值 | 含义 |
|---|---:|---|
| `speechRms` | 0.045 | 归一化到 [-1, 1] 的 RMS 超过它算说话 |
| `silenceRms` | 0.030 | 回落到它以下算静音（回滞，防边沿抖动） |
| `onsetFrames` | 3 | 连续三帧超过阈值才开一段 |
| `holdFrames` | 25 | 连续二十五帧静音才收尾 |
| `minSpeechFrames` | 8 | 一段里真正高于静音门限的帧少于八个就不算一句 |
| `selfSpeechScale` | 3 | 她自己说话时把两个阈值都乘三 |

最后一条是回声问题的软件侧兜底：浏览器已经开了 `echoCancellation`，但在外放
设备上残余回声仍可能越过 0.045，抬高三倍之后它不再被当成对方在说话。

## 3. 为什么不叫「流式转写」

`core/src/sora/ports/voice.py` 的识别适配器是整段 multipart 上传
（`/audio/transcriptions`），provider 不提供增量结果。本片给出的是**自动断句**：
一句说完就立刻送整段去转写，省掉「按键 → 松手」这一下，也省掉用户判断「我说完
了吗」。真正的增量转写需要换支持流式的 provider，端口签名已经能容纳
（`VoiceSession` 的 `events()` 有 input transcript 一类事件），但没有可用的
适配器，本片不假造。

## 4. 验证

`cd core` 下执行：

- `node shell/e2e/vad.test.mjs`（在 `shell/` 下运行）→ `VAD_GATE_OK`。
  覆盖：静音与满量程的 RMS、起音要连续三帧、收尾要连续二十五帧、三帧短促噪声
  不产生收尾、她自己说话时同一电平不触发、复位清空起音计数、非法配置当场抛出。
- `uv run pytest -q -c pyproject.toml ../tests/test_vad_gate.py
  ../tests/test_omni_voice.py ../tests/test_realtime_conversation.py` →
  **31 passed**。
- `uv run python scripts/shell_lint.py` → `SHELL_LINT_OK`；
  `uv run python scripts/shell_build.py` → `SHELL_BUILD_OK`。

## 5. 代码审查

`shell/src/audio/vad.ts` 走完一轮 `ocr scan`（session `29f0c3d1`，4 条评论，全部
核验为真并修复）：

1. **[高] 构造器校验不完整**：没查 `selfSpeechScale`，也没查数值是否有限。`NaN`
   让每一条「大于/小于」校验都变成 false，门限变成 NaN、断句器永远不触发——一个
   静默失效的断句器，看起来跟「一直没人说话」一模一样。改为所有数值必须有限且为正。
2. **[中] `selfSpeechScale` 同时乘在收尾门限上**：对方说话中途她一开口，静音门限
   抬高 3 倍，对方的正常语音被算成静音帧，最多 25 帧就把还没说完的句子提前闭合。
   抬高只作用于起音判定。
3. **[低] `update` 不挡坏帧**：`NaN` 电平与任何门限比较都是 false，会被当成静音帧
   累加。入口处直接忽略非有限值。
4. **[中] 缺流结束时的收尾入口**：流在 `inSpeech` 时断开，最后一句永远不产生
   `speech_stopped`。补 `finish()`，并在用户关闭免按键时用它把最后一句交出去。

四条都补了对应的 node 断言：NaN 与零值配置当场抛出、坏帧不闭合段落、她开口不
提高收尾门限、`finish()` 收尾一次且不会重复。

## 6. 诚实清单

- **真机未验**：麦克风灵敏度、房间噪声、外放回声都只有代码路径。`speechRms`
  与 `holdFrames` 是声明值，没有任何真实录音的标定读数。
- **浏览器 e2e 未覆盖**：开关与免按键链路没有写浏览器旅程；它依赖真实
  `getUserMedia`，在无头环境里拿不到设备。`vad.test.mjs` 检查的是状态机本身。
- **没有增量转写**：见 §3。句子边界之外的分词、语气停顿都不进转写。
- **单窗所有**：免按键只在主窗提供入口（浮窗不传该 prop）。两扇窗同时长开麦克风
  会互相抢设备，本片不处理。
- **每次启动要重新点一次开关**：开关状态存在本地只用于显示，麦克风不会在启动时
  自动打开——打开麦克风必须是当次会话里的一次点击。这是隐私上的选择，不是遗漏。
