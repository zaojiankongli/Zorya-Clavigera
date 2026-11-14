# open-code-review 复审 89 条发现处置（2026-11-07，续 11-12 扫描）

审查：`ocr review --model deepseek-v4.1-flash --concurrency 8 --timeout 40`，
原始发现 `output/ocr-findings-20261112.md`（85 文件，89 条；5 组请求超时
未完成——runtime 大文件组、capability 组、gateway 组、IPC handlers 组、
presence 组由本轮人工逐条核验补上）。纪律同前：只改核验为真的问题，
误报保留证据，真但延后的留档。

## 本轮核验为真并修复（按文件）

**Core：**
- `health.py` + `runtime/runs.py`：视觉健康改用**独立部件名 `vision`**
  （PARTS 增补）。原状是同一回合里「视觉失败 `report_failure("models")` →
  文本流成功 `report_ok("models")` 立即清零」，视觉的连续失败在健康看板
  上被文本模型的成功掩盖，永远达不到阈值。
- `runtime/runs.py` `_vision_note`：注记句序按**发图顺序**对齐——原实现
  「先全部缓存命中、再按 uncached 追加」，缓存命中项被前移，「第几张图」
  与句子对应关系会张冠李戴。改为按 images 槽位维护 `descriptions` 列表。
- `runtime/runs.py` `_vision_note` docstring：写回位置 `media_assets[].alt`
  → `media_assets[].seen`（实现只改 `seen`，不动发送方的 `alt`）。
- `runtime/runs.py` `_vision_note`：端口对象存在但 `profile_id is None`
  时按未配置处理（`not profile_id`），不让 None 走进真实 describe。
- `runtime/runs.py` `_tool_message_content`：截断分支的预览从
  `str(result)`（Python repr，单引号/True/None）改为 `json.dumps`，与
  正常分支同一 JSON 形态。
- `runtime/runs.py`：prompt cache 记账从「每个 usage chunk」挪到**每轮一次**
  （轮尾 finally、与 `_settle_chat_request` 同一份账）——部分网关一轮发
  多个 usage chunk，按 chunk 计数把「轮次比率」读成「chunk 比率」。
- `runtime/runs.py` `publish_turn_observation` 的 counters：排除 bool
  （`isinstance(True, int)` 为真）且固定键 `stages` 后置胜出，trace 里
  真有同名计数器时不再被覆盖语义。
- `runtime/turn_observation.py`：观察者异常补 `logger.warning(..., exc_info=True)`
  （原状只计数不留任何痕迹，与 docstring「the defect is findable」不符）；
  两处 docstring 与实现对齐（模块级「测试会拒绝自由文本」的说法、
  `publish_turn_observation` 的 Never raises 收窄到构造期）。
- `presence/rhythm.py`：profile 缓存条目带上**学习窗口起点**——TTL 内跨日
  （或调用方换 `now`）时窗口样本已变，必须重算；窗口下界微秒取
  `999999`（字符串比较下无微秒的 `:00+00:00` 排在同秒带微秒行之前，
  会漏掉边界秒的消息；补到最大是保守包含）。
- `gateway/service.py` `_settle`：返回值从 `bool` 改三态
  `"ok"/"failed"/"cancelled"/""`——原状 `run_status == "error"/"cancelled"`
  也返回 True，失败投递被 `report_ok("gateway")` 清零，与注释
  「None = 既没成功也没失败」正好相反。健康上报按真实结算结果。
- `gateway/adapters/media_fetch.py`：`trust_env=False`（环境代理会让
  「IP 全局可路由」的前提被代理绕过，SSRF 门失效）；3xx 拒绝
  （`follow_redirects=False` 时拿到的是重定向页本身，存成图片只会喂给
  视觉模型垃圾字节）；DNS 解析加 5s 上界（`asyncio.wait_for`，超时映射
  `dns_timeout`——共享线程池被占满的代价不该由一条恶意主机名决定）。
- `application/diary.py` `_reflections_today`：`fromisoformat` 脏行容错
  （一条历史脏行原先会让当天整篇日记失败），与同文件其它读口同一等级。
- `application/initiative_speaker.py` `_is_repeat`：长度扩展阈值
  `_REPEAT_EXPANSION_RATIO = 1.5`——短句被显著加长（带了新内容）是扩展句，
  按 containment 拦下会把「今天有点累」到「今天有点累，我先睡了」的新信息
  一起吞掉。
- `ipc/handlers/memory.py`：日期载荷错误码 `bad_request`（专指信封格式）
  → `invalid_request`，消息体按仓库约定保留诊断原文。
- `ipc/handlers/voice.py`：空 segments 不再记为 TTS 失败——空队列是请求侧
  空载荷，连续空文本调用会把看板上的 voice 推成 failing 误报。
