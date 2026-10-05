# C3-c：待确认观察的「驳回」出口 + e2e 走真实来源链（2026-10-05）

- 状态：本地验证（V1 pytest + V2 真实浏览器 e2e 9 步）；评审面自此「确认/驳回」两judgement齐备
- 服务目标：G3（共同经历影响以后但不越界）；执行计划 C3.3 的收尾子集
- 前置：`c3-step-outcome-review-20261004.md`（C3-b，本片闭其 S4 第 1 条）；
  `226237e`（F-4 步边界门，本片补完它预言的「e2e 改走真实链」）
- 不做：权威反思的撤销（走 11.9 身份回退）、`viewpoints` 来源列、prompt 注入引用、
  按项目静默观察类别

## [S1] Problem

C3-b 之后评审面只有「确认」一条路：不想要的观察永远停在待确认清单里，只进不出。
同时 F-4 的门（`226237e`）落地时留下了一个已知的半片：`life-project.e2e.mjs` 仍在用
不存在的 `"evidence:e2e-opening-request"` 当步来源——门落地的那一刻它就注定被
`source_invalidated` 拒绝，整条 e2e 实际是坏的。本片把两件事一起收掉。

## [S2] Design

### 驳回是第四个封闭态，不是删除也不是转正

`ReflectionStore.reject(reflection_id)`：只接受 `status='active' AND provisional=1` 的行，
把 `status` 改成 **`rejected`**——`active`/`archived`/`invalidated` 之外的第四个封闭态。
模型读面（`list_active`）与评审面（`list_provisional`）都按 `status='active'` 过滤，
一次状态变化同时离开两个面；行本身留下（text/evidence/created_at 不动），
作为"这个人拒绝过什么"的账本。**无迁移**：status 是开放的 TEXT 值，四态共用一列。

- **重放不能复活**：候选 id 由产物 id 确定性派生（`uuid5`），被驳回的行仍占那个主键，
  恢复扫描重报同一成功时 `ON CONFLICT DO NOTHING` 落空。
- **与 promote 对称的 no-op**：未知 id、二次驳回、对权威行驳回——都返回 None
  （权威行的退出是 11.9 的回退，不是评审面的驳回）。
- **容量归档不碰它**：`archive` 模式的计数与候选查询都限定 `status='active'`，
  被驳回的行不占 `reflections` 策略上限，也不会被改写成 `archived`（否则恢复入口
  会把它当成"容量归档、可恢复"的东西）。遗忘传播照旧：引用被遗忘时它随
  `status != 'invalidated'` 扫描进 `invalidated`——两个封闭态不冲突。
- IPC：`reflection.reject` 命令（应答类型 = 命令名，与 promote 同一契约），
  成功回 `{rejected, reflections}`，无此候选报 `reflection_error`。
- 壳：`useCompanion.rejectReflection` + `ReflectionReview.vue` 的「不是她的」按钮
  （`data-testid="reject-reflection"`），失败文案如实说"驳回没有成功，这条观察仍然
  停在待确认里"。

### 评审面清空后必须回到安静默认态（e2e 撞出的组件缺陷）

`expanded` 活在组件实例里，而 section 的卸载只是内部 `v-if`——确认/驳回清空队列后
组件实例还在，`expanded` 仍是 true，下一条候选到来时评审面**直接是展开的**：
设计说的是"安静是正常状态"，这等于新观察默认大声。修法：watch 候选数
`>0 → 0` 时把 `expanded` 与 `failure` 复位。这条不改，e2e 的第二次评审交互
（先点展开）会把面板点合上。

### e2e 走真实链：turn → evidence → citable → 步来源

`life-project.e2e.mjs` 的项目夹具改为：`conversation.send` 发一条真实消息
（回合异步跑，ack 即返回）→ 轮询 `evidence.recent`（与壳同一选择器面）直到出现
`user_turn` 条目 → 取其 `evidence_id`（原始 id，无前缀）填进
`project.next_step.set` 的 `source_evidence_id`。门由此被真实 exercised：
假 id 已经进不了这扇门（第一轮运行当场抓到 `missing source refs:
evidence:evidence:e2e-opening-request` 的拒绝截图）。新增第 7 步：第二步完成 →
评审面出现 → 点驳回 → 队列消失。

### e2e 数据根改为「Core 自建」（本机环境 quirk，如实记）

两个 e2e 原先 `mkdtempSync` 预建数据根。本机实测：node 预建的目录对 Core 进程
**拒发文件创建**（`probe.txt` 写入 `PermissionError`，`state.db` 建库报
`SQLITE_CANTOPEN`），而 python 自建目录 10/10 正常——跨进程 5/5 复现，
延迟 2 秒与 chmod 0o777 都无效，后台模式同样失败。修法是语义上更干净的那种：
e2e 只保留一个随机后缀的**不存在**路径，数据根整棵树（含子目录与库文件）由
Core 自己引导创建。`memory.e2e.mjs` 同形同修。

## [S3] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `tests/test_reflection_reject_exit.py`（新增 6 例：两读面同时离开 / 重放不复活（走生产观察者路径）/ 权威行·未知 id·二次驳回三重 no-op / 容量归档不碰驳回行（上限读回断言）/ IPC 真实 WS 可达 + 权威清单不含驳回行 / 无 store 报 unavailable） | **6 passed** |
| `shell/e2e/life-project.e2e.mjs`（9 步，第 7 步为新增：真实浏览器里第二条候选点「不是她的」→ 队列消失） | `LIFE_PROJECT_E2E_OK 9 step(s)` |
| `scripts/e2e_memory.py`（协议改了，按仓规必跑） | `SHELL_E2E_OK`，11 步 |
| `scripts/shell_build.py`（vue-tsc + vite，组件 watch 修改后复跑） | `SHELL_BUILD_OK` |
| `scripts/generate_protocol.py` | schema/ts/fixtures 三处重生成，`envelope.ts` 命令并集 +1 |
| `uv run ruff check src ../tests scripts ../scripts` | All checks passed |
| 全量 `uv run pytest -q`（core/ 下无参） | **1734 passed, 9 skipped, 3 xfailed**（较上批 +10：F-4 的 4 条 + 本片 6 条），PYTEST EXIT=0 |

## [S4] Limitations / not accepted

1. 驳回不留"谁在何时驳回"的审计列：promote 也不留，评审面的账本语义当前就是
   状态本身；要升级成带时间戳/操作者的复审账本应与 promote 一起设计（单开一片）。
2. 驳回按观察逐条生效：同一项目后续步骤的新候选照常产生。若产品要"按项目静默
   某类观察"，属新的产品语义，未做。
3. prompt 注入证据引用、归纳路径判定、真模型下的 usefulness：C3-b 的开放项照旧。
4. e2e 数据根 quirk 的根因（本机沙箱对 node 所建目录的 ACL 怪癖）没有继续深挖——
   修法选了语义更干净的"Core 自建数据根"，对非本机环境同样正确；根因若日后影响
   其他 node→python 写入场景，另案。
5. 不把本片说成「C3 完成」：S4 第 3 条所列仍开放，D4/F1/F2 照旧。
