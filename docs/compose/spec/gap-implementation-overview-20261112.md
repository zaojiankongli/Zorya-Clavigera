# 十项差距的实施总览（2026-11-12）

- 状态：十项已交付。交付状态只在 `docs/spec/sora-overall-plan.md` §11.11 维护，
  本文只保留逐片的切片文档与门禁读数索引。
- 上游：`docs/plans/2026-11-12-neuro-gap-solutions.md`（差距分析与依赖顺序）。
- 每一片的详细报告见各自的切片文档；每一处未验与未做的部分记在那些文档的诚实清单里。

## 1. 各片的切片文档与门禁读数

| 差距 | 切片文档 | 该片门禁 |
|---|---|---|
| G6 输出过滤 | `output-filter-and-stage-pacing-20261112.md` | `test_output_filter.py` 14 passed |
| G9 节目单与话题线 | 同上 | `test_programme_prompt.py` 3、`test_hourly_cap.py` 6、`test_topic_thread.py` 16 |
| G2 语音工具与并发 | `realtime-voice-g2-20261112.md` | `test_speech_concurrency.py` 6、`test_voice_client_pool.py` 5 |
| G1 执行器与感知 | `desktop-executor-channel-20261112.md`、`game-agent-20261112.md` | `test_desktop_executor_channel.py` 11、`test_perception.py` 15、`test_perception_producer.py` 5、`test_game_agent.py` 12 |
| G3 弹幕接入 | `audience-channels-g3-20261112.md` | `test_twitch_chat.py` 21 |
| G7 观众记忆 | `viewer-memory-g7-20261112.md`、`viewer-note-production-wiring-20261116.md`、`live-story-driver-20261116.md` | `test_viewers.py` 13、`test_viewer_weighting.py` 6、`test_live_story.py` 9、`test_viewer_note_wiring.py` 8、`test_live_story_driver.py` 9 |
| G5 推流管线 | `broadcast-g5-20261112.md` | `test_broadcast.py` 23、`test_broadcast_sync.py` 7、`test_broadcast_alerts.py` 12、`test_stream_overlay.py` 12（含字幕与歌词） |
| G8 形象表现力 | `presentation-g8-20261112.md` | `test_mood_to_emotion.py` 25、`shell/e2e/moodFace.test.mjs` |
| G4 唱歌 | `singing-g4-20261112.md`、`song-driver-and-lyric-events-20261116.md` | `test_singing.py` 15、`test_song_driver.py` 14 |
| G10 多角色联动 | `link-peer-g10-20261112.md` | `test_link_peer.py` 12 |

## 2. 全量测试

```text
cd core; uv run pytest -q
4975 passed, 10 skipped, 2 warnings in 1141.05s (0:19:01)
```

（2026-11-12 当轮读数；当前全量读数在路线图 §12 维护。）

同轮的其余门禁：`ruff check src ../tests scripts` → All checks passed；
`doc_claims.py` → DOC_CLAIMS_OK（65 个迁移项）；`shell_lint.py` → SHELL_LINT_OK；
`shell_build.py` → SHELL_BUILD_OK（29 个 bundle）；`acceptance_smoke.py` →
ACCEPT_SMOKE_OK。

## 3. 结构门禁要求的同步项

这一轮新增了五张表相关的一次迁移与三处新模块，各自都过了一道门：

| 门 | 这一轮触发的内容 |
|---|---|
| `test_architecture_layers.py` | 新模块只向同层或更低层 import |
| `test_core_context_contract.py` | 新增 `ctx` 属性全部登记在 `LATE_BOUND`，各带理由 |
| `test_ddl_single_source.py` | `songs` 的建表只有一处声明 |
| `test_adr_tables.py` | `songs` 与 `audience_identities` 登记进 ADR §5 |
| `doc_claims.py` | 迁移计数 63 → 65 在两处同步 |
| `test_gateway_error_text_covers_codes.py` | 新增错误码在壳侧文案表里有中文句子 |
| `test_shell_testid_inventory.py` | 新增钩子归桶，账本数字同步 |

## 4. 全局未验与未做

以下各条分散在各片的诚实清单里，这里集中列出：它们共同的形状是需要真实设备、
真实 Provider 或真实对端才能量到，各片代码本身已经写完。

- **没有真实 Provider**：歌声合成、实时语音（Realtime WS）、Omni 通话、TTS 与识别都
  只有端口与适配器形状，零 Provider 纪律下没有对任何真实服务发起过请求。
- **没有真实硬件**：原生执行器（键鼠与截屏）、感知循环、叠图层像素渲染、麦克风。
- **没有真实对端**：OBS 的握手与请求只对内存假对端跑过；Twitch 只对脚本化行跑过，
  没有连过真实 IRC；联动通道没有起过两个实例。
- **没有真实模型资产**：Live2D 的四个新情绪参数名按模型已有名字挑选，幅值是估计值，
  没有在带 GPU 的机器上看过实际画面。
- **若干生产调用方尚未接**：直播情节的显著事件还差「游戏胜利」一类
  （随游戏代理接入）；感知候选的消费点属内容工作（把屏幕内容变成一次主动开口，
  见 `app.py` 的 perception_capture 生产者注释），另立项。已接的各处：观众识别
  写入（Twitch、OneBot、官方 QQ）见 `viewer-note-production-wiring-20261116.md`；
  直播情节的分段边界、raid 与唱完一首歌见 `live-story-driver-20261116.md` 与
  `song-driver-and-lyric-events-20261116.md`；歌词事件与歌曲段驱动见
  `song-driver-and-lyric-events-20261116.md`；播出推进与警报已注册为生产者，
  由自主心跳驱动（边界：自主默认关时不运行），见 `broadcast-g5-20261112.md` §13，
  接线由 `tests/test_broadcast_wiring.py` 钉住。
