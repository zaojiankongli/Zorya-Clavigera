---
feature: c1-memory-continuity
status: locally-verified
updated: 2026-09-19
implementation-baseline: 1242d86
implementation-state: uncommitted-worktree
---

# C1：有来源的事实与可控遗忘

## 交付范围

本片落实[唯一路线图 11.1](../../spec/sora-overall-plan.md#execution-queue)：
用户告诉早空的事情应有依据，纠正应改变后续相处，要求忘记后旧来源不能继续影响新回复。
本片完成显式事实、来源查看、字面检索与有限范围的遗忘连续性，尚非完整的类人记忆。
所有改动基于 `1242d86` 后的当前工作区，尚未创建提交。

| 用户行为 | 已接通行为与实现入口 |
|---|---|
| 分别说喜欢咖啡和音乐 | [encoding.py](../../../core/src/sora/cognition/encoding.py) 保守抽取自述；[store.py](../../../core/src/sora/cognition/store.py) 保留不同对象的偏好，不再同 predicate 全覆盖 |
| 改口不喜欢咖啡、换称呼 | 同对象相反偏好或标量称呼产生取代关系；历史来源不能晚到覆盖新说法；当前有依据的称呼优先于 onboarding 缓存 |
| 查询或查看记忆依据 | [retrieval.py](../../../core/src/sora/cognition/retrieval.py) 提供中文字段线索、字面检索、空结果与 trace；`memory.explain` 返回原话、时间、消息 ID、来源与直接前一版本 |
| 要求忘记 | [lifecycle.py](../../../core/src/sora/cognition/lifecycle.py) 在事务内关闭同值历史版本、来源及共享来源事实，失效已有 Episode/反思引用，清理搜索、索引缓存、outbox 载荷与短期上下文 |
| 忘记时仍在回复或等待工具批准 | [runs.py](../../../core/src/sora/runtime/runs.py) 串行化 send/forget，取消并等待旧生成退出，撤销待处理工具；上下文 revision 隔离旧历史与工具附件 |
| 重启或重新告诉她 | 旧证据墓碑继续生效，新证据可重新学习；遗忘或纠正后的昵称不会从旧参数中复活；回拨时钟不绕过 revision |
| 从旧数据库升级 | [db.py](../../../core/src/sora/store/db.py) 的 `0020_memory_continuity` 回填来源并关闭旧删除路径；显式迁移事务覆盖 DDL，失败回滚后可重试 |

无来源 proposal 的置信度最高为 0.35，不能取代已有明确来源的事实；收到新的明确证据后才可提升。
检索结果带来源及认识状态进入 persona，不把模型推断写成用户陈述。
本轮未增加远程服务、模型依赖或默认配置；SQLite 仍是事实库，六类 Provider 未配置时均关闭。

## 壳与协议修复

[SettingsPanel.vue](../../../shell/src/components/SettingsPanel.vue) 已提供中文事实名称、
原话与历史依据、遗忘确认及当前影响范围；移除记忆列表的固定高度限制，窄窗口能看到完整确认按钮。

浏览器流程暴露出原壳使用非 UUID 命令 ID，且只按响应类型完成请求。
[App.vue](../../../shell/src/App.vue) 改为 UUID，并以可选 `reply_to` 关联 Core 应答；
超时、关闭和发送失败会释放监听器。命令错误也带关联 ID，广播保持空关联。
Schema、TypeScript 和 fixtures 已重新生成；协议语义已写入
[ADR-06](../../spec/companion-architecture-v2.md#adr-06保留-loopback-ws不为未来手机先建公网网关)。
生成器统一输出 LF，避免 Windows 生成文件产生换行噪声。

聊天列表使用 Core 确认的用户消息，修复本地回显与服务端事件重复显示；发送等待期间防止重复提交。
移除 `conversation.send` 强制 `offline=True`，persona 的能力说明跟随实际 model profile。
烟测输出中的启动 token 已脱敏；token 仍只在首条 auth 消息传送，不进入 URL。
原生启动检查发现 Uvicorn 的 HTTP 日志写入握手 stdout，壳关闭读取端后持续报错；
[app.py](../../../core/src/sora/app.py) 已把 access 日志送到 stderr。
烟测在 READY 后主动关闭 stdout 读取端，再连续请求 health 和完成鉴权，检查日志无错误且不含 token。

## 遗忘的实际边界

- 来源粒度是整条消息。同一句中的多项事实，以及经共享来源连接的事实，会一起失效；独立来源的其他偏好保留。下一步需要证据片段和更细的派生关系，当前 UI 已提示连带影响。
- 遗忘关闭有效使用路径，原始聊天与证据账本仍保留用于管理；本片不提供物理擦除，也不代表 SQLite、备份或 Vault 已全量加密。
- 为隔离间接提及，遗忘会开始新的模型上下文边界，并保守抑制旧 care/agreement/boundary 附件。旧关怀偏好与相处约定需重新确认，尚未实现逐条来源重算。
- 失效已覆盖事实、其来源、已建立引用的 Episode/反思、工作记忆、索引载荷、对话/工具上下文；世界知识、实体、文化等 owner 尚未全部接入。任意反思证据引用仍需存在性与类型校验，旧无效引用也需治理。
- 编码与中文召回是有限规则和字面检索，不能覆盖所有引用、隐喻、指代、列表、讽刺或语义改写。Episode 目前只接失效，未实现完整共同经历生命周期和多视角 Appraisal。
- 并发控制目前围绕运行中的单 Core 回合与遗忘，不等于全域不可变 snapshot/proposal/CAS 提交协议；跨进程/崩溃全过程仍需后续验证。

## Verification

日期：2026-09-19；环境：当前 Windows 开发机、Python 3.12 项目环境、隔离临时 SQLite，
模型和语音使用 offline/disabled。所有结果来自本轮工作区检查，历史真实 Provider 报告不计入。

| 检查 | 命令 / 场景 | 结果与范围 |
|---|---|---|
| Core 全量 | `cd core; uv run pytest -q` | **396 passed**，72.58 秒；含 19 项记忆存储/迁移连续性用例，以及运行时取消、迟到结果、工具、重启、时钟回拨和称呼隔离 |
| 鉴权关联补测 | `uv run pytest -c pyproject.toml -q ../tests/test_ipc.py ../tests/test_onboarding.py` | **13 passed**；全量之后补上鉴权拒绝的 `reply_to`，接受与拒绝均有请求关联断言 |
| Core lint | `uv run ruff check src ../tests scripts/generate_protocol.py scripts/acceptance_smoke.py` | 最后日志修复后通过 |
| 前端 | `cd shell; pnpm build` | Vue/TS 类型检查与 Vite 构建通过 |
| 协议 | `uv run python scripts/generate_protocol.py` | Schema/TS/fixtures 生成与 fixture 解析通过；WS 测试覆盖两条同类型命令和错误的关联 |
| 启动/鉴权 | `uv run python scripts/acceptance_smoke.py` | 最后日志修复后通过；握手读取端关闭后 3 次 health 正常、六类 Provider disabled、有效 auth 通过、错误 auth 拒绝；access 日志在 stderr，无日志错误或完整 token |
| 原有中文用例 | `uv run python scripts/eval_c0_chinese.py` | **8/8**；范围仍是 C0 的规则/召回/共同故事用例 |
| 浏览器用户流程 | `cd shell; node e2e/memory.e2e.mjs` | **6 步通过**：引导/鉴权、多值偏好、来源查看、确认遗忘、刷新/重新学习、无 pageerror；每次发送仅一条用户消息 |
| 旧数据升级 | 合成 0019 数据 -> 0020；在建 retrieval trace 表时注入异常 | 同值历史/共享来源/多跳反思失效，匹配旧昵称清除；DDL 和新增列回滚，保留旧库，重试与重复运行通过 |
| 原生开发启动 | Tauri dev，隔离数据目录与当前源码 Core；前端使用空闲端口 1432 | Rust 开发构建、壳接收 READY、WS 接入和 3 次 health 请求通过；六类 Provider disabled，无 stdout 日志报错 |
| 文档与补丁 | 163 个相对链接/锚点；`git diff --check` | 通过 |

全量检查之后仅补了鉴权错误关联与日志通道隔离，分别用上述定向测试、烟测和原生启动复验；
396 是本轮全量运行的结果，未声称在最后两项修复后再次运行全量。

浏览器使用真实 Python Core 与 WebSocket，只替换 Tauri 启动和健康查询桥。
截图检查覆盖 1280×900 和 390×844，窄窗口记忆确认区域无水平溢出。
产物在本地 `output/playwright/memory/`：`desktop-source.png`、`narrow-forget.png` 和 `report.json`；
生成产物已忽略，不包含 Provider 凭据或 WS token。它们不等同于原生窗口/音频/安装验收。
原生开发预览的数据位于 `%LOCALAPPDATA%\Sora\dev-c1-20260919`，日志位于
`output/playwright/native-preview.*.log`。`http://127.0.0.1:1432/` 是前端开发服务，
完整使用依赖同时启动的 Tauri 窗口；普通浏览器没有原生桥。
本次原生检查只覆盖构建、启动、连接和健康状态，未完成原生 UI 全流程或音频交互验收。

全量测试仍有 3 条非失败警告：Starlette/httpx 和 anyio 的弃用警告，
以及在 goals 测试附近触发的一条 SQLAlchemy 未归还连接告警，连接来源尚未定位。
原生启动另有 Uvicorn `websockets` 实现的弃用提示，当前连接正常，尚未改选实现。
这轮没有重新验证真实 Chat/ASR/TTS/Omni、冻结包、干净 Windows、生产签名、实际双机迁移或长期试用。
迁移故障测试是异常注入，不声称覆盖所有断电或进程被杀场景。

## 后续接口

后续顺序只维护在[路线图 11.2 起](../../spec/sora-overall-plan.md#execution-queue)。
先建立统一认知提交、带类型的来源校验与 owner 失效责任，再实现 Episode 和多视角评价。
后者需要保存“发生了什么、当时如何理解、后来为何改变理解”，并使情绪、关系与活动使用同一已提交状态。
本片的事实来源、墓碑、revision 与检索 trace 是这些能力的基础，不用更多摘要替代后续设计。
