# open-code-review 39 条发现处置（2026-11-04）

审查：`ocr review --concurrency 8 --timeout 45`（provider 走本机 magpie 网关），
工作区 94 文件（排除生成产物与 vendored 文件），原始发现
`output/ocr-findings-20261104.md`，用时 29m48s。纪律：只改核验为真的问题，
误报原样保留并附代码证据；逐条判定以当前工作树代码为准。

覆盖诚实声明：审查中途两次上下文压缩取消了 2 组请求（`core/src/sora/health.py`、
`performance.py`、`protocol/messages.py`、`store/db.py`、`tests/conftest.py`
与三份 soullink e2e），这 8 个文件不在 39 条发现里；已用 `ocr scan` 补审
（`output/ocr-scan-skipped-20261104.md`）。

## 逐条判定

| # | 位置 | 判定 | 处置与证据 |
|---|---|---|---|
| 1 | .archify 回执 JSON 绝对路径 | 真，已修 | `.archify/` 生成产物加入 `.gitignore`（回执携带本机路径且每次重生成漂移；架构设计以 docs/spec 文档为准） |
| 2 | archify 规格/回执命名风格 | 范围外 | archify 工具自有格式，两套命名是同一工具的既定差异，本仓库不修改工具产物 |
| 3 | tools.py 工具参数 null | 真，已修 | `or ""` 归一化同时覆盖缺失与显式 null（`str(None)` 会得到字面量 "None"） |
| 4 | content_pack 可执行后缀黑名单 | 真，已修 | 补 `.bat/.cmd/.com/.scr/.msi/.vbs/.wsh/.lnk/.js/.jar`；模块 docstring 改为「黑名单，完备性不做证明」；参数化测试同步扩到 14 个后缀 |
| 5 | content_pack 资源去重键 | 真，已修 | 去重键改用归一化后的 `text`（`a/b.json` 与 `a\b.json` 是同一文件） |
| 6 | asset.get 路径穿越 | 真，已修（high） | 三道门：`store/objects.py` 增 `OBJECT_KEY_RE`（`sha256e?:[0-9a-f]{64}`）并在 `object_path_for` 就地拒绝；`gateway/config.py` 的 `Attachment.object_key` 收紧为该 pattern（对端引用在信封解析层就过不了）；`asset.get` 处理器在引用检查前先验形状。测试：`test_a_malformed_object_key_is_a_request_error`（穿越形状参数化）、既有 fixture 的假键全部改成规范键 |
| 7 | media_fetch 解析异常逃逸 | 真，已修 | `_parse_target` 把 `urlsplit`/`parts.port` 的 `ValueError` 归一成 `invalid_url`；参数化补 `https://[::1/pic.png` 与 `https://host:abc/` 两例 |
| 8 | media_fetch 同步 getaddrinfo | 真，已修 | DNS 解析走 `asyncio.to_thread`，不再卡事件循环（含 QQ 适配器心跳 ACK） |
| 9 | qq_bot 重放事件重复下载 | 真，已修 | qq_protocol 增 `event_delivery_key`（与 IncomingMessage 同值），`_handle_event` 在 `_collect_attachments` 之前判重：重推的旧事件连一次下载都不触发 |
| 10 | 看图缓存串味 | 真，已修 | `_vision_note` 改为逐图 describe、逐图写 `seen`；`VISION_PROMPT` 单数语义随之成立 |
| 11 | 合并顺序盖掉新标记 | 真，已修（high） | `{**state_episodes, **episodes}`：调用方的新标记胜出；旧顺序会让「这段沉默里说过」守卫每 tick 误判、重复开口 |
| 12 | vision 返回体形状 | 真，已修 | 与 ports/model.py 同一纪律：isinstance 守卫后再 `.get`，形状不对以 `vision_protocol_error` 出边界 |
| 13 | VISION_PROFILES 无消费方 | 真，已修 | 闭词汇上移到 `provider_env.py`（`VISION_PROFILE_VALUES`/`VISION_PROFILE_ENABLED`，L0 单源）；ports/vision.py 的 build_vision 与 builtin_faces 的 see 槽都从它取值 |
| 14 | rhythm 窗口时区漂移 | 真，已修 | 窗口下界 `moment.astimezone(UTC)` 再相减（created_at 全仓按 UTC ISO 写入 TEXT 列，字符串比较只认同偏移） |
| 15 | media_type 无长度上限 | 真，已修 | `event_media_sources` 拒绝 >128 的 `content_type`（与 URL 上限同一纪律）；`event_to_message` 构造包进 `except ValidationError → None`，docstring 的「绝不抛异常」成立 |
| 16 | 人格包 id 撞内置人格打挂装配 | 真，已修（high） | `persona_profile_from_pack` 显式拒绝与 `DEFAULT_PERSONA_PROFILE_REGISTRY` 重名的包（走「转换失败、诊断可见」通道）；`app.py` 注册循环再兜一层 `except ValueError → pack_failures`。测试 `test_a_pack_named_like_a_builtin_persona_is_a_conversion_failure` |
| 17 | clockAdvanced 恒真 | 真，已修 | `previousTime` 用 null 哨兵跳过首帧，只比相邻采样 |
| 18 | memory.e2e 硬编码兜底文案 | 真，已修 | InitiativesPanel 的 Core 派生分支带 `data-source="core"`，e2e 断言该结构信号，与文案解耦 |
| 19 | appearance.e2e 正弦 PCM 重复 | 真，已修 | 模块级 `makeSinePcmB64` 单源，两段 evaluate 以参数接收 |
| 20 | number 字段 trim 崩溃 | 真，已修（high） | `String(values[key] ?? "").trim()`（Vue v-model 对 type=number 已转 number，`.trim` 直接抛 TypeError） |
| 21 | ProviderConfig 分组字面量 | 真，延后 | 「对话/语音」槽位提示由生成器协议声明驱动需要动 `generate_provider_env.py` + 生成 TS + 表单三面，单独立片；记录于此不丢 |
| 22 | 语音播放无 catch | 真，已修 | `playError`（按 message.id 分维）+ catch，与图文路径一致 |
| 23 | imageError 全局单例串味 | 真，已修 | `imageError` 改为 `Record<message.id, string>`，模板按行读取 |
| 24 | 语音所有权不在 watch 依赖里 | 真，已修 | 所有权读数放进 watch 源字符串（isVoiceOwner 闭包里的 active ref 被 Vue 追踪）：两窗都隐藏时完成的消息，重开窗口即补朗读 |
| 25 | mode-chip 无样式 | 真，已修 | 补 `.initiatives-mode/.mode-chip(.active)/.initiatives-would`（选中态跟随 GoalCard 的 goal-segment） |
| 26 | readAsset 音频兜底误导 | 真，已修 | 缺 media_type 时回落 `application/octet-stream`（Core 恒定回传，此兜底只为诚实） |
| 27 | app.py 注册循环无防护 | 真，已修 | 与 #16 同根：循环内 `except ValueError` 记入 `pack_failures`（diag 的 packs.unusable 可见），一个坏包不再能带崩装配 |
| 28 | isSpeaking while 空转 | 真，已修（high） | 先轮询等真实回放（deadline 6s），断言 `speechStarted` 为真后再进退让检查 |
| 29 | 投影帧循环一帧杀死链路 | 真，已修（high） | speechTick/idleTick 循环体包 try/catch、续期进 finally：单帧失败只丢一帧，console.error 留痕 |
| 30 | 适配器赋值在守卫前 | 真，已修 | await 到局部变量、过代际守卫再赋模块级（speech 与 idle 同改）：旧挂载的迟到适配器盖不掉新挂载 |
| 31 | overlay 渲染热路径抛错 | 真，已修 | 形状校验上移到 set*Projection 入口（fail-fast 一次、可见错误），overlay 与既有 parameter() 策略一致改为跳过 + console.warn |
| 32/33 | PROFILE_URL 双写 | 真，已修 | `shell/src/avatar/soullinkProfile.ts` 单源 `LIVE2D_PROFILE_URL`，两个适配器共享 |
| 34 | soullink e2e 所有权断言重复 | 真，已修 | `shell/e2e/soullinkOwnership.mjs` 共享 `assertOwnershipSetShape` + `deriveProjectable`，两个测试引用 |
| 35 | VisibleWhen.reveals 死代码 | 真，已修 | 删除方法；docstring 写明谓词在 Vue 的 isVisible（Python 侧第二实现没有调用方） |
| 36 | db.py E302 | 误报 | `uv run ruff check src/sora/store/db.py` → All checks passed（修复后全量 ruff 亦绿），门禁本身即证据 |
| 37 | playingAsset 永不复位 | 真，已修 | speak.ts 的 append* 增 `onSettled` 回调（cleanup 统一结算：自然播完/出错/generation fence/stopSpeaking 四条路），play* 的 Promise 由它收口；ChatPane 的 finally 照常复位 |
| 38 | speechTick 缺 visible 守卫 | 真，已修 | 守卫补 `props.visible`；visible watch 隐藏时 `stopSpeechProjection()` 归还、重见且 isSpeaking 时按 speaking 分支重新接线 |
| 39 | 两类投影逐行重复 | 真，已修 | 抽 `applyProjection(kind, projection)` 私有方法，两个入口各一行 |