- `ipc/handlers/autonomy.py`：`would_report()` 返回值先 `isinstance(would, dict)`
  再合并（None/非 dict 时 `update` 抛 TypeError 被吞，`silence` 在而
  `would`/`mode` 缺失，形状不稳定）；`initiative.mode.set` 只取读数键
  `would`，删掉重复写 `report["mode"]`，将来 would_report 多出的键不许
  悄悄混进 set 的回包。
- `app.py` 空闲谷巩固：**尝试过就记日**（`induct_day` 移到归纳调用之前）。
  原状只在成功后写，谷内一次持续异常会让每 60 秒的 tick 都重付一次
  28 天窗口聚合读 + 一次异常。
- `cognition/indexing.py` `drain_outbox`：加 `_ignore_backoff` 开关，
  `rebuild_index` 的追平路径传 True——追平只有 20 轮，退避窗口会让首轮
  失败的行整轮跳过、以 NULL 占位进影子代而校验仍通过（docstring 自己说的
  「a rebuild cannot heal」）。回归固定：窗口内的行在追平里被强制重试并记账。
- `cognition/triggers.py`：候选排序提成模块常量 `TRIGGER_ORDER`；
  `scripts/explain_hotpaths.py` 改为导入同一常量——探针原先手抄一份，
  运行时改排序后会静默量一个已经不存在的查询。
- `ipc/handlers/conversation.py` `asset_get`：上限**在读之前判**——
  对象仓补 `size_of`（`stat`，不读字节），8 MiB 声明不再被「先读完
  更大的对象再拒绝」绕过；`media_type_for_object_key` 加 fail-soft，
  元数据读不出时按通用字节流回，不掀翻已读成功的图。
- `store/db.py` `_split_statements`：非字母数字字符（含块注释）不再清空
  tokens（`CREATE /* comment */ TRIGGER` 的词序要活着走到 TRIGGER 判定，
  否则触发器体被切坏）；未闭合块注释从「静默吞掉」改为 `ValueError`
  （损坏脚本继续解析会把后续语句吞进注释，报错定位在几条语句之外）。

**壳：**
- `shell/src/audio/speak.ts`：`segmentId` 语义从「已入队计数」改为
  「**正在播放的段**」（`currentSegmentId`，`current = audio` 时记录、
  cleanup 与 `stopSpeaking` 清零）。原状串行队列下第一段播放期间
  segmentCounter 已跳到 2，AvatarStage 以「`segmentId` 变了」当换段信号，
  会在第一段中途用第一段时长重新 begin（视觉跳变），第二段真正开始时
  反而不重新规划（尾部冻住/时间轴错位）。
- `shell/src/components/AvatarStage.vue`：`speechTick`/`idleTick` 的
  finally 续期加 `renderer === stage` 核对——mount 重入 dispose 旧渲染器
  后，旧闭包续期会把投影写进已接管的 canvas；`durationMs` 进 engine 前
  加 `Number.isFinite && > 0` 守卫。
- `shell/src/avatar/cubismRenderer.ts`：motion 租约的二次 JSON.parse
  失败按**无租约降级**（buffer 已被 loadMotion 接受；租约缺失本就是
  合法状态），单个 motion 的解析异常不再放大成整条模型加载失败。
- `shell/src/components/ProviderConfig.vue`：select/number 的空串不再
  当作「删除该键」下发（未动过的档位如 SORA_VOICE_PROFILE 不再被悄悄
  改回默认值；文本与密钥的空串仍是明确的删除语义）；select 当前值不在
  可选列表内时渲染显式「未设置」option（原先是无从分辨的空白）；
  `fill()` 区分「键不存在」（回填默认值）与「显式空串」（保持为空，
  用户清掉的值不许重读时自己回来）。
- `shell/src/components/InitiativesPanel.vue`：`would` prop 可选 +
  模板 `?? []`；`silence.reasons` 可选链——旧版 Core / fail-soft 回包
  缺字段时不再把整个面板打白。
- `shell/src/components/SettingsPanel.vue`：`packs.installed/refused`、
  `turn.counters`、`turns.moments`、`turn.run_id` 全部按「缺失即未读到」
  兜底——异常回包不再打白整页诊断。
- `shell/src/components/ChatPane.vue`：语音「取不回来」与「取回来了但
  播放失败」分成两个 try、两种文案；`imageBusy` 纳入会话切换清理；
  `shownImage` 改 `shallowRef`（几 MB 的 data URL 不做深度响应代理）。
- `shell/e2e/settings-form.e2e.mjs`：READY 后摘除 exit 监听——Core 收尾
  的正常 kill 不再对已 resolve 的 Promise 二次 reject（unhandled
  rejection 会把一次全绿运行变成非零退出）。

## 探针证伪（附证据）

