# 流式语音下行：句子级合成与分帧下行（2026-11-12）

- 状态：**实现完成，验证见 §4**。
- 上游：`docs/plans/2026-11-12-live-presence-plan.md`（R1）、
  `docs/compose/spec/live-baseline-20261112.md`（R0 的基线读数）、
  `docs/spec/voice-architecture-v1.md` §3.1 与 §6。

## 1. 改了什么

R0 的读数说明「她开口」被两条规则同时拖住：壳要等助手气泡 `status=complete`
才发起合成（`shell/src/composables/useCompanion.ts` 的自动朗读 watcher），而
合成端口一次只收一整段文本（`core/src/sora/ports/voice.py` 的 MiMo 适配器）。
两条叠在一起，等于「整段回复生成完，语音才可能开始」。

本片把发声权从壳移到 Core：

| 层 | 改动 |
|---|---|
| L1 端口 | `AudioFrame`；`StreamingSentenceSplitter`（流式切句）；`stream_synthesis()`（有流式接口就多帧，没有就一整段一帧） |
| L4 运行时 | 新增 `sora/runtime/speech.py` 的 `SpeechPipeline`：句子队列 + 单消费者串行合成 + `voice.audio` 分帧发送 |
| L4 运行时 | `RunController` 收一个 `synthesizer`：给了就在 `_emit_bubble_text` 里边到边切句，气泡落定时 flush |
| L5 协议 | 新事件 `EventType.VOICE_AUDIO`（`voice.audio`），TS 类型重新生成 |
| L2 表现 | `sora/presence/voice_style.py`：`voice.speak` 与流式管道共用同一条风格行 |
| 壳 | 订阅 `voice.audio`，按序入播放队列；收到 `speech: "core"` 的消息标记为已朗读，watcher 不再自己合成 |

## 2. 两处必须写清楚的设计

**句子只合成一次。** 壳原来的自动朗读 watcher 会在气泡完成时合成整段文本；现在
Core 已经逐句合成过了。如果两边都跑，同一句话会被请求两次并播放两次。解决方式
是让 Core 在自己的消息事件里带一个`speech: "core"` 标记（终点 delta 与
`conversation.message` 都带），壳见到就把这条记成已朗读。这个标记放在**终点
delta**上，因为气泡完成可能早于它的音频合成完成——把判断放在「音频到了才标记」
会在那段时间里让 watcher 抢跑。

**合成串行，帧序天然有序。** `SpeechPipeline` 只有一个消费者，句子按到达顺序
合成，`sequence` 因此单调递增，壳直接 append 就能按序播放，不需要重排缓冲。
收益是首句最早出声；代价是整段回复的音频总时长按句子数线性叠加（诚实清单里写）。

## 3. 读数

同一段回复、同一套替身延迟，两种驱动方式的对比（REPEATS=3，中位数，毫秒）：

| case | 壳驱动：send→首音 | Core 流式：send→首音 | 差值 |
|---|---:|---:|---:|
| 单气泡、1.2 s 到齐、合成 1125 ms | 3337.9 | 2088.4 | −1249.5 |
| 三气泡、1.2 s 到齐、每段 1125 ms | 2126.2 | 1687.2 | −439.0 |
| 单气泡、1.2 s 到齐、合成 3687 ms | 5907.7 | 4648.5 | −1259.2 |
| 合成 0 ms（只量切句与排队） | 988.1 | 555.0 | −433.1 |

首音提前的正是「等整段文本到齐」那一段：单气泡约 1.2 秒，三气泡约 0.4 秒（三气泡
的第一个气泡本来就短）。合成往返那一段没有变化，因为替身延迟是同一个常数。

## 4. Verification

`cd core` 下执行：

- `uv run python scripts/first_audio.py --json-out dist/first-audio.json` →
  `FIRST_AUDIO_OK`，两张表都是 3 个样本的中位数；取消读数 `call->terminal 6.0ms`、
  取消后落定气泡 0 个。
- `uv run pytest -q -c pyproject.toml ../tests/test_speech_stream.py ../tests/test_chained_voice.py`
  → **23 passed**。覆盖：切句器首句提前释放、极短句并到下一句、批量切句与流式切句
  共用标点表、非流式适配器包成单帧、流式适配器出多帧、管道按序发帧、flush 放行
  缓冲句、cancel 丢弃排队句、合成失败不影响回合、重复 start 被拒、close 后不再收
  文本、以及一条真回合（`RunController` + 替身合成器）断言 `voice.audio` 出现且
  终点 delta 带 `speech: "core"`。
- `uv run pytest -q -c pyproject.toml ../tests/test_architecture_layers.py ../tests/test_protocol_surface.py ../tests/test_omni_voice.py`
  → 与上一项合跑 **51 passed**；分层门与协议表面门（Python 枚举 ↔ TS 联合类型）
  都过。
- `uv run python scripts/shell_lint.py` → `SHELL_LINT_OK`；
  `uv run python scripts/shell_build.py` → `SHELL_BUILD_OK`（26 个 bundle）。
- `uv run ruff check src/sora/ports/voice.py src/sora/runtime/speech.py src/sora/runtime/runs.py src/sora/presence/voice_style.py src/sora/ipc/handlers/voice.py src/sora/app.py scripts/first_audio.py`
  → `All checks passed!`
