---
feature: voice-omni-design
status: 设计切片（P-159 初稿；P-160 用代码证据改正）——**不是**验收通过
updated: 2026-10-24
---

# P-159 / P-160：实时语音会话（voice.omni.*）的设计契约

> 这一片**只写设计，不写功能代码**。P-160 只做一件事：把 P-159 里那个「未定项」**用代码读清楚**，
> 改正文档，并加一道门防止文档与泵（pump）再次走散。**设计完成不等于应用验收通过。**
> 按仓库纪律，这里没有一行界面，也没有一条 e2e。

## 1. 现状（读代码得到的事实）

- 四条命令在 `core/src/sora/ipc/handlers/voice.py`：
  `voice.omni.start` ✓、`voice.omni.send_audio` ✓、`voice.omni.interrupt` ✓、`voice.omni.close` ✓。
- `start` 已带**发言权互斥**：有回合在跑时拒绝，并指向 `conversation.cancel`（model-face-routing §4.4）。
- **零 Provider 下 `start` 一定失败**（`omni_settings_from_env()` 为 None）。这是基线状态，不是缺陷。
- 壳**已有麦克风采集**（`MediaRecorder` → `voice.transcribe`）与**回放**（`audio/speak.ts`）；omni 需要的是
  **PCM 分片**，不是 webm 分片。
- **下行音频与事件的字段本来就已经定义好了**——在 `_pump()` 里（P-160 读到的）。

## 2. 契约（**P-160 已按代码固定住**）

### 2.1 状态机

    idle --start--> starting --ok--> active --interrupt--> active
                                      |  \--close--> closing --> idle
                                      \--error--> idle（带最后一条错误）

- **只有一个会话**：`start` 在 active 时拒绝（`voice_error: omni realtime session already active`）。
- `close` 幂等（重复 close 不报错）；`interrupt` 对 idle 是无害 no-op。

### 2.2 事件（下行的真实形状）

全部走 `voice.state`，以 `omni: true` 标识，**按字段区分种类**（不是按顺序猜）：

| 情形 | 载荷 |
|---|---|
| 她的语音 | `{omni: true, audio_base64, encoding: "pcm_s16le", sample_rate: 24000}` |
| 她说的那句话（流式） | `{omni: true, event: "assistant_transcript", text}` |
| 你在说话（VAD） | `{omni: true, event: "input_speech_started" / "input_speech_stopped"}` |
| 用量 | `{omni: true, usage: {...}}` |
| 出错 | `{omni: true, error: {...}}` |
| 会话结束 | `{omni: true, event: "session_ended"}` |

**P-160 的修正**：P-159 把这个当成未定项（「下行音频走哪个字段还没定」），**是错的**——`_pump()` 里
已经写定：`audio_base64` + `encoding: "pcm_s16le"` + `sample_rate: 24000`。写文档时没有读泵，
就把已知的事记成了未知；这一片的门现在要求文档逐个点名这些字段。

### 2.3 写入数据库（代码已定，不是待决）

- 一段**输入转录 + 她的转录**成对提交：`ctx.runs.commit_external_exchange(...)`（同一套消息行、同一套
  认知摄取、同一道围栏，但**不再起第二个模型回合**——realtime 模型本身就是说话方，voice-architecture §2.2）。
- 提交后如果认知 revision 前进了，泵会用 `session.update_context(...)` 给会话发一条**系统提示**，
  让活着的会话知道「刚才那段已进长期记忆」；失败降级为「稍旧但可用」，不报错。

## 3. 隐私与能力边界

- **麦克风授权失败要说人话**（`getUserMedia` 抛 DOMException → 复用 `userFacingError` 家族）。
- **零 Provider 不建连接**：按钮置灰 + 一句「还没有配置语音模型」，不发命令。
- **日志与 IPC 不含音频字节**：`send_audio` 的载荷是 base64，**不许**进日志。
- **不提权**：会话的 instructions 与文本回合同源（`runs.realtime_context_snapshot()` + cognitive revision）。

