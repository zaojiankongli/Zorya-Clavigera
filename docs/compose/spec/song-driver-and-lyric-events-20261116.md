# 歌曲段驱动与歌词事件（2026-11-16）

- 状态：**实现完成，验证见 §5**。上游：`singing-g4-20261112.md`（歌声端口、
  曲库、演出推进）、`programme-20261112.md`（分段规则）、
  `gap-implementation-overview-20261112.md` §4 的未接清单（歌词事件、歌曲段的驱动）。
- 本片交付 G4 诚实清单里的两项：`SongPerformance.advance` 接进 IPC 与叠图层
  字幕；「到这一段就去唱这一首」的驱动调用方。整曲清唱；伴奏混音仍在片外。

## 1. 驱动：到这一段就去唱这一首

`application/song_driver.py` 的 `SongDriver` 是副作用型生产者
（`song_performance`，`requires=("song_driver",)`），只在 stage 节奏存在
（陪伴档没有节目单，驱动为 None，心跳解析自然跳过）。每一拍：

| 情形 | 行为 |
|---|---|
| 当前不是 song 段，有演出在跑 | 终止：`song.end(reason="segment_left")`，壳停止播放 |
| 当前不是 song 段，无演出 | 什么都不做 |
| 同一（轮次, 分段）已尝试过 | 不重复启动；拒绝是配置事实，下一轮的 song 段自然重试 |
| 曲库为空 | 跳过，诊断面报 `no_songs` |
| 新的 song 段 | 按轮次轮换选曲（最新在前，`cycles % len`），后台任务整曲一次合成 |

合成拒绝（零 Provider，`DisabledSingingSynthesizer` 一律抛
`singing_disabled`）：安静经过，计 `refused`，诊断面报原因——不发出任何
song 事件，不假装唱。说话已被 `max_sentences=0` 挡在主动开口门外
（`initiative_speaker.py` 的 `programme_break`），驱动与说话路径无需新增互斥。

唱完的时刻是 `SongPerformance.finished_at()`（末行起点 + 6 秒宽限）：发
`song.end(reason="finished")`，写一条 `song_finished` 情节
（`note_event(cycle, kind="song_finished", detail="唱完了《标题》")`，带证据，
轮次键幂等）。这是情节事件继 raid 之后的第二个生产调用方。

## 2. 整曲音频：一次编码，切帧传输

整曲 PCM **一次 base64 编码**，按文本切成帧（`AUDIO_CHUNK_CHARS = 350000`
字符，约 256 KiB 原始字节）经 `song.audio` 送出；壳按 `song_id` 与
`sequence` 拼回整段，`is_final` 后包成**单个** WAV 段进既有播放队列
（`appendUtterance`）。先切字节再逐帧编码会在帧边界插入补位，拼起来的文本
不再是合法 base64；逐帧独立播放会在曲内留下段间空隙——两条都由这个形状避开。

整曲走不了 `asset.get`（8 MiB 上限与「必须被消息行引用」两道门），分帧是
唯一通路。归档走对象仓：`_UtteranceAssetSink.store_song` 以
`owner_type="song"`、`purpose="song_render"` 登记引用，回收指向正确的主人；
归档失败降级为 `asset_id=null`，歌声照常。`song.start` 携带
`accompaniment_key` 供后续混音使用。

## 3. 歌词事件与叠图层字幕

| 事件 | 载荷要点 |
|---|---|
| `song.start` | song_id、title、duration_ms、sample_rate/format、accompaniment_key、started_at、lines（全部歌词与起点）、asset_id |
| `song.audio` | song_id、sequence、audio_base64（整段编码的一部分）、encoding、sample_rate、is_final |
| `song.lyric` | song_id、line_index、text、start_ms（每换一行一条） |
| `song.end` | song_id、reason（finished / segment_left / stopped） |

四个事件名先声明进 `EventType` 再发射（`generate_protocol.py` 重新生成
schema 与 TS 联合；未声明的类型在信封边界被拒）。

壳侧：`useCompanion.apply()` 四个分支维护 `songLyric` 与音频累加器；
新增纯判定 `stream/lyric.ts`（`currentLyric`，与 `subtitle.ts` 共用留白与
截断常数）；`StreamOverlay.vue` 的字幕优先歌词，无歌词时回到说话字幕。
复用现有 `stream-overlay-subtitle` 钩子，钩子账本不动。叠加层不播放音频
（所有权门），整曲由主窗播放。

