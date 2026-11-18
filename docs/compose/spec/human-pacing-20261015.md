---
feature: human-pacing
status: implemented
updated: 2026-11-17
implementation-baseline: 7d22e07
implementation-state: verified-full-suite
---

# 按人来做：作息慢回、打字节奏、不必每条都秒回

使用者在 2026-10-15 对「感觉还是差点意思」给出的答案是四个字：
**「就是按照人来做 能明白吗？」**——她要的不是更多功能，而是**一个有自己时间线
的人**：你发的消息进入的是她的生活，不是触发一次接口调用。当面把它分成四块
行为（永远秒回 / 每条必回每次一大段 / 没有「过后自己想起来」 / 回复零延迟），
使用者选择 **D：A→B→C 全做**——A 作息慢回、B 打字节奏 + 分条、C 不必每条都秒回。

A 直接长在上一片 `deferred-reply-20261015.md` 的骨架上（队列、交付、触发三条
全复用），只把「什么时候算不方便回」从「用户显式说她忙」扩展到**她自己的作息**；
B/C 是新机制：回复可以分成几条先后发出，慢的那几条要等她的节拍。

相关约定：`companion-life-slice` 的作息与 override；`deferred-reply-20261015.md`
的停车/交付契约；`persona/registry.py` 的 SELF_LIFE「我不一直在：这台机器打开我、
跟我说话，我才在这段对话里」；`desktop-companion-revival.md:208`「后台活动中用户
开口 → 立即让出交互优先级」（**这条决定 C 的边界**，见 §3.3）。

## 1. 需求原话

- 「就是按照人来做 能明白吗？」（2026-10-15）
- 选项 D 原文：A 作息慢回（睡觉/休息时段不秒回，按她的作息在醒来后交付；白天回复
  也带自然停顿）、B 打字节奏 + 分条（先显示「正在输入…」，回复分成 1–3 条短句、
  间隔几秒依次出现，长度随她的状态变化）、C 不必每条都秒回（她可以晚一点再回、
  可以只回一句、可以当时没回过后自己想起来）。

## 2. 现状读数（改动前，基线 `7d22e07`）

- `presence/companion_life.py::derive_life_state` 只产出 `phase / summary /
  override / override_note / override_until`；作息（working / overtime /
  resting / off_duty）**对回复时机零影响**。上一片之后，收消息路径只认显式
  `busy` override：凌晨三点她照样秒回，周末也一样。
- `runtime/runs.py::_run_stream_body` 一条流 → 一条 assistant 行 → 一个气泡；
  从第一个 delta 到 `done` 中间没有停顿，也没有「她在打第二句」的中间态。
- `persona/registry.py::STYLE_TEXT` 只说「想说的不止一件事时分成 2~3 个自然段，
  段与段之间空一行」——本质还是一封信，而不是几条消息。

## 3. 契约

### 3.1 A 作息慢回（复用上一片的停车/交付）

- `LifePhase` 新增两个带默认值的字段 `hold: str | None`、`hold_until: str | None`；
  新增纯函数 `reply_hold(phase) -> tuple[str, str | None] | None`。
- **显式 busy override** → `hold=HOLD_BUSY`，`hold_until=override_until`
  （没设到期就是 `None`——**不发明一个结束时间**）。休假 / 病假 / 事假
  **不是 hold**：那是「今天不在工作时段」，不是「不能回」。后加的两种例外
  （life-schedule 片）：`workday`（今天照常上班）**不替换时钟**、只取消周末
  分支，`overtime`（今天加班）替换时钟且**没有 hold**——她只是晚，不是不在。
- **按作息**：本地时刻落在 `[工作开始, 工作结束 + 5h)` 之外（含周末）→
  `hold=HOLD_RESTING`，`hold_until=` 下一个工作日开始（用她自己的 `HH:MM`）。
  下班后的 5 小时尾巴保留在可回范围内（`overtime` 是「还在收尾」，不是不在）。
- 停车语义与上一片完全一致：只是决定「什么时候交给她」；用户消息立刻可见、
  **和平常发出的消息长得一样**（不显示任何「收到了」标记——等的就是她回），
  交付仍是一条一条带 `[MM-DD HH:MM]` 时间戳、不合并文本。