## 4. 界面（将来实现时的形状）

- 入口在**对话页**；active 时一行状态（复用 `statusLine` 位置）+ **打断** / **结束**；
- 结束时落回对话（**代码已经保证**：成对提交的交换就在会话里）；
- **未配置**时按钮置灰并说明缺什么。

## 5. e2e 可行性（为什么现在做不到）

- **没有 provider 就没有 active 路径**：真实旅程只能测「未配置 → 拒绝并给出人话」。
- 要测 active/interrupt/close，需要一个**本地 stub realtime 服务**（假 WS 按 provider 协议回帧）
  + `SORA_OMNI_*` 指向它：**一条新旅程 + 一个测试服务器**，不是一轮的量。
- **Core 层的契约已经有 stub 了**（P-161）：`tests/test_omni_ipc_pump.py` 用一个**脚本化会话**
  （`_ScriptedSession`）驱动**真实的 dispatcher**，覆盖 start 的三道拒门、泵广播的六种下行形状、
  `send_audio` 的上行与拒绝、`interrupt` 的空闲/活动两态、`close` 的清理与幂等——**不需要任何 provider**。
  所以「等设计」剩下的部分只是**浏览器那一半**。
- 因此：**在浏览器 stub 存在之前，这条线不进 e2e 门**；账本里它们仍是 `BLOCKED_ON_DESIGN`
  （Core 侧的门已经在了，只是它在 pytest 里，不在 e2e 里）。

## 6. 这一片做了什么 / 没做什么

**做了**：写契约（P-159）；**用代码证据改正「未定项」并加门**（P-160：`tests/test_voice_omni_contract.py`
要求文档点名泵里真实存在的字段，且不允许再写成未定）。

**没做**：没有任何 `voice.omni.*` 的壳代码；没有 PCM 采集转换；没有 stub realtime 服务；没有 e2e；
没有量过延迟/带宽。

## 7. 待决（现在只剩两条，另外两条代码已经答了）

1. **通话中收到文本消息**怎么处理：`start` 互斥了「回合中开始通话」，但「通话中来了回合」没定
   （排队？提示？直接拒绝回合？）。
2. **打断的语义**：打断是「停止播放」还是「把她的话截断并记下来」？代码只能停会话，
   已经说出口的文本是否入库要产品定。

第 3、4 条**代码已答**，从待决里撤下：

- **计费/额度**：实时的用量进**同一本 chat 账本**（`_account_realtime_usage`，一次 `response.done`
  一条 settled 行；refusal 也记账，因为「gate 在开始，不在响应中途」）。
- **写入数据库形式**：见 §2.3（成对提交 + revision 前进时给会话发系统提示）。

## 8. 验收判据（将来实现时要能逐条检查）

- [ ] 未配置时按钮置灰并说明缺什么，不发命令；
- [ ] 已配置时 start → active → 上行音频能听到回应（真 provider，人工）；
- [ ] interrupt 立刻静音并保留已说出的文本；
- [ ] close 后回到 idle，且这一通以文本留在会话里（代码已保证，界面要能看见）；
- [ ] 通话中收到文本消息按 §7.1 的决定执行，并有测试；
- [ ] 日志/IPC 里没有音频字节；
- [ ] 一条 e2e 覆盖负路径（stub 就绪后补 active 路径）。

## 9. 来源

- 命令与泵：`core/src/sora/ipc/handlers/voice.py`（`_pump()` / `_account_realtime_usage` / `commit_external_exchange`）
- 采集与回放（壳已有）：`shell/src/composables/useCompanion.ts`（MediaRecorder）、`shell/src/audio/speak.ts`
- 门：`tests/test_voice_omni_contract.py`（P-160：文档必须点名泵里的字段）
- 账本：`docs/compose/spec/command-surface-inventory-20261024.md`
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-159 / P-160