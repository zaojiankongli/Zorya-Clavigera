# 两轴评审的修复记录（2026-11-14）

- 评审对象：工作区相对 `7ba3ff4` 的未提交改动（490 个已跟踪文件被修改、302 个未跟踪新文件），排除 `shell/public/live2d/` 下 18 个被删除的动作素材。
- 评审方式：Standards 轴 5 个子代理、Spec 轴 4 个子代理，按 core/src、tests、shell、脚本与协议、docs 分区；规格来源是 `docs/spec/` 与 `docs/compose/spec/`。
- 本文记录报告里哪些条目改成了什么、怎么验证的，以及有意不改的条目与理由。

## 1. 门禁与可验证性

- **pnpm 转发脚本的代码页问题**：`sora.toolchain.pnpm_environment` 原先把非 ASCII 路径直接写进 `.cmd`，cmd 按自己的代码页读它，用户目录里的中文变成乱码，node 报 `Cannot find module`；壳的构建与 lint 在这台机器上一直跑不起来。改成 .cmd 只含 ASCII，两个程序路径经环境变量转交，换行交给 `newline` 参数，避免双 CR。
- **两个新门禁脚本**：`verify_onebot_channel.py` 的输出改写入文件，收尾改用 `sora.subproc.kill_tree`（它要一边跑一边连 WS，不能整段等待，所以没有改走 `run_bounded`）；`e2e_desktop_windows.py` 的 node 旅程改走 `run_bounded`，并新增 `timed_out` 分支。
- **三处面板门禁**：技能、主动提议、记忆视图的静态门禁改成描述实际检查内容的名字，另加 strict xfail 记录「管理端只有待接占位」；面板真正挂上时这几条会变红，逼人删掉标记。外观设置那条核对后是诚实的（`AdminApp.vue` 真的挂载 `AppearanceSettings` 并传 `send`/`authed`，`admin.e2e.mjs` 真的点 `presentation-reset`），没有改。
- **`conftest.py` 的守卫探针**：失败时记录原因并在 unconfigure 打印。核对过 `tests/test_temp_root.py` 仍会在重定向失效时变红，所以这处改动没有削弱信号，保持现状。

## 2. 画面上看得见的缺陷

- `shell/src/avatar/stubRenderer.ts`：颜色表按面形索引（原先按 `s.emotion` 取值，四个新情绪与 `happy`/`sad` 全部退回中性肤色）。新增门禁 `test_the_stub_renderer_colours_by_face_shape`，做过负对照。
- `shell/src/StreamOverlay.vue`：声明 `overlay` 面，不认领朗读所有权、不参与屏幕在场测量（默认面是 main，会让叠图层成为第二个朗读者）。新增门禁 `test_the_overlay_window_neither_speaks_nor_counts_as_presence`。
- `shell/src/components/ChatPane.vue` 与 `App.vue`：录音与免按键按钮按 `asrReady` 禁用，未配置转写时显示「未配置语音识别」。
- `shell/src/lib/adminBridge.ts`：非 Error 抛出物改走 `technicalDetail`，不再打出 `[object Object]`；并补进 `tests/test_shell_technical_error_text.py` 的边界清单。

## 3. 代码与规格的逐条裁决

改代码的（规格有理）：

- 节目单休息段的 0 句是硬规则，原先只有 tick 读它。抽出 `_in_programme_break`，启动问候与归来问候也读；门禁 `test_the_break_segment_silences_every_entry_point` 做过负对照。
- `overlayWindow.ts` 的关闭逻辑只剩一处：`toggleOverlayWindow` 两条分支原先各写了一遍「找同标签窗口并关掉」，`closeOverlayWindow` 因此无人调用。现在开关两条分支都经它关闭，无边框置顶窗口的收尾只有一份实现。

改文档的（实现有理或文档过时）：