- 交付触发不变：清理 override、30 秒 pump、启动一次、下一次自由发送。
- **词汇纪律**：不发明身体（不写「睡 / 醒」），只写「不在 / 回来看到」——
  与 SELF_LIFE 的「我不一直在」同一套语言。`tests/test_reply_hold.py` 用源码
  fence 把这条固定。

### 3.2 B 打字节奏 + 分条

- **提示词**（`persona/registry.py::STYLE_TEXT`）：想说的不止一件事时分成 1~3 条
  短消息，一条说一件事、每条一两句；两条之间**单独占一行写一个「§」**，
  对方会看到它们分成几条先后发出来；**「§§」** = 有的话想隔一会儿再说。
  另加「不必把话说全…能一两句说完就一两句」（C 的风格半边）。
  `assemble_system_prompt` 的签名不变（`test_prompt_stability.py` 会把加参数
  当作一次提示词失效事件）。
- **运行时**：`RunController` 新增 `burst_pause_s=1.2`、`burst_long_pause_s=8.0`；
  分条在 QQ 上也逐条到达（网关出站带 `reply_bubbles`、适配器逐条发出，
  见 `qq-humanlike-outbound-20261117.md`）；**2026-11-17 起分条目标是
  「不止一件 → 分成 2~3 条」**（原「1~3 条」，把多件事挤进一条也算没分条）；
  模型文本先过 `_burst_feed`：`_BURST_SPLIT_RE` 切出 `§` / `§§`，
  分隔符可能是跨 chunk 的（半截尾巴用 `_BURST_HOLD_RE` 扣住，形状像标记的
  残片在收尾时被丢弃，**标记本身从不写磁盘、不进气泡**）。
- 每条气泡是**一行 assistant 消息**：下一条先插一条空内容的 `streaming` 行并
  发 `conversation.message`（壳显示「正在输入…」），等完她的节拍
  （`§§` 用长停顿；节拍从气泡出生起算）才开始填字。壳的 delta/message 处理
  都是按 id 原位更新，无需新增事件类型。
- **单条路径字节级不变**：没有分隔符时 `burst["id"] == assistant_msg`、
  `text == assembled`、`splits == 0`，证据行内容与旧路径逐字节相同
  （`test_model_failure_semantics.py` 的 run-deadline 断言依赖这一点）。
- 证据仍只有**一条** `assistant_turn`：气泡之间用换行连接（`complete_run`
  新增可选 `evidence_content`，只在分过条时传入，trailing 分隔符不留空行）。
- 终端路径（超时 / 取消 / 错误）都落在**当前气泡**上，`run_state` 的
  `message_id` 用它；壳按 `run_id` 收拢仍在 streaming 的气泡，所以后发的
  气泡也会被正确收尾。
- **语音**：同一次 run 的连续气泡按顺序排队播（`lastSpokenRunId` +
  `speakUtteranceQueue(..., append)`），不再后一条清掉前一条的队列。

### 3.3 C 不必每条都秒回

- **风格半边**：不必把话说全、可以先回一句，细节留到以后自然想起来再说
  （已并入 §3.2 的提示词）。
- **机制半边**：`§§` = 「隔一会儿再补一句」（B 的长停顿变体）；
  忙碌 / 作息停车 + 30 秒 pump = 「当时没回、过后自己想起来」（上一片）。
- **明确不做**：不让她的后台活动压住用户的消息。`desktop-companion-revival.md:208`
  写着「后台活动中用户开口 → 立即让出交互优先级」——所以 C 不引入任何
  「她在忙自己的事，先把用户的话放一放」的机制；「慢」只来自作息与节拍，
  不来自她跟用户抢优先级。

### 3.4 不做的边界

- 不合并用户消息文本（使用者上一片已明说「很难合并就是了」——本片交付时
  仍是一条一条列）。
- 不改 `conversation_send` 的公开形状；ack 仍只多一个 `reason`（壳不再记住或显示它）。
- 不新增事件类型、不新增表、不新增迁移。
- 不给提示词注入任何实时时钟（`test_prompt_stability.py` 固定）。

