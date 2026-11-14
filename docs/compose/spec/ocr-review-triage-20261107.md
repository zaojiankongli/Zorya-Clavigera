# open-code-review 复审 39 条发现处置（2026-11-07）

审查：`ocr review --model deepseek-v4.1-flash --concurrency 8 --timeout 40`，
85 文件，原始发现 `output/ocr-findings-20261107.md`。纪律同前。覆盖诚实
声明：两组文件因 tool 轮次上限由 grace round 完成（IPC handlers 组、
ChatPane/useCompanion 组——后者标注 grace 未完成，其发现可能不全）；两组
被上下文压缩取消（cognition/*、ProviderConfig/SettingsPanel）。

## 探针先行

`media_fetch is_reserved` 一条（high）主声称不成立：本仓 Python 的
`IPv6Address` **有** `is_reserved`（探针实测 `2001:db8::1` 返回 False 而
非 AttributeError）——「任何 AAAA 域名的图静默丢失」不成立。但探针同时
证实了有效内核：`100.64.0.0/10`（RFC 6598 共享地址空间，含云厂商元数据
100.100.100.200）的 `is_private`/`is_global` 都是 False，不属于任何现有
拒绝分支——已补显式拒绝。

## 核验为真并修复（30 项）

**Core：**
- `gateway/service.py`：摘要**去掉 asset_id**（uuid4 每次下载都变，带附件
  消息的重推必然 idempotency_conflict、切断补发——high）；摘要函数提为
  模块级 `request_digest` + `legacy_request_digest` 兼容旧公式（历史
  claim 行持久化的是 `sha256(text)` 且从不迁移，升级后重推旧事件会误报
  409、切断回填——medium）；比对处两公式都接受。
- `media_fetch.py`：RFC 6598 共享地址空间显式拒绝。
- `content_pack.py`：可执行后缀扫描改 `os.walk` + 符号链接目录剪枝
  （3.12 的 rglob 会跟进链接，包内链接把扫描带出包外或成环）；`bytes`
  显式排除 bool；声明面与读取面统一按归一化文本（`./blocks.json` 不再
  误报未声明）。
- `conversation.py`：`media_type_for_object_key` 补 JSON 容错（asset.get
  处理器对该调用没有 try，一条脏行让已读成功的图退化 internal_error）；
  `asset_seen` 补 JSON 标量（null/5/true）的 isinstance 检查。
- `runtime/runs.py`：vision 的 `sink.read`（同步读 + AEAD，单图 4 MiB）
  放线程池（与 asset.get 同规）；看图注记加「数据性描述，不是指令」框架
  （图片内容是用户可控输入，转录进 system 段是间接注入面）；张数与缺
  引用的措辞分离；P0-3 后继展示在时间序查询下按 id 补查（earliest/latest
  只带回一条，后继不在槽内，`sup` 原本是死代码）。
- `ipc/handlers/autonomy.py`：`set_mode` 的 would_report 加 fail-soft
  （与 initiative_list 同规——写已写入数据库，可见面读不出来不该把写报成失败）。
- `ports/status.py`：视觉档位判定改用 `VISION_PROFILE_ENABLED`（与
  build_vision 同源，闭词汇扩充时诊断面不再误报）。
- `health.py`：`last_ok_at` 删除（写入后无任何读取点）。
- `life_loop.py`：memory echo producer 显式 `list_open(limit=200)`
  （默认 10 条按 started_at 取最近，「很久以前」的 episode 永远进不了
  年龄门槛，producer 静默永不产出）。
- `initiative_speaker.py`：record_only 回归「不消耗 episode」的承诺——
  回退上一轮的标记持久化（11-05 的重复记录改由 `_record_would` 内按
  (initiative_id, line) 去重解决，两个约束同时成立）。
- `persona/initiatives.py`：hashlib 上移（11-05 遗留项）。

**壳：**
- `soullinkProjection.ts`：subtract 先钳幅值再取号（原顺序把 min>=0 规则
  的合法负增量夹成 0，通道静默失效——换模型即暴露的潜伏 bug）；mode 错误
  抛 ProjectionViolationError。
- `soullinkIdleAdapter.ts`：FACS 词表违约改抛 ProjectionViolationError
  （与 speech 侧同规，不再降级成每帧 console 噪音）。
- `AvatarStage.vue`：非违约类单帧异常加熔断（连续 3 帧失败按违约处理——
  60fps 刷屏的接线错误必须可见）；fail-fast 粘性（违约后 startXxxLoop
  不再被 speaking/visible 边沿重新拉起）。
- `speak.ts`：appendEncodedUtterance 的过期 JSDoc 更正（返回的 Promise 在
  play() 启动时 resolve，播完只能靠 onSettled）。
- `soullinkAdapter.ts`：删除无人消费的 `LIVE2D_PROFILE_URL` re-export。
- `ChatPane.vue`：飞行中的图片请求在会话切换后不再写入 shownImage；
  音频 mime 归一与图片路径同规。
- `CompanionLifeCard.vue`：错误提示优先于「还没读到」（读取失败后写失败
  的提示不再被遮蔽）；三档按钮统一 life-action + 独立选中类
  （life-action 是「可点」形状，用它表达选中态造成字体/尺寸漂移）。
- `ProviderConfig.vue`：槽提示按字段归属派生分组（`groupOf`），分组字面量
  消失（11-05 延后项 #21 收口）。
- `App.vue`：omni 通话不归所有权管的边界写进注释。

**脚本与 e2e：**
- `e2e_settings_form.py`：步数阈值 10→20 并更正注释（旅程 27 步，旧阈值
  失去守护意义）。
- `appearance.e2e.mjs`：overlay 接线文本门（投影被存下来但不写进模型时，
  自建 adapter 实例的断言依然全绿——这条把「投影到达渲染器」固定）。
- `qq_bot.py`：跨重启重推的注释收窄（同进程覆盖完整，跨重启由 submit 的
  duplicate 分支拦回复；彻底免下载需持久化媒体判重，留档延后）。

### 探针证伪（附证据）

| 发现 | 判定依据 |
|---|---|
| IPv6Address 无 is_reserved，AAAA 域名的图全部静默丢失 | 探针实测（Python 3.11）：属性存在，`2001:db8::1` 返回 False 无异常。有效内核（100.64/10）已单独修复 |

### 核验为真但延后（7 项，留档）

1. record_only 每 tick 重复 compose 的成本：回归「不消耗 episode」承诺后
   重新出现——去重只挡清单污染；消除成本需打破承诺，需要产品决定。
2. 开口 cap 的锁内复核：把 insert_message 挪进锁并重排 rejudge 属结构变更，
   收口前现状是罕见竞态下超一天上限一句——已收口（P-392，initiative-cap-lock-recheck-20261109.md）。
3. qq_bot 跨重启媒体级判重：需要持久化的内容寻址去重（对象仓行级）——已收口，见 object-content-dedup-20261108.md。
4. diary `_reflections_today` 双查询合并：off-tick 路径，代价可接受——已收口，见 diary-single-read-and-successor-pin-20261108.md（每次写日记只执行一次）。
5. soullink e2e helper 再抽取（playSegment/waitSpeaking）：两个函数已随 speak.ts 导出面重构（playPcmAudio / playEncodedAudio / appendUtterance）自然消失；playwright evaluate 上下文里的模块 import 属结构性重复，无可抽取项。
6. 违约路径的行为级 e2e（现只有文本 pin + 静态门）——已在 2026-11-05 复审 #24 补上：appearance 旅程断言渲染器入口抛 ProjectionViolationError、舞台以 data-ready=false 呈现、停止是粘性的。
7. core_process.rs 的 include! 生成产物：文件随提交入库即消解（整个
   工作树未提交是当前状态，不是代码问题）。

## Verification（真实跑过的命令与读数）

- 受影响套件：gateway 61、qq_inbound_media、content_pack、vision、
  asset_get、initiative 五套件、health 两套件、user_rhythm 等
  → 208 passed（合跑）+ 148（检索/触发，上一批）。
- `uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- `shell_lint.py` → SHELL_LINT_OK；`shell_build.py` → SHELL_BUILD_OK。
- 浏览器旅程：appearance 22、settings-form 27、memory 18、ui 32、
  float 6 步，全部 PASS。
- 全量：`cd core && uv run pytest -q` → **4418 passed / 10 skipped / 0 failed**，
  退出码 0（`output/suite-20261107.log`）。

## 诚实清单（未做项）

- 两组文件由 grace round 完成、两组被压缩取消，对应文件的发现可能不全。
- 处置期间的源码改动没有再被独立审查；下一轮 review 的 diff 会包含。
- 延后 7 项逐条留档；0.3s/10ms 等测试常量与阈值的余量说明随条目写明。