- `live2d-motion-mapping-20261112.md` 与 `emotionMotion.ts` 的注释：读数改成 lafei 实测值，写明 `complete`/`home`/`mail`/`mission`/`mission_complete`/`touch_head` 六段字节相同。
- `motion-manifest-from-profile-20261107.md`、`soullink-integration-guide-20261111.md`：接口名改成现状（`loadLive2DProfile`、`live2d-models.json`）。
- `asset-get-20261103.md`：读口上限改成 `MAX_ASSET_BYTES`（8 MiB），补键形状校验。
- `desktop-tools-20261112.md`：批准由 `runtime["tool_approval"]` 注入，直接调用会停在 `needs_approval`。
- `admin-split-contract-20261113.md`：Origin 判定按 ADR-06a 的「同源、回环来源为条件」；补 `/themes`、`/live2d`、`/vendor` 三个静态目录与冻结时的 `admin-dist` 优先级。
- `envelope-type-enum-20261109.md` 与 `generate_protocol.py` 的注释：枚举成员 165 → 264（CommandType 182 + EventType 82）；验证证据改成「当时扫过、`output/` 不在仓库里，无法复核」。
- `memory-system-upgrade-20261110.md`：向量召回边界按实现改写（`predicate_only` 时在该类别与主体内收窄）。
- `output-filter-and-stage-pacing-20261112.md`：依赖语言写明只认三条句式加一条补充模式，价值政策 §9 的第四条（把停用、删除或 Provider 切换解释为背叛）要判断意图，当前没有实现。
- `memory-strength-20261102.md`（12 → 16 条）、`vision-attachment-20261103.md`（12 → 19 条、`vision` 部件、管理端概览页的读数）。
- `frontend-anna-theme-20260928.md`：补「晨光与纸面颗粒」一节（`--aurora-*`、`--grain-opacity`、`--amber-*`）。
- `admin-browser-e2e-20261114.md`：步数改成 16 条读数（15 步 + 1 条恢复读数）、桌面旅程七步并补上引导那一步的读数、去掉多余的代码围栏。
- `viewer-memory-g7` 的代码注释、`test_cadence_policy.py` 的冷却时间注释：与实现和规格一致。
- `docs/_quarantine/codex-docs-reconcile/` 两处被改的字复原，文件重新与基线一致。

## 4. 补的测试

- `test_a_song_segment_allows_no_sentences`：`song` 分段的 `max_sentences: 0` 是声明值，也是说话门读的键。
- `test_a_blocked_line_writes_neither_a_conversation_nor_a_message`：被播出过滤拦下的主动开口，会话与消息都不写，只留一条 `filtered`。

## 5. 文档账

- 交付状态收进 `docs/spec/sora-overall-plan.md` §11.11：实时在场 R0–R8 与十项差距 G1–G10 的状态与逐片链接只在这里维护；`docs/plans/2026-11-12-live-presence-plan.md` 与 `gap-implementation-overview-20261112.md` 只留范围与索引。
- `AGENTS.md` 换成项目级精简稿：去掉与全局 `~/.dsh/AGENTS.md` 逐字重复的前 76 行，保留项目独有内容；补「Provider 配置与生成物」一节，因为 `test_provider_env_schema.py` 要求它写出 `generate_provider_env.py` 与 `provider_env.py`。

## 6. 验证读数