### 3.5 文字回合开窗（2026-11-17 使用者决定）

使用者原话：「这个我觉得可以做，但是等待窗口得缩小一点。例如 2-3秒」。

她空闲、收到的是纯文字（无附件）时，这条回合不立刻开跑，先停一小段时间：
消息照常入库并可见，与停顿同款渲染、不给任何标记；同会话随后到达的消息
经由既有停车队列折叠进同一个回合一起回答；到点仍无后续，由既有
`flush_deferred` 的批交付路径自己投出去。

- **长度**：环境变量 `SORA_TEXT_WINDOW_S`，默认 **2.5 秒**（2–3 秒的中值），
  设为 0 即关闭；非法值按关闭处理，不发明一个延迟。`SORA_PACING=off`
  时整体跳过（停顿与开窗同属「她有自己的时间线」，两套开关各管各的）。
- **范围**：只对纯文字消息生效，带附件的消息从来不停；窗口判定的位置在
  停顿之前，同一次发送里两条规则都命中时只有窗口这条停。
- **装配**：窗口随网关启用而开，桌面壳默认不开（桌面打字是刻意的一次
  动作，开窗只会白白变慢）；渠道在装配时仍可显式设 0 关掉。
- **发言权占用**：窗口期占住会话的发言权，主动开口闸门读到的仍是「有回合
  在跑」的语义；窗口由一条到点即投的任务收尾，收尾失败只留日志。

用例见 §4 的 R11。

## 4. 需求 → 用例

| # | 要求 | 用例 |
|---|---|---|
| R1 | 夜里（工作窗口 + 5h 尾巴之外）不秒回，天亮按她的上班时刻交付 | `test_reply_hold.py::test_night_hours_hold_messages_until_the_next_workday`、`::test_night_message_waits_then_lands_in_the_morning_turn` |
| R2 | 工作时段 / 收尾时段不拦 | `::test_workday_and_overtime_do_not_hold`、`::test_free_send_while_held_still_parks` |
| R3 | 周末按自己的作息（白天不拦、凌晨拦） | `::test_weekend_keeps_its_own_hours` |
| R4 | busy override 仍是 hold 且不发明结束时间；其它 override 不是 hold | `::test_busy_override_holds_without_inventing_an_end`、`::test_other_overrides_are_not_holds` |
| R5 | 词汇纪律（不发明身体）与壳文案 | `::test_hold_vocabulary_stays_about_presence` |
| R6 | `§` 分条：两条消息、两个气泡、一条证据 | `test_reply_burst.py::test_a_separator_splits_the_reply_into_bubbles` |
| R7 | 分隔符跨 chunk 也切得开、标记不写磁盘 | `::test_a_separator_split_across_chunks_still_splits` |
| R8 | 节拍：下一条要等（`§` 短、`§§` 长） | `::test_the_next_bubble_waits_her_beat`、`::test_the_long_marker_takes_a_wider_pause` |
| R9 | 单条回复逐字节不变；尾随分隔符不留空气泡 | `::test_a_reply_without_separators_is_one_message`、`::test_a_trailing_separator_does_not_leave_an_empty_bubble` |
| R10 | 壳：等待提示（会话名下一行，不是占位气泡）/ 语音按顺序排队 | `test_reply_burst.py::test_the_shell_shows_no_loading_bubble_while_a_reply_is_still_being_typed`、`::test_the_shell_plays_bubbles_of_one_run_in_order` |
| R11 | 开窗：纯文字先停一小段、附件紧随合成一次回答、到点自己投出、off 关闭 | `tests/test_text_window.py::test_a_bare_text_turn_waits_its_window_then_delivers`、`::test_a_later_attachment_folds_into_one_turn`、`::test_the_window_is_off_unless_wired` |

回归面：`tests/test_deferred_reply.py`（15 条，含两处壳字面量）、
`tests/test_conversation*.py`、`tests/test_life*.py`、`tests/test_copresence*.py`、
`tests/test_activity_autonomy*.py`、`tests/test_active_run_protocol.py`、
`tests/test_restart_recovery.py`、`tests/test_model_failure_semantics.py`、
`tests/test_omni_voice.py`、`tests/test_prompt_stability.py`、`tests/test_ipc_dispatch.py`。