| 发现 | 判定依据 |
|---|---|
| `CompanionLifeCard` 的 `user_presence.set` 会被 expect 过滤丢弃、按钮永久 disabled | Core 回包就是 `make_conversation_event("user_presence.state", ...)`（`ipc/handlers/life.py:314`），与 expect 列表匹配；send 的过滤只拒绝**不匹配**的类型，写入正常 settle |
| ProviderConfig 的 showKeys 无入口、密钥再也看不见 | `section-heading` 里的「显示密钥明文」复选框就在（`ProviderConfig.vue:208`），`v-model="showKeys"` 完好 |
| activity_execution 双层 timeout 会误报 ``deadline_exceeded`` | 内层 `ModelStepTimeout` 继承 `ModelProviderError`（RuntimeError），不会被 `except TimeoutError` 截获——自洽；error 文案区分环节属增强，留档 |

## 核验为真但延后（留档）

1. `gateway/service.py` 摘要含按网络结果构造的附件引用（重推下载失败时
   摘要不同 → 409 切断补发）：需要把附件从冲突判定摘出，动摘要公式。
2. `store/objects.py` 去重命中时未显式校验 `existing["object_key"] ==
   object_key`：当前两者由同一 content_hash/加密档位导出必然相等，
   加密参数版本化时才有意义。
3. `tests/conftest.py` 探针竞态（并发会话共享 TEMP）：按进程唯一探针名
   改动影响每台机器的栅栏行为，单独立片。
4. `core/scripts/generate_provider_env.py` 生成前守卫 + 原子写：动生成器
   要连动两个 checked-in 产物重新生成，单独立片。
5. `ports/vision.py` 的 build_vision 无运行时消费者（死代码倾向）与
   单图上限外的聚合上限：前者等使用面决定删除或接线，后者动网关预算。
6. 壳侧浅层交互改进（initiative 模式选择 pending 视觉、initiativeBusy
   分锁、appearance e2e 的失败提前返回）：纯体验/耗时优化，逐条等排期。

## Verification（真实跑过的命令与读数）

- 视觉与健康：test_vision_attachment（含新增**注记句序回归**
  `test_the_note_order_follows_the_image_order`）+ health 两套件 +
  object_content_dedup → 35 passed。
- 网关：test_gateway → 57 passed（`_settle` 三态后）。
- 退避：test_index_outbox_backoff（含新增**追平强制重试回归**）→ 6 passed。
- 切分器：test_split_statements（含新增**注释词序**与**未闭合注释**两条）→ 12 passed。
- 触发通道 + 热路径门：test_memory_triggers / test_memory_echo /
  test_perf_hotpaths → 42 passed；`scripts/explain_hotpaths.py` →
  HOTPATH_PLAN_OK（TRIGGER_ORDER 同源后）。
- 作息：test_user_rhythm → 7 passed（缓存带窗口起点后）。
- 回合观察：test_turn_observation / test_turn_diagnostics /
  test_runtime_context_trace → 25 passed（观察者日志后）。
- 时序与受控调用：test_runtime_timing / test_model_controlled_call →
  66 passed（记账每轮一次后）。
- 主动开口：test_initiative_speaker / rejudge / rewrite / mode /
  cooldown_jitter → 59 passed（扩展句阈值后）。
- 语音：test_voice_ports / test_chained_voice → 含于 37 passed 合跑
  （空队列不报失败后）。
- 记忆时间窗：test_memory_time_window → 27 passed（invalid_request 后）。
- 壳：`shell_lint.py` → SHELL_LINT_OK；`shell_build.py` → SHELL_BUILD_OK。
- ruff 全范围 → All checks passed（最后一批注释/早退分支改动后复跑仍绿）。
- 浏览器旅程（改后的脚本真跑）：appearance 23 步、settings-form 27 步、ui 32 步，全 PASS。
- `perf_all.py --quick` → PERF_ALL_OK（20 步；1 个既有 known failure
  privacy-restore-drill 与本轮无关；frozen-staleness 指名产物过期）。
- 冻结产物按纪律重建：`build_core_exe.ps1` → BUILD_EXIT=0；
  `frozen_smoke.py` → FROZEN_SMOKE_OK（READY / db_ok / hello.ack / 无 token 泄漏）。
- 账本记 P-388；进度索引重生成 **388 rows**，`test_progress_index_current` 4 passed；
`doc_claims.py` → DOC_CLAIMS_OK。
- 全量：`cd core && uv run pytest -q` → **4443 passed / 10 skipped /
  0 failed**，退出码 0，24:06（`output/suite-20261107-agent.log`；全量启动
  之后只有三处注释与 appearance 早退分支改动，涉及套件与旅程已单独复跑）。

## 诚实清单（未做项）

- 5 组评审请求超时未完成，对应文件的发现靠本轮人工逐条核验，可能不全。
- 处置期间的源码改动没有再被独立审查；下一轮 review 的 diff 会包含。
- 延后 6 项逐条留档；阈值（1.5 倍扩展、5s DNS、8 MiB）的余量说明随条目。