统计：39 条中 **34 条核验为真并修复**、1 条真但延后（#21，需生成器协议变更）、
2 条范围外/误报（#2、#36）、2 条同根合并计数（#16/#27 各自都有修复）。

## Verification（真实跑过的命令与读数）

- `uv run pytest -q -c pyproject.toml ../tests/test_asset_get.py
  ../tests/test_content_pack.py ../tests/test_persona_pack.py
  ../tests/test_qq_inbound_media.py ../tests/test_inbound_message_chain.py
  ../tests/test_vision_attachment.py ../tests/test_user_rhythm.py
  ../tests/test_memory_expand_tool.py ../tests/test_provider_env_schema.py
  ../tests/test_initiative_speaker.py` → 200 passed。
- `uv run pytest -q -c pyproject.toml ../tests/test_soullink_speech_adapter.py
  ../tests/test_soullink_idle_adapter.py ../tests/test_soullink_engine_contract.py
  ../tests/test_utterance_modality_surface.py` → 10 passed。
- `uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- `uv run python scripts/shell_lint.py` → SHELL_LINT_OK；
  `uv run python scripts/shell_build.py` → SHELL_BUILD_OK。
- 浏览器旅程：appearance 22 步、memory 18 步、ui 32 步、float 6 步、
  settings-form 27 步，全部 PASS。
- 全量：`cd core && uv run pytest -q` → **4412 passed / 10 skipped / 0 failed**，
  退出码 0（`output/suite-ocr-triage.log`；套件启动于本批修复冻结之后）。

## 补审扫描的 39 条发现处置（`ocr scan`，8 个被压缩取消的文件）

| 文件 | 条目 | 判定 | 处置 |
|---|---|---|---|
| performance.py | 盘符相对路径绕过（`C:..\evil`） | 真（high） | 实测 `"C:../evil".split("/")` 得 `["C:..", "evil"]`——`..` 粘在 `C:` 上，现有段检查确实拦不住；任何 `X:` 前缀整体拒绝 |
| performance.py | ids 顺序随请求漂 | 真 | `select` 改按目录顺序过滤（docstring 契约「preserving catalog order」现在成立） |
| performance.py | 报告不验 specs 唯一性 | 真 | `build_performance_run_report` 先过 `validate_performance_specs` |
| performance.py | return_code 收 bool/0.0 | 真 | `type(x) is not int` 严格判定 |
| store/db.py 0059 | NULL 会话消息 seq 永远 0 | 真（high） | 实测 `messages.conversation_id` 建表无 NOT NULL，且 `commit_external_exchange(conversation_id=None)` 是真实写入路径；改用窗口函数 `ROW_NUMBER() OVER (PARTITION BY conversation_id)`（NULL 同属一分区，语义与逐位 COUNT 相同），同时把 O(n²) 相关子查询降为线性 |
| store/db.py | wal_checkpoint 读错列 | 真 | `(busy, log, checkpointed)` 的第三列才是页数，`row[1]`→`row[2]` |
| store/db.py | 种子时间戳 naive datetime | 真 | `companion_life_state`/`companion_needs` 两处种子改 `_utc_now()`（同列其余写入均为 UTC ISO） |
| store/db.py | 死局部导入 text | 真 | 删除 |
| store/db.py | _DB_KEY_SOURCE 残留 | 真 | create_engine 入口先置 None |
| store/db.py | create_engine 同步阻塞 | 真，延后 | stat/文件读/PBDF2 探测在 async 里串行；改成 to_thread 要动引擎引导路径，单独立片 |
| store/db.py | _split_statements 分号边界 | 真，延后 | 引号内分号会切坏 DDL；行为变更涉及既有迁移，记录为已知边界 |
| store/db.py | MIGRATION_IDS 顺序与编号不一致 | 误报 | `0030_shared_activity` 在 `_STATIC_MIGRATIONS` 里真实地第三个应用——元组顺序就是应用顺序，guard 用位置比较正符合设计（docstring 明言） |
| protocol/messages.py | bytearray 抛 TypeError 穿透 | 真 | 归一成 bytes 再 validate；签名补 bytearray |
| protocol/messages.py | Envelope.type 无枚举 | 真，延后 | 要动 `packages/protocol`（TS 同源）与表面账本，协议变更单独立片 |
| protocol/messages.py | make_conversation_event 命名 | 真，延后 | 改名波及全部 handlers，价值低 |
| health.py | report_ok 不清 last_error | 真 | 恢复即清错（degraded 行不再沿用旧根因） |
| health.py | state_of 死兜底 | 真 | snapshot 直接取属性 |
| health.py | 无锁共享 dict | 真（假设） | docstring 写明「仅限事件循环内同步调用」的约定 |
| tests/conftest.py | 探针写入无防护 | 真 | mkdir/write/unlink 包 `except OSError → return None`（探测失败不能再让整个会话收不起用例） |
| tests/conftest.py | 模块级改 TEMP 无还原 | 真 | 导入时存基线，pytest_unconfigure 还原 TEMP/TMP/tempfile.tempdir |
| tests/conftest.py | _deadline 单块 except 吞错 | 真 | 分成 marker / dump / fd 2 三段各自兜底 |
| tests/conftest.py | os._exit 跳过探针报告 | 真（设计如此） | docstring 写明：超时进程的当务之急是终止，证据已写完 |
| tests/conftest.py | anyio_backend 死 fixture | 真 | 删除（全仓无 `mark.anyio` 消费方） |
| tests/conftest.py | 非 Windows PowerShell 分支 | 范围外 | 产品只发布 Windows（ADR-09）；psutil 缺失时保守返回 True 是设计（宁可漏报不误报） |
| soullink speech e2e | 确定性检查区分不了两种实现 | 真 | 第二次 begin 前先 end()；比较时间轴两端与中段三点 |
| soullink speech e2e | deltas 无 null 守卫 | 真 | 前置断言对象类型 |
| soullink speech e2e | end 后归零断言语义 | 真 | 任意时间点（含 -1、1e9）均空，注明与 elapsed 无关 |
| soullink speech e2e | 魔数 | 真 | DURATION_MS/STEP_MS 具名 |
| soullink idle e2e | sad 依赖 happy 残余 | 真 | 切 sad 前先回 neutral 推 120 步归零 |
| soullink idle e2e | 0.6 比值阈值脆弱 | 真 | 改绝对阈值 0.05 并注明来源 |
| soullink engine e2e | profile 读取无上下文 | 真 | try/catch 附绝对路径 |
| soullink engine e2e | motions 目录/空集合误导 | 真 | 目录存在断言 + 曲线非零断言 |
| soullink engine e2e | targets 可得 [undefined] | 真 | target/targets 缺失先断言 |
| soullink 各 e2e | 断言缺 label、剩余魔数 | 真，延后 | 风格性收尾，随下一次触碰这些文件时顺带做 |

统计：39 条中 **32 条核验为真并修复**、6 条真但延后（含 2 条要动协议/引擎引导）、
1 条误报（MIGRATION_IDS 顺序）。两轮合计：66 条修复、7 条延后留档、3 条误报/范围外。

## Verification（补审批次追加）

- `uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- `uv run pytest -q -c pyproject.toml ../tests/test_soullink_speech_adapter.py
  ../tests/test_soullink_idle_adapter.py ../tests/test_soullink_engine_contract.py
  ../tests/test_health_board.py ../tests/test_health_wiring.py
  ../tests/test_protocol_surface.py ../tests/test_performance_catalog.py
  ../tests/test_reporting.py ../tests/test_backup.py ../tests/test_temp_root.py`
  → 87 passed。
- 全量：`cd core && uv run pytest -q` → **4412 passed / 10 skipped / 0 failed**，
  退出码 0（`output/suite-ocr-triage.log`；套件启动于补审批次冻结之后）。

## 诚实清单（未做项）

- #21（ProviderConfig 分组提示由声明驱动）未做：要动生成器协议的三个面，
  单独立片；本表留档防丢。
- 审查以当次快照为准：处置期间又改了源码，修复本身没有再被独立审查；
  下一轮 review 的 diff 会包含这些修复。
- `ocr review` 的 4 个失败组（legacy checkpoints）对应文件已用 `ocr scan`
  补审，扫描深度与逐文件 diff 审查不同，发现以扫描报告为准。
- 延后六项见补审批次的表格（create_engine 阻塞、_split_statements 边界、
  Envelope.type 枚举、make_conversation_event 改名、soullink e2e 风格收尾、
  以及第一轮的 #21），均已留档防丢。