## 5. 风险与未做

- **本次写入环境没有 shell 工具**：pytest / ruff / `shell_build.py` / e2e /
  `perf_all` 均**未跑**，全部结论来自静态核对。必须在本地补跑（命令见 §6）。
- 长停顿会拉长一次 run 的开着时间；停顿期内用户再发消息会取消该 run，已发出的
  气泡保持 complete、当前气泡显示「已停止」——这是既有语义，未改。
- 分条依赖模型遵守「§」约定；不遵守就退化成单条，不会出错。
- 夜间 hold 的判定用的是她自己的工作窗口（默认 09:00–18:00 + 5h）；用户改了
  `companion-life` 的工作时间，慢回窗口跟着改。

## 6. 实现记录

| 文件 | 改动 |
|---|---|
| `core/src/sora/presence/companion_life.py` | `HOLD_BUSY`/`HOLD_RESTING`/`_DAY_TAIL_MIN`；`LifePhase.hold/hold_until`；`_next_day_start`；`reply_hold`；`derive_life_state` 先算作息窗口再判 override，每个分支都带 hold |
| `core/src/sora/runtime/runs.py` | 停车块改用 `reply_hold`，ack/事件带 `reason`；`flush_deferred` 用 `reply_hold` 把关；组合文本引导句改为不指定原因；流式分条（`burst` 状态 + `_emit_bubble_text`/`_close_bubble`/`_burst_feed`/`_burst_flush_tail`/`_final_bubble`），四条终端路径落当前气泡；`burst_pause_s`/`burst_long_pause_s` |
| `core/src/sora/application/conversation.py` | `complete_run` 新增可选 `evidence_content`（分条时证据用整轮文本） |
| `core/src/sora/persona/registry.py` | `STYLE_TEXT`：§/§§ 分条规则 + 「不必答全」；**补跑时按预算瘦身回 240 字符**（见 §7） |
| `core/src/sora/persona/dialogue_eval.py` | `persona_style_contract_ok()` 由「2~3 个自然段」改为按 `STYLE_CONTRACT_MARKERS` 判定新契约（可证伪） |
| `shell/src/composables/useCompanion.ts` | 停车行与已发出的行同样渲染（`deferred` 不再是显示状态）；同 run 气泡语音排队（`lastSpokenRunId` + `append`） |
| `shell/src/components/ChatPane.vue` | 状态条只在她的消息上：「正在输入…」/「正在回应」两态；**2026-10-19 起按使用者要求改成 QQ 式**：会话里不再放占位气泡，等待提示移到会话名下的 `conversation-typing` 一行，那两个字符串从面板移除（`test_chat_qq_style_bubble.py`） |
| `tests/test_reply_hold.py` | 新增 **8 条**（A：作息矩阵 + 夜间停车/晨间交付 + 词汇 fence） |
| `tests/test_reply_burst.py` | 新增 9 条（B/C：分条、跨 chunk、节拍、长停顿、单条不变、尾随分隔符、行内标记不露给读者、壳两处 fence） |
| `tests/test_reply_pacing.py`（新） | 14 条（`ReplyPacing` 的硬币语义：忙时可回、闲时也可能慢；profile 两侧各一条） |
| `core/src/sora/presence/reply_pacing.py`（2026-11-17 追加） | `TEXT_WINDOW_REASON`、`DEFAULT_TEXT_WINDOW_S`/`TEXT_WINDOW_MAX_S`、`text_window_s()`（开窗长度解析） |
| `core/src/sora/runtime/runs.py`（2026-11-17 追加） | 开窗：`text_window_s` 构造参数；`_send` 停车闸门之前的开窗块（纯文字先停一小段、可见 deferred 行、到点任务经 `flush_deferred` 批交付）；折叠交付时释放占用；`WINDOW_OCCUPANCY_MARKER` 让 `active_run_for` 在窗口期报占用 |
| `core/src/sora/app.py`（2026-11-17 追加） | 随网关启用解析开窗长度并注入（桌面壳网关默认关，不开窗） |
| `tests/test_text_window.py`（新，2026-11-17） | 3 条（开窗等待自交付 / 附件折进一次回合 / 未接线逐字节不变 + env 解析） |
| `core/src/sora/presence/reply_pacing.py`（2026-11-17 追加） | `TEXT_WINDOW_REASON`、`DEFAULT_TEXT_WINDOW_S`/`TEXT_WINDOW_MAX_S`、`text_window_s()`（开窗长度解析） |
| `core/src/sora/runtime/runs.py`（2026-11-17 追加） | 开窗：`text_window_s` 构造参数；`_send` 停车闸门之前的开窗块（纯文字先停一小段、可见 deferred 行、到点任务经 `flush_deferred` 批交付）；折叠交付时释放占用；`WINDOW_OCCUPANCY_MARKER` 让 `active_run_for` 在窗口期报占用 |
| `core/src/sora/app.py`（2026-11-17 追加） | 随网关启用解析开窗长度并注入（桌面壳网关默认关，不开窗） |
| `tests/test_text_window.py`（新，2026-11-17） | 3 条（开窗等待自交付 / 附件折进一次回合 / 未接线逐字节不变 + env 解析） |

