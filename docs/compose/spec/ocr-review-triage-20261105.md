# open-code-review 复审 87 条发现处置（2026-11-05）

审查：`ocr review --model deepseek-v4.1-flash --concurrency 6 --timeout 45`
（首轮 auto 路由落到 minimax，配额为 0，全程 429 全军覆没——换显式模型重跑；
配额读数见 `magpie quota`），工作区 85 文件，原始发现
`output/ocr-findings-20261105.md`。纪律同前：只改核验为真的问题，误报保留
代码证据，真但延后的留档防丢。

覆盖诚实声明：三组文件因 tool-request 轮次上限未完成（runtime/*、
soullink e2e 各组、ProviderConfig/SettingsPanel 的 grace round 完成），
对应发现缺失的文件下轮补审。

## 批次一：进度看门切片（review 之外的交付）

- `health.py` PARTS 增 `"steps"`；`ActivityStepService` 增 `health` 与
  `dispatch_deadline_s`（默认 300s，`asyncio.timeout(None)` 承载关闭路径）。
- 上报口径：执行器崩溃 / 期限到点记失败；拒绝与空草稿不上报；成功清零。
- `tests/test_activity_step_health.py` 4 条（三连失败→failing、成功清零、
  empty_draft 不上报、停滞执行器被期限终止 + 预算停留 held）。
- 验证：activity 全家 161 passed；切片文档
  `step-health-watchdog-20261105.md`。

## 批次二：87 条发现的逐条处置

### 核验为误报（附证据）

| # | 发现 | 判定依据 |
|---|---|---|
| critical | 外层 asyncio.timeout 把内层异常吞成 TimeoutError | 探针 `output/qoder_chat/probe_asyncio_timeout.py`：未到期的外层对普通异常原样放行（ModelStepTimeout 保留类型与 partial_output、RuntimeError 原样）；TimeoutError 转换只发生在它自己到期时。注释所述语义成立 |
| #28-30/#39 | content_pack/db.py E302 空行 | `uv run ruff check` 全绿，门禁即证据 |
| soullink idle 时间轴冻结 | 设计内 | 「说话退让、恢复调度」本就是安静期时间轴；dt clamp 防跳变 |
| strict 模式 attachments: null → 422 | 设计内 | 对端给 null 是坏信封，422 是诚实回答 |
| conftest 非 Windows PowerShell 分支 | 范围外 | 产品只发布 Windows（ADR-09）；保守返回 True 是设计（宁可漏报不误报） |

### 核验为真并修复（36 项）

**Core 安全/高：**
- `gateway/config.py`：pydantic `Field(pattern)` 是 search 语义——
  `../x#sha256:<64hex>` 能带合法子串混过。改 `field_validator` +
  `OBJECT_KEY_RE.fullmatch`。
- `media_fetch.py`：IPv4-mapped IPv6（`::ffff:127.0.0.1`）的 is_loopback
  对外层判 False——展开 `ipv4_mapped` 后再判；`httpx.InvalidURL/
  UnsupportedProtocol` 不在 HTTPError 之下，扩大捕获归一成 transport_error。
- `capability/tools.py` + `cognition/store.py`：memory_expand 的
  search_active 会写 trace 行并递增检索强度——「模型展开得越多排得越高」
  的自强化回路，违反只读契约。store 增 `trace_mode` 透传，工具走
  `ephemeral`。
- `initiative_speaker.py`：
  - 拦截（repeat/rejudged_out）与 record_only 都不持久化 episode 标记——
    同一候选每个 tick 重新 compose + 复核 + 再拦，模型开销白付、would
    清单被同一句填满。新增 `_save_episode_marker`，拦截/记录路径持久化；
    调用方 episode 标记无条件先行。
  - `_write`/`_note_silence`/`_record_would` 的读改写加 `asyncio.Lock`
    （三个入口交错会用陈旧快照盖掉刚提交的 count/episodes）。
  - `silence_last.at` 解析走 `_parse_instant` 容错（旧版本缺键、坏 ISO、
    naive 时间不再让每 60s 的 tick 持续异常）。

**Core 中：**
- `gateway/service.py`：幂等摘要覆盖完整信封（纯图片消息不再共享
  `sha256("")`）；`store_attachment` 的任何异常收口为 None（可计数的失败）。
- `gateway/http.py`：上传口 media_type 补 ≤128 与控制字符约束（与信封同规）。
- `qq_bot.py`：文本侧校验前置（`event_text` 与 event_to_message 共用规则，
  必然被拒收的消息不再先写图片进对象仓）；`_media_inflight` 在途去重；
  `_collect_attachments` 最后一道网（任何意外按 dropped 计数）。
- `conversation.py`：`asset_seen` 的 json.loads 容错（热路径上一条脏行
  不再掀翻回合）；`media_type_for_object_key` 补 `ORDER BY rowid DESC`。
- `ipc/handlers/conversation.py`：`asset.get` 的同步文件读 + AEAD 解密
  放线程池。`system.py`：persona/health 两个诊断读取包 fail-soft。
- `triggers.py`：排除条件下推进 SQL（池内全是已入选事实时通道静默为空
  的失效场景消除）+ 池扩大到 `limit + len(exclude)`。
- `retrieval.py`：`_EVENT_TIME_BINDING`——时间窗只绑定来源事件时间；
  `_EVENT_TIME_ORDER` 以行创建时间兜底、永不为 NULL，让「无来源事实不受
  窗口约束」成了死分支（恰是 docstring 声明要避免的行为）。
- `indexing.py`：退避阶梯注释与 SQL 实际（attempts≥6 直接触顶）同源。
- `performance.py`：任何 `X:` 盘符前缀整体拒绝（`C:..\evil` 的 `..` 粘在
  盘符上，原段检查拦不住）；`select` 按目录顺序（docstring 契约成立）；
  报告入参 specs 唯一性先验；return_code 严格 int。
- `app.py`：`_life_snapshot_pump` 定义提到两个 tick 闭包之前（不靠启动
  顺序恰好成立）；pack_failures 命名理顺。
- `protocol/messages.py`：bytearray 先归一 bytes（TypeError 不在
  ValidationError 之下，ipc/server 接不住）；签名补 bytearray。
- `health.py`：report_ok 清 last_error（恢复后再失败不沿用旧根因）；
  snapshot 死兜底移除；线程约定写进 docstring。
- `rhythm.py`：profile 结果 5 分钟 TTL 缓存（两个 tick 同秒做两份 5000 行
  扫描的读放大消除）。
- `persona/initiatives.py`：hashlib 上移模块头；signal_window 与 no_entry
  分流（调用方给了测量、语料全无窗口条目时不再误报成「没落进窗口」）。

**壳：**
- `speak.ts`：cleanup 补 `audio.pause()`——stopSpeaking 只 pause current，
  排队中的段走 done→cleanup 时只 revoke URL，barge-in 后旧音频继续响；
  onSettled 契约写进参数注释。
- `useCompanion.ts`：所有权交接（guest→owner）先 `markHistorySpoken()`
  （两实例 spoken 互不共享，切换窗口不再重播同一条）；omni 终帧音频过
  所有权门（conversation.delta 是广播，两窗齐播的第二个入口）；readAsset
  空 data fail-fast；setInitiativeMode 重入门 + 成功后 refreshInitiatives
  （沉默原因跟随新模式）。
- `App.vue`/`FloatApp.vue`：失去所有权即 `stopSpeaking()`（旧所有者正在
  播的段不再与新所有者的下一段叠加）。
- `AvatarStage.vue`：投影违约（ProjectionViolationError）上行到
  `error.value` 并停循环，单帧数值异常才被续期吞掉；`document.hidden`
  重置 idleLast（与渲染器 draw 同一处理）；state 为 null 时情绪回中性。
- `cubismRenderer.ts`：ProjectionViolationError（住 speechOwnership，零
  浏览器依赖不破）；模型就绪时复验挂起投影；overlay 告警按参数名去重
  （60fps 不刷 console）；模型根目录从 soullinkProfile 派生。
- `soullinkAdapter.ts`：白名单通道模块级 Set（60fps 热路径不做数组线性扫），
  通道违约抛 ProjectionViolationError。
- `ChatPane.vue`：imageBusy/错误提示/播放提示全按 message.id 分维；非
  image/* 的 data URL 不再静默空白；播放冲突给提示；会话切换清理
  shownImage（几 MB 的 data URL 不随使用时长线性增长）；图片展开后
  跟随滚动。
- `CompanionLifeCard.vue`：读取失败不再假装「有空」（null = 还不知道，
  三档都不选中）；写失败可见 + busy 门控。
- `ProviderConfig.vue`：load 在途门（并发 get 重复解密、晚到的响应覆盖
  草稿）；保存提示由重读结果决定（不再成功与失败提示同屏）。
- `SettingsPanel.vue`：拒收原因带 detail（哪个文件被改过可见）；diag-health
  常显「还没读到」（未读到 ≠ 全部健康）；persona fallback_reason 用户
  可见；turns_seen/moments 量纲分开。

**脚本与 e2e：**
- `settings-form.e2e.mjs`：spawnCore 超时/早退先 kill 再 reject（残留
  Core 占着数据目录与端口）；等保存提示出现再断言重载回填；收尾删除
  运行数据目录。`appearance.e2e.mjs`：正弦 PCM 单源化 + 具名常量 +
  三段 evaluate 对象参数传入（修复了 Node 侧常量在浏览器上下文不存在的
  真错误）+ appendUtterance await 浮出错误。`soullinkOwnership.mjs`：
  target/targets 缺失显式失败。`explain_hotpaths.py`：触发通道断言并入
  既有 startswith 元组。

### 核验为真但延后（7 项，留档）

1. ProviderConfig 分组字面量：生成器导出分组标识 + 表单引用（三面同改）。
2. Envelope.type 枚举化：动 packages/protocol（TS 同源）+ 表面账本。
3. make_conversation_event 改名：波及全部 handlers，价值低。
4. create_engine 的同步探测改 to_thread：引擎引导路径，单独立片。
5. _split_statements 引号内分号：行为变更涉及既有迁移，记录为已知边界。
6. speak.ts 两段 append* 生命周期抽 commitSegment：热音频路径重构，
   pause 修复已双侧应用降低风险。
7. profile 的 idleConfig.eyeOpen：目标参数归 Sora 所有、渲染层永远过滤，
   但它是引擎调度数学的输入，移除需重跑 idle 多样性行为检查验证。
8. soullink e2e 源码文本耦合断言（emotionWired/yieldWired）：改行为断言
   需要旅程扩展。

## Verification（真实跑过的命令与读数）

- 切片与受影响套件：`test_activity_step_health.py` + activity 全家
  161 passed；initiative 五套件 70 passed；检索/触发/强度/时间窗
  148 passed；soullink 三套件 + 账本 + 健康两套件 + 协议面 + 性能目录 +
  reporting + backup + temp_root 87 passed；testid 账本 4 passed。
- `uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- `shell_lint.py` → SHELL_LINT_OK；`shell_build.py` → SHELL_BUILD_OK。
- 浏览器旅程：appearance 22 步、memory 18 步、ui 32 步、float 6 步、
  settings-form 27 步，全部 PASS。
- 全量：`cd core && uv run pytest -q` → **4416 passed / 10 skipped / 0 failed**，
  退出码 0（`output/suite-20261105.log`）。第一轮全量暴露三处修复的连带：
  gateway 两条测试的手工植入摘要按旧公式（`sha256(text)`）恰好相等——摘要
  函数提为模块级 `request_digest`，测试引用同一公式；ORDER BY 位点账本补
  store.py 行号漂移（862→869，trace_mode 参数上移所致，位点未变）。

## 诚实清单（未做项）

- 三组文件因 tool 轮次上限没有完成审查（runtime/*、soullink e2e、
  ProviderConfig/SettingsPanel 中的 grace-round 完成），对应缺口下轮补审。
- 处置期间的源码改动没有再被独立审查；下一轮 review 的 diff 会包含。
- 延后 7+1 项已逐条留档，理由与需要的验证随条目写明。
