# 实时在场 R0：首音、断句与打断的基线读数（2026-11-12）

- 状态：**实现完成，验证见 §4**。
- 上游：`docs/plans/2026-11-12-live-presence-plan.md`（实施计划 R0）、
  `docs/spec/voice-architecture-v1.md` §3.1 与 §6、
  `docs/spec/companion-architecture-v2.md` §11.3（测量方法）。
- 本片只增加测量，不改任何产品行为。

## 1. 为什么需要这个读数

`first_token.py` 量的是「用户看到第一个字」，`cancel_latency.py` 量的是取消。
「她开始说话」这个时刻在整棵树里没有读数：壳侧的自动朗读只在助手气泡
`status` 变成 `complete` 之后才发起合成（`shell/src/composables/useCompanion.ts:1573-1613`），
而合成端口是整段返回（`core/src/sora/ports/voice.py:76-79`、`:108-116`）。
两个事实叠在一起意味着：**文本全部生成完，语音才可能开始**。
在没有读数之前，这句话只是一个推断。

## 2. 三个读数与它们的起止时刻

| 读数 | 起点 | 终点 | 由什么决定 |
|---|---|---|---|
| `send_to_first_delta` | 调用 `RunController.send` | 第一个 `conversation.delta`（done=false）到达壳 | 模型首字延迟 |
| `first_delta_to_bubble` | 上一个终点 | 第一个助手气泡 `status=complete` | 现在的架构强制等待：整段文本要先进一个气泡 |
| `bubble_to_first_audio` | 上一个终点 | 第一段合成音频返回 | 合成往返 |
| `send_to_first_audio` | 调用 `send` | 第一段合成音频返回 | 三段之和，也就是「她开口」的时刻 |

`send_to_all_audio` 是整条回复全部可播放的时刻；`send_to_run_end` 是文本侧回合结束的
时刻，单独取，否则它会与 `send_to_all_audio` 重复。`split_ms_total` 是
`split_into_utterances` 的总耗时。

## 3. 测量方法

脚本 `core/scripts/first_audio.py`，形状与 `first_token.py` 一致：多 case、
REPEATS 次、取中位数、`--json-out` 写 `performance-metric` 报告、入口调
`pin_scratch_root_or_force`。

- 替身模型按 `ttft` 与 `per_delta` 流式产出文本，文本里带 `§` 分隔符，
  因此单气泡与多气泡两种形状都能造出来。
- 替身合成器按调用注入固定延迟，参数取自 `core/scripts/mimo_tts_eval.py` 记录的
  MiMo 实测值（短句 1125 ms、长句 3687 ms）。**这里量的是链路结构，不是某一家
  provider 的速度**：换 provider 只换第三个读数，前两个不变。
- 合成在 `conversation.message(status=complete)` 的发射点用 `create_task` 启动，
  与壳侧「气泡落定即朗读」的时机一致，所以首音读数包含真实的并发关系。
- 气泡之间的 1.2 s 停顿（`burst_pause_s`）被显式关掉：它是产品选择的节奏，
  不是链路延迟。留着它，量到的是节奏。
- 取消读数单独一个 case：慢速长回复，拿到第一个 delta 后调用
  `RunController.cancel`，量到回合终止的时间，并数一遍终止后还有没有气泡落定。

## 4. Verification

`cd core` 下执行：

- `uv run python scripts/first_audio.py --json-out dist/first-audio.json` →
  `FIRST_AUDIO_OK`，四次 case 全部产出 delta、气泡与音频段，一次报错都没有。
- `uv run python scripts/perf_all.py --only first-audio` →
  `[  ok  ] first_audio.py ... (53.5s)`、`PERF_ALL_OK`。
- `uv run ruff check scripts/first_audio.py src/sora/performance.py` →
  `All checks passed!`
- `uv run pytest -q -c pyproject.toml ../tests/test_performance_catalog.py ../tests/test_perf_members_can_fail.py`
  → **29 passed**。成员总数从 49 变成 50，`ai-runtime` 的成员表与
  `test_performance_catalog.py` 同步；`test_perf_members_can_fail` 认脚本里的
  `raise RuntimeError` 为「能失败」，不需要进豁免名单。

本机读数（REPEATS=3，中位数，毫秒）：

| case | →delta | →bubble | →audio | send→首音 | send→全部音频 |
|---|---:|---:|---:|---:|---:|
| 单气泡、1.2 s 到齐、合成 1125 ms | 396.2 | 1807.6 | 1133.2 | 3337.9 | 3337.9 |
| 三气泡、1.2 s 到齐、每段 1125 ms | 372.3 | 629.0 | 1124.9 | 2126.2 | 3347.6 |
| 单气泡、1.2 s 到齐、合成 3687 ms | 402.5 | 1811.8 | 3693.2 | 5907.7 | 5907.7 |
| 合成 0 ms（只量切句与排队） | 363.0 | 625.1 | 0.0 | 988.1 | 2211.3 |

取消：`cancel` 调用到回合终止 **6.0 ms**，终止后落定的气泡 **0** 个。

## 5. 读数说了什么

**架构强制的等待是单气泡 1.81 秒、三气泡的第一个气泡 0.63 秒**，也就是
`→bubble` 那一列。它是本次改造要消除的那一段：文字在 1.2 秒里陆续到齐，而合成要
等到气泡落定。把切句时机前移到「第一个句子到齐」就能拿掉它，第一句的合成可以与
后续文本并行。

**合成往返是当前最大的单项**：1125 ms 的短句档让首音停在 3.3 秒，3687 ms 的长句档
让首音停在 5.9 秒。这一段只能在合成侧处理：端口改成流式帧，或者按句并发请求
（MiMo 这类整段返回的 provider，收益来自并发而不是单句内增量）。

**切句本身不是瓶颈**：`split_ms_total` 在 0.01–0.05 ms 量级。

## 6. 诚实清单

- 全部读数来自同进程替身，墙钟在同一台机器上会漂；报告里的毫秒只作记录，
  任何门都不许断言它们。
- 合成延迟注入的是常数，真实 provider 的延迟随文本长度与网络变化。
- 浏览器音频时钟在 Core 侧不可见：`bubble_to_first_audio` 的终点是「合成结果返回」，
  不是「扬声器出声」。真正出声还要加播放准备与设备缓冲，这一段没有读数。
- `cancel_call_to_terminal` 量的是 Core 侧终止，壳侧清空播放队列与网络请求中止
  不在这个读数里，归 R2。
- 断句延迟这里量的是 `split_into_utterances`，它只处理已经到齐的文本；
  流式切句的延迟要等 R1 落地后才有读数。