## 7. Verification（2026-10-16 补跑）与两处真缺陷

本片原先停在「code-complete; local gate run pending」（写入时环境没有 shell）。补跑时抓出
**两处真缺陷**，均已修并固定：

### 7.1 提示词变长把用户记忆挤出了窗口（本片引入的回归）

`STYLE_TEXT` 当时从 242 字符长到 **367**（+125 字符 ≈ +78 tokens）。静态 persona 与
「用户记忆事实」共用同一个 context window，于是评测里
`runtime_context_budget["profiles"]["stress"]["context_recall"]` 从 **1.0 掉到 0.9667**，
LIFE-04 转红——**她多说了几句，就记不住用户说过的事**。这正是仓库纪律
「required 上下文项的每个字节都参与预算竞争」的反面案例。

修法不是改测试常量（`test_cognitive_commit.py` 的 `tight=175`、`test_runtime_context_trace.py`
的 budget 180 **一字未动**），而是把文本压回 **240 字符**（比 HEAD 基线 242 还少 2），
同时保住三条产品承诺：`先接住情绪`、`§`/`§§` 分条、`不必把话说全`。修后
`stress.context_recall` 回到 **1.0**。作者实测的硬上限：LIFE-04 要求
`len(STYLE_TEXT) ≤ 244`（offline base 119 token + policy 29 + CRITICAL fact 27 = 175），
246 字符会差 1 token 差掉 LIFE-04——**「还原成 242 就够」不等于「≤259 都够」**。

### 7.2 四个分条/停车测试文件是 flaky 的（`ORDER BY created_at, id` 用随机 UUID 兜并线）

复跑时 `test_reply_burst` 约 **7/10** 失败、`test_reply_pacing` 4/8、`test_deferred_reply` 4/8、
`test_reply_hold` 1/8。根因：`created_at` 是微秒精度、同一轮两行常落同一微秒，而次级键
`id` 是**随机 UUID4** → 读序随机（失败表现是「两个气泡顺序读反」）。其中
`application/conversation.py::deferred_messages` 是**生产代码**（停车消息的真实交付队列），
同样的问题会让用户的停车消息**交付顺序随机**——已一并改为 `ORDER BY created_at, rowid`
（`rowid` 才是「到达顺序」的准确表达）。修后四个文件各连跑 **10 次 = 410 次执行全绿**。

### 7.3 复核（2026-11-15）

三处用例数按代码更新：`test_reply_burst` 8→9（新增「行内标记不露给读者」）、
`test_reply_pacing` 12→14、`test_deferred_reply` 12→15（后者见该片自己的记录）。
R10 的壳侧行为在 2026-10-19 由使用者要求改成 QQ 式：会话里不放占位气泡，等待提示是会话名下
的一行（`App.vue` 的 `data-testid="conversation-typing"`）；用例随行为改名，原字符串
「正在输入…/正在回应」已从面板移除。四文件复跑 **46 passed**。

### 7.5 开窗追加验证（2026-11-17）

