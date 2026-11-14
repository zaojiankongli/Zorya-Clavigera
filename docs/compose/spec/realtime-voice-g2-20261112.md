# 实时语音：工具调用、并发合成与连接池（2026-11-12）

- 状态：**实现完成，验证见 §4**。对应差距文档的 G2。
- 上游：`docs/plans/2026-11-12-neuro-gap-solutions.md`（G2）、
  `docs/spec/voice-architecture-v1.md` §2.2 与 §3.2、
  `docs/compose/spec/streaming-voice-20261112.md`（R1 的流式下行）、
  `docs/compose/spec/realtime-voice-r2-20261112.md`（R2a 的通话路径）。

## 1. 通话里的工具调用

R2a 把通话路径的记忆与打断补齐了，而会话里的 function-call 事件被「记录并
跳过」：语音回合只能说话，不能动手。这一片把它接进同一个工具面。

| 层 | 改动 |
|---|---|
| 端口 | `VoiceEventKind` 增加 `function_call`；`response.function_call_arguments.done` 解析成一条事件；新增 `send_tool_result` 把结果回给会话并请求下一段响应；会话启动时按 `tool_defs` 声明工具 |
| 泵 | `ipc/handlers/voice.py` 的 `_pump` 处理 `function_call`：执行工具、广播 `voice.state` 的 `tool_call` 事件、把结果回给会话 |
| 装配 | `app.py` 在工具运行时建好之后重绑 `_realtime_factory`，把可见工具定义带进会话 |

三条纪律：

**工具面只有一份。** 语音回合与文本回合走同一个 `ToolRuntime`，批准链、幂等与
证据纪律一条不减。运行时的批准在 dispatch 之前已经问过人，处理器传与文本回合相同的
`tool_approval` 标记。

**参数增量不上报。** 流式参数会分成几十帧到达，逐帧上报会让泵对同一次调用执行几十次。
只认 `arguments.done` 那一步。名称为空、参数无法解析成 JSON 对象时按 `error` 事件上报——
半执行的工具调用比不执行更糟。

**结果必须回。** 不回 `function_call_output` 时 provider 会停在那一次响应上，等一个
永远不来的结果，通话就静在那里。回家之后再发 `response.create` 让它接着说。

## 2. 链式路径的有界并发合成

R1 的读数里，句子串行合成意味着一条九句的回复要九次往返，`send→全部音频` 从
3.3 秒涨到 10.7 秒。现在同时在飞 `max_inflight`（默认 3）句：

| 性质 | 做法 |
|---|---|
| 首句最早出声 | 第一句一到就派发，不等后续句子 |
| 帧按序 | 发帧序号只在真正发出时递增；每句合成完把整句帧攒下来，队首发完再发下一句 |
| 有界 | 在飞数达到窗口时先等队首，不会把一次长回复的所有句子同时打给 provider |
| 失败隔离 | 一句合成失败只记 `failure`，后面的句子照常 |
| 取消彻底 | `cancel()` 一并取消派出去的合成任务，`wait()` 等它们真的结束 |

过滤（G6）移到了派发之前：被拦下的句子不占在飞名额。

## 3. 连接池复用

审查记录在案的第六项：合成与识别每句一次新建 `httpx.AsyncClient`，连接池与 TLS
会话无法复用，流式路径下每句一次握手。两个适配器现在各自持有一个客户端（首次使用时
建、锁内建一次），并且有了 `aclose()`。

释放的责任在装配层：`close_voice_adapters` 在 Core 关机的既有顺序里被调用，位置在
gateway 与 embedding 之后、engine 释放之前——与 `close_embedding` 同一条纪律
（谁建谁关）。关闭是幂等的；关闭之后再借用会以 `tts_client_closed` /
`asr_client_closed` 具名拒绝，不会静默重建一个没人管的客户端。

## 4. Verification

`cd core` 下执行：

- `uv run pytest -q -c pyproject.toml ../tests/test_omni_voice.py` → **30 passed**。
  覆盖：参数增量不产生事件、`arguments.done` 解析出名字/参数/call_id、无名字与
  非法 JSON 各按错误上报、会话在建连时声明工具与 `tool_choice`、工具结果回家后
  追问下一段响应。
- `uv run pytest -q -c pyproject.toml ../tests/test_speech_concurrency.py` →
  **6 passed**。覆盖：默认窗口、非正窗口与非整数窗口构造即拒、并发真的发生
  （峰值 2–3）、帧序号与句子派发序号都按序、一句失败不影响其余、取消收掉在飞任务。
- `uv run pytest -q -c pyproject.toml ../tests/test_voice_client_pool.py` →
  **5 passed**。覆盖：合成与识别各自复用同一个客户端、关闭后不再借用、重复关闭安全、
  `close_voice_adapters` 跳过 None 与不带 `aclose` 的对象。
- 与本片相关的全部文件合跑（实时会话、通话路径、语音流、链式语音、工具注册表、
  能力门、桌面工具、分层、CoreContext、能力目录）→ **130 passed**。
- `uv run ruff check src ../tests scripts` → `All checks passed!`。
- `uv run python scripts/acceptance_smoke.py` → **ACCEPT_SMOKE_OK**（真实装配、
  真实 WS 鉴权与健康读数，关机路径走过新的连接池释放）。

## 5. 诚实清单

- **真机未验**：回声消除、打断到静音、并发合成的实际首音与整段完成时刻都要真实
  Provider 与音频设备。并发只证明结构（同时有几句在飞），不证明某个 provider 的耗时。
- **通话里的工具调用只有端口与泵级读数**：没有在真实 Realtime 服务上跑过一次
  `function_call → 执行 → 回家` 的完整链路，也没有量过回家到下一段音频的间隔。
- **声明的是运行时的工具面，不含批准交互**：`requires_approval` 的工具在通话里传
  `tool_approval=granted`，与文本回合的 dispatch 一致；真正的批准界面属于文本回合
  的既有链路，通话里没有单独的批准弹窗。
- **二进制音频帧没做**：`voice.audio` 仍然走 base64 JSON，比二进制多约三分之一字节。
  改协议要动壳侧接收与协议表面门，单独一片。
- **增量转写没做**：识别仍是整段 multipart 上传；流式 provider 需要新的适配器。