- `uv run python scripts/verify_tree.py --fast` → **11 步里 10 步绿**（doc_claims、
  shell_lint、shell_build、acceptance_smoke、qq、onebot、sealed_boot、vault、
  eval_all 全过），pytest 那一步红在
  `test_mood_consumers_decide.py::test_every_mood_consumer_declares_which_kind_it_is`：
  风格行搬到 `presence/voice_style.py` 之后，那份「谁读情绪、按现在还是按记录」的
  登记表还指在旧位置。已把登记项移到新函数并写清理由，单独复跑
  `tests/test_mood_consumers_decide.py + test_speech_stream.py` → **16 passed**。
  这条红是门在尽职：新的情绪消费者必须自己声明语义。

## 5. 代码审查

`first_audio.py` 由 `ocr scan` 审过一轮（session `548b812f`），三条发现全部核验为真并
已修复：

1. `_chunks` 按固定长度切分，文本比 delta 数短时实际切片数不等于声明的 `delta_count`，
   各 case 的「1.2 s 到齐」名不副实。改为等分。
2. `stream_end_to_last_bubble_ms` 既没有被任何汇总消费，算式用的还是「首个气泡」并且
   符号相反。整段删除。
3. `cancelled_at` 记在 `cancel()` 调用之前，取消后气泡数的统计窗口起点错位。移到调用
   紧邻处。

`runtime/speech.py` 补跑完成（session `73477820`，5 条，全部核验为真并修复）：

4. **`cancel()` 发出取消后立刻丢掉任务引用。** `Task.cancel()` 只是把取消投递到下一个
   await 点，消费者可能还停在发帧那一步；而 `wait()` 因为 `_task is None` 直接返回，
   既没等到真正的结束，也可能留下 "Task was destroyed but it is pending"。改为保留
   引用，让 `wait()` 真的 gather 到它。
5. **`try` 把发帧也算进「合成失败」。** 壳侧通道断了会被记成 TTS 失败，后面排队的
   句子还会重新合成再对同一个死 sink 发帧。发帧异常单独处理：记 warning 并停止消费者。
6. **`wait()` 清空 `_task` 后 `start()` 能再次通过，但状态没有重置**，之后所有
   `feed()` 都被 `_closed` 静默吞掉。加一个永不回退的 `_started` 标志。
7. **`flush()` 缺少与 `feed()` 对称的「未启动」校验**，句子只会进队列而没有消费者。
8. **队列元素的第三个字段 `_origin` 从未被读取**，收成二元组。

`presence/voice_style.py` 走完一轮（session `0d9d3c85`，3 条，全部修复）：

9. **`pair.get("temperature")` 在生产数据里不存在。** `relationship()` 返回的是
   trust / familiarity / stage / boundaries 等，没有 temperature，于是「关系：亲近」
   这半句永远拼不出来；测试替身返回 `{"temperature": 0.8}` 反而把这个缺口盖住了。
   改用 `familiarity`，测试替身改成真实形状。
10. **`float()` 在 try 之外**：mood 行的值被改坏或为空时会抛 `TypeError`，一路冒到
    `voice.speak` 让整次合成失败。新增 `_as_float` 兜底。
11. **两处 `except Exception` 完全静默**：加 `logger.debug(..., exc_info=True)`。

`ports/voice.py` 走完一轮（session `2afcea54`，5 条，四条修复、一条记录）：

12. **识别协议没有 `mime_type` 参数**，调用处却传了它：`DisabledRecognizer` 抛
    `TypeError` 被吞掉，报错变成 "unexpected keyword argument" 而不是
    `asr_disabled`。协议与禁用实现补上同名参数。
13. **风格合成守卫统一命名为 `synthesize_styled_guard`。**
14. **用 `except TypeError` 探测旧签名**会把适配器内部真实的 TypeError 也当成
    「旧签名」，再发一次有副作用的合成请求。改为 `inspect.signature` 判断。
15. **批量切句不做超长硬切**，一条没有标点的长文本会整段送出去，与流式分句器的
    `max_len` 语义不一致。批量路径先按 `max_len` 硬切。
16. **每次合成新建 httpx 客户端**：连接池与 TLS 会话无法复用，流式路径下每句一次
    握手。这条**没有改**——共享客户端需要一个明确的生命周期归属（谁在关它），
    贸然加一个没人关闭的客户端比现在更糟。记在这里，留给接入真实 Provider 时
    一起做。

## 6. 诚实清单

- 替身合成器是常数延迟；真实 MiMo 的延迟随文本长度与网络变化。首音对比里被消掉的
  那一段是结构性的，与 provider 无关；剩下的合成往返只有换 provider 或改流式接口
  才会变。
- 句子串行合成意味着一条九句的回复要九次往返：三气泡用例的 `send→全部音频` 从
  3347.6 ms 涨到 10711.7 ms。用户听到的是连续语音（合成速度仍快于播放速度），但
  「整段说完」的时刻推后了。要压这一段需要并发合成与按序播放，本片没有做。
- 壳侧播放起点仍以「合成结果返回」计，浏览器音频时钟在 Core 侧不可见；真正出声
  还要加播放准备与设备缓冲。
- 真实设备上的回声、打断与双窗竞争不在本片范围（R2）。
- `voice.speak` 手动朗读路径保留原样：它仍然整段合成，因为按播放键的人不等首句。
- 流式管道的合成失败只写日志，还没有进健康看板；`voice.speak` 那条路径有
  `_voice_health` 上报。这条差异留到 R2 与打断、设备切换一起收口。
- 音频帧走 base64 JSON，比二进制多约三分之一字节。当前每句一帧、24 kHz PCM16，
  一条 20 字的句子约 1 MB 帧；换成二进制通道是后续优化，不是本片的验收条件。