开窗（§3.5）落地时的读数：`tests/test_text_window.py` **3 passed**；
`test_reply_burst` + `test_reply_hold` + `test_reply_pacing` + `test_deferred_reply` +
`test_text_window` 五文件 **51 passed**；ruff 全范围绿。真实装配走
`verify_onebot_channel.py` 全绿（日志 `text window s=2.5`，渠道默认开、桌面壳
默认不开）。渠道契约文档同步为 `desktop-channel-gateway.md`。

### 7.6 门

| 门 | 命令（`core/` 下） | 读数 |
|---|---|---|
| 分条/停车四文件 | `uv run python -m pytest -c pyproject.toml -q ../tests/test_reply_burst.py ../tests/test_reply_hold.py ../tests/test_reply_pacing.py ../tests/test_deferred_reply.py` | **46 passed**（2026-11-15 复核；原记录为 41，三处用例数已按代码更新） |
| 全量 | `uv run python -m pytest -c pyproject.toml -q` | **2493 passed / 9 skipped / 3 xfailed / 0 failed**（458.19s） |
| lint | `uv run ruff --version` → `ruff check src ../tests scripts ../scripts` | **0.16.8**（== `uv.lock`）；`All checks passed!` |
| 壳构建 | `uv run python scripts/shell_build.py` | `SHELL_BUILD_OK`（exit 0） |
| 浏览器 e2e（**六条全跑**） | `uv run python scripts/e2e_{memory,appearance,ui,life_project,model_failure,copresence_shared}.py` | 13 / 11 / 9 / 12 / 7 / 8 步全部 PASS，各自 `*_OK` |
| 验收烟测 | `uv run python scripts/acceptance_smoke.py` | `ACCEPT_SMOKE_OK` |

`acceptance_smoke.py` 已补跑：`ACCEPT_SMOKE_OK`（READY / HEALTH / AUTH / BAD_AUTH / STDIO_ISOLATION 全过）。

**未跑（如实记录，不冒充）**：`perf_all.py` 完整 25 步、`eval_all.py`、`cargo test`、
真机/真模型/签名/冻结。产品默认仍是 `ReplyPacing.human()`（`holds=True`）；e2e/soak/gateway
里固定 `SORA_PACING=off` 只为**时间无关性**，停车路径另有三处专门覆盖
（`test_reply_hold.py` / `test_deferred_reply.py` /
`test_gateway.py::test_parked_message_is_accepted_deferred_not_interrupted`），不是把产品行为关掉。

### 7.4 跑 e2e 才发现的第三处回归：390px 窄屏发送按钮被导航栏盖住

本片改了 `ChatPane.vue` 的状态条与 `useCompanion.ts` 的气泡语音排队，e2e 是必须跑的——
跑起来当场红了 `e2e_memory` 与 `e2e_appearance`：390×844 下 `button.send-button`
被底部 `nav-rail` 拦截，`appearance.e2e.mjs:211` 的
「mobile send button must be above navigation」断言失败。

**因果隔离**：把 `CompanionLifeCard.vue`（her-day / life-schedule 两片加的「她今天」与
例外按钮排）临时换回 HEAD 版本 → `e2e_memory` **13/13 全绿**；换回工作区版本立刻复现。
实测关键数字：`send 底部 = 724 + 卡高`，`nav 顶部 = 783` → 卡必须 ≤59px，而
**HEAD 的卡是 58px，旧绿只赢了 1px**。根因是上一片为「空态开场建议」加的
`.chat-log { min-height: 176px }` **无条件**生效，把 composer 固定在 log 末尾。

修法两处协同（见 `mobile-390-starter-clipping-20261013.md` 的既有教训——落在持有元素的组件里）：
卡片 ≤700px `max-height:56px` + 内部滚动（卡从此不能移动 composer），并把 176px 下限用
`@supports selector(:has(*))` 限定到它真正保护的**空态**。修后 390/430/480 三档
`sendAboveNav=true`、clearance **+11px**（HEAD 只有 1px），开场 chips 仍在 log 内。
未动 `App.vue`、未动任何断言、未删任何控件。**遗留**：`390×700` 仍不成立，是 `App.vue`
既有高度公式的问题（HEAD 同样不成立），非本片引入。