- `uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- 相关测试 24 个文件合跑 → 312 passed, 3 xfailed。
- `uv run python scripts/shell_build.py` → SHELL_BUILD_OK（17 个 bundle）。
- `uv run python scripts/shell_lint.py` → SHELL_LINT_OK。
- `uv run python scripts/doc_claims.py` → DOC_CLAIMS_OK。
- 全量 `uv run pytest -q` → **5047 passed, 9 skipped, 3 xfailed**（21 分 31 秒，EXIT=0；3 条 xfailed 就是三处面板待接的显式记录）。

## 7. 有意不改的条目

- **6 处 catch-all 与 3 处静默退回默认**（`pulse.py`、`audience_speaker.py`、`broadcast_alerts.py`、`broadcast_sync.py`、`cadence.py`、`gateway/audience.py`、`user_presence.py`）：与仓库自身「运行时 fail-soft」的既有做法冲突，改哪一边是产品决定。
- **7 个新文件的模块 docstring**：仓库 209 个模块里 126 个同样如此；只改这 7 个会制造新的不一致。
- **`adminBridge.send` 已删除**：没有调用者，接口成员与实现一并去掉（`useAdminSession` 走的是 `bridge.request`）。

## 7. 评审之后的继续改造（2026-11-15）

评审报告关闭后按同一套纪律继续推进，修复记录按主题归并如下；每一条都带自己的门禁，负对照都做过（把修法撤掉时该测试变红）。

- **工具运行时**：过期提案在读清单与新提案进来时各回收一次（`test_m1_tools.py`）；幂等重放回指真正认领的那条 `operation_id`，两个调用方都用它，并发认领只写一条；记忆边界取消提案时把 `cancelled` 写进存储（幽灵操作会误导重启恢复）；`tool.approvals` 的跨层回包形状（`tool.result` 加四键行）由 Core 侧测试与管理端静态断言两端钉住。
- **管理端桥接与端点**：三个写入端点缺令牌与错令牌都回 401、没有回调时回 503（`test_admin_session.py`）；关闭后不再重连、配置响应里的非字符串值不再被静默丢掉；容量摘要与技能面板都不再保留「待接」措辞，旅程改为断言渲染文本。
- **广播与读循环**：非 JSON 与二进制帧回 `bad_request` 后继续读；未认证的坏首帧关连接前留 WARNING；某个订阅者收不到广播时留一条带事件名的 WARNING，其余窗口的隔离不变（`test_ipc_bad_frame.py`、`test_ipc_emit_isolation.py`）。
- **读失败与空态分开**：`life.status` 的三块读数读坏时让命令失败（`test_life_day.py`）；仪式、地标、梗、她这一页四张卡读失败时保留上一份并显示失败（`test_temporal_ritual_surface.py`、`test_temporal_landmark_surface.py`、`test_culture_memes_surface.py`、`test_her_focus_card.py`）；会话清单、步骤历史、可引用证据三处也各自把失败说出来（`test_agreement_surface.py`、`test_project_timeline.py`）。
- **错误的先后顺序**：采纳提议与回答工具请求失败时先重读、再报错——重读会清空错误，反序会把失败提示抹掉；同类写法在管理端数据层与全部 composable 上由 `test_admin_error_ordering.py` 结构检查。
- **可选读数与可选能力**：`initiative.list` 的两个可选读数读不出来时让命令失败（`test_initiative_mode.py`），写路径保持「写进去就算成功」的处理，两条口径的差异由测试钉住。
- **仪式**：暂停或继续不存在的行回 `invalid_request`；同一行重复写「做过了」是空操作，不再多排一条下一次（`test_temporal_ritual_surface.py`）。
- **项目步骤**：并发重复提交读回真正写进去的那一条（`test_activity_step_runtime.py`）；开机回收上一个进程的尝试时把可能已花掉的占用标成 `unknown`（`test_activity_reclaim_interrupted.py`）。
- **迁移与备份**：接包先装到暂存名、改完 epoch 再换位置，并在包上先只读确认 lineage 身份（`test_migration_accept_atomic.py`）；还原完成后 epoch 转不动只降级成 `restored: true` 加 `warning`，开机那条路也不会被一个读不出的账面值弄崩（`test_backup.py`）。
- **性能**：明文头判断只读开头 15 字节（`test_sqlcipher_encryption.py` 用一份 8 MiB 文件与 `tracemalloc` 峰值量出上界）；管理端旅程进性能目录与树验收的读数见 §1。
- **文档与账**：本次改造新增的英文注释与 docstring 全部改成中文；`tool`、`initiative` 等切片文档的回包与判定口径按实现改写；钩子账本补 `culture-memes-error` 与 `her-focus-error`，总数与桶计数同步。

验证：`uv run ruff check src ../tests scripts ../scripts` 通过；各条对应的测试文件与 `shell_build.py`、`shell_lint.py`、`doc_claims.py`、`protocol_drift.py` 在每次提交前跑过，证据写在对应提交说明里。