**让位纪律**：她开口说话（`voice.audio` 带新 run_id）时歌曲让位——播放队列
被既有打断路径清空，歌词字幕收尾（`endedAt`），后续 song.lyric/song.audio
忽略到下一首 `song.start`。判定在所有权门之前，叠加层那扇窗同样看得到让位。
`song.end` 的 reason 非 finished 时主窗 `stopSpeaking()`。

## 4. 装配与诊断

`ctx.song_driver` 登记进 CoreContext 与 LATE_BOUND；关机块在心跳停止后
`aclose()`（取消在途演出并发 `song.end(stopped)`）。`autonomy.status`
增加 `song_driver` 一节：available、歌声档位、active_song_id、counters
（started/finished/refused/stopped/failed）、last_reason。None 表示陪伴节奏
没有节目单，与「配了但拒绝」分开。`STAGE_PROGRAMME` 加入歌回段（5 分钟），
`DEFAULT_SCENES` 加 `song → 歌曲`。

## 5. Verification

`cd core` 下执行：

- `uv run pytest -q -c pyproject.toml ../tests/test_song_driver.py` →
  **14 passed**。真曲库数据库、真情节写入、真对象仓归档；FakeClock 与注入
  sleep 确定性走完整曲；测试用合成器实现歌声端口（确定性 PCM）。覆盖：
  进入 song 段唱完整曲（start/audio/lyric×3/end 逐字）、音频按序拼回整段、
  同段只尝试一次、下一轮再唱、按轮次轮换、空曲库跳过、拒绝时零事件、
  离开分段即终止、唱完写 song_finished 情节（直接数证据行）、归档以 song
  为所有者、aclose 结算、非 song 段不动、帧大小必须为正、生产者登记守卫。
- `uv run pytest -q -c pyproject.toml ../tests/test_stream_overlay.py` →
  **12 passed**（新增 2：叠加层歌词优先的结构断言、歌词判定行为检查
  `shell/e2e/lyric.test.mjs` → LYRIC_OK）。
- `uv run pytest -q -c pyproject.toml ../tests/test_protocol_surface.py` →
  **2 passed**（四个新事件名已声明，TS 联合覆盖）。
- 节目单与浸透合跑（test_programme / test_programme_break /
  test_soak_invariants）→ **20 passed**；歌声端口与曲库
  `test_singing.py` **15 passed** 不变。
- `uv run python scripts/shell_build.py` → **SHELL_BUILD_OK**（17 个 bundle）；
  `uv run python scripts/shell_lint.py` → **SHELL_LINT_OK**；
  `uv run ruff check src ../tests scripts` → All checks passed。
- 负对照三条：① 歌词判定永不撤下 → LYRIC 检查红；② 驱动去掉尝试登记 →
  同段重复启动，用例红；③ 改成逐帧独立编码（帧字节数非 3 的倍数，带补位）→
  拼接后的解码停在第一个补位处，只取回一帧的字节（36001 ≠ 144000），用例红。
  恢复后全绿。

## 6. 诚实清单

- **没有真实歌声合成**：`build_singing_synthesizer` 对任何档位仍退回禁用
  实现；本地 DiffSinger 或云歌声 API 的适配器各自立项。生产里 song 段今天
  安静经过，诊断面报 `singing_disabled`。
- **没有伴奏混音**：壳侧要把歌声与伴奏按同一时钟混播，`song.start` 只携带
  伴奏的键。本片交付清唱。
- **没有真机音画读数**：整曲播放的口型、歌词与音频的相对时序、叠加层像素
  都没有量过；歌词时间轴以 Core 发事件的时刻为准，loopback 时延未计。
- **回复路径没有强制门禁**：song 段里用户回复只受提示词约束，观众回答
  （SORA_AUDIENCE=answer）没有节目单门。已决定（2026-11-16，用户授权按最接近
  人类的方式抉择）：song 段内她持续唱，用户与观众的消息沿用已有的延迟回复
  （deferred）机制等唱完再回应，如同一个人唱完再搭话。加强制门禁触及 R4b
  切片边界，实现另立切片。
- **歌曲长于分段即被截断**：分段边界终止演出（`segment_left`）。已决定（同上）：
  允许已开唱的歌曲跨分段唱完再进入下一段，如同一个人把一首唱完；歌回段
  5 分钟仍是选曲约束（优先选能唱完的整曲）。实现另立切片。
- **没有点歌入口**：选曲是按轮次轮换的声明规则，没有用户点歌命令。
