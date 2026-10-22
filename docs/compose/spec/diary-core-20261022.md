---
feature: diary-core
status: 已实现并复测（P-110，人格那一列；Core 半边）
updated: 2026-10-22
---

# P-110：日记的 Core 半边——一天一篇，从发生过的事写

## 1. 缺的是什么

人格标尺有**一整份日记标尺** ✓（docs/persona/diary-samples.md ✓：**10 篇样例** ✓、
**三条硬要求** ✓——有具体细节／有主观偏见／有没说完的话 ✓、格式
「day / stage / mood / activity / anchors」 ✓）；system-prompt 写着「**日记 | 1 篇/天**」 ✓；
产品规格写着**主窗口包含日记** ✓。引擎里：**零** ✗（**审计 G-09** ✓）——
没有表、没有写入器、没有命令、没有界面 ✓。

## 2. 这一片做了什么（**Core 半边**）

- **一张表** ✓（`diary_entries` ✓，迁移 **0055** ✓）：
  `day` **NOT NULL UNIQUE** ✓——**「一天一篇」是 schema 事实** ✓，
  不是调用方的承诺 ✓；`stage / mood / activity / anchors_json / content / source` ✓。
  **单一 DDL 源** ✓（`ensure_diary_tables` ✓，迁移与 `DiaryStore.ensure_schema` 共用 ✓）；
  **ADR §5 表组同步** ✓（`inner_life…` 那一行 ✓）。
- **一个存储面** ✓（`DiaryStore` ✓）：`today` / `recent` / `write_once` ✓
  （第二次同一天返回 None ✓）。
- **一个写入器** ✓（`DiaryWriter` ✓）：**只从已经存在的行取材** ✓
  （**她的一天** `life_day_events` ✓、**情绪读数** ✓、**关系阶段** ✓），
  让模型写**正文** ✓；**头部四个标签是真实读数** ✓（mood 用现有的
  `presentation_from_mood` 映射 ✓、activity 由当天事件种类决定 ✓、anchors 取当天摘要 ✓）。
  受控调用 ✓：**一次请求** ✓、**无工具** ✓、**墙钟 60 秒** ✓、
  输出上限 **2000 token** ✓（**实测定为 800 后，思考链把 800 全吃掉、正文为空** ✓；
  见 P-112 `docs/compose/spec/diary-real-drafts-20261023.md` ✓）、
  **正文上限 1200 字** ✓（截断带省略号 ✓）。
- **诚实的安静** ✓：**离线 profile 不写、也不调模型** ✓（零 Provider 硬约束 ✓）；
  **空日不写、连请求都不发** ✓（**空日如实为空** ✓）；**当天已有 → 不写** ✓；
  **模型失败/超时/空文本 → 不写也不抛** ✓（没有日记不是坏应用 ✓）。
- **挂在心跳上** ✓（`_life_tick` ✓）：日记是一次**后台模型调用** ✓，所以**跟自主开关走** ✓；
  写成功广播 **`diary.state`** ✓。
- **IPC 读面** ✓：`diary.today` / `diary.recent` ✓（`diary.state` 载荷 ✓），
  协议重新生成 ✓（两条命令 + 一个事件 ✓）。

## 3. 门禁

- `tests/test_diary.py` **6 项** ✓：**一天一条 / 第二天才有第二条** ✓、
  **离线 profile 不写也不调模型** ✓、**空日不发请求** ✓、
  **有素材只写一次**（**第二次 tick 不再调模型** ✓、**头部来自真实读数** ✓、
  **提示词带着当天事实与关系阶段、且没有工具** ✓）、
  **模型失败不写也不抛** ✓、**IPC 读得到今天与最近几条、没有时是 null/空** ✓。
- **结构门禁** ✓：`test_adr_tables` ✓（**ADR §5 与实际 schema 双向对上** ✓）、
  `test_ddl_single_source` ✓、协议零漂移 ✓、`test_core_context_contract` ✓
  （`ctx.diary` 是声明过的属性 ✓）——**相关 176 项 passed** ✓。
- **协议重新生成** ✓（`envelope.ts` ✓）；**壳构建** ✓（22 bundle ✓、SHELL_BUILD_OK ✓）；
  **浏览器 e2e** ✓（`e2e_ui` **16 步** ✓、**无页错误** ✓）。
- **一处被门禁当场抓住的漏注册** ✓：第一次全量跑时 **52 项红** ✓——报的是
  「**库在 0055、这个构建只认到 0054**」 ✓：迁移有**两份声明** ✓（`MIGRATION_IDS` 与
  `_numbered_migrations` ✓），**这一片只加了后者** ✗。补上之后尾巴 **position pin** 也跟着走 ✓
  （`test_goal_types` ✓，它本来就是**每次追加都要移动**的位置 pin ✓）。
  **门在工作** ✓——这正是「一个迁移存在但没注册就永远不会跑」那条测试的意义 ✓。
- ruff 全范围 **All checks passed** ✓。
- doc_claims **DOC_CLAIMS_OK** ✓。
- 全量 pytest：**3527 passed, 9 skipped, 2 warnings in 881.88s (0:14:41)** ✅
  （exit 0 ✅，在 `core/` 下跑 `uv run pytest -q` ✓，不带路径参数 ✓；总数 **3536** ✓（含 9 skipped ✓）；
  **+6 正好是这一轮新加的那一个文件** ✓，**没有一项倒退** ✓；上一轮 **3521 passed** ✓（P-109 ✓））。

## 4. 边界（这一片**没有**证明的）

- **没有界面** ✗：主窗口的日记面板**没做** ✓（这一片是 **Core 半边** ✓——
  命令与事件已经在了 ✓，接下来才是壳 ✓）。
- **没有真模型跑过** ✗：写入器的测试用**假模型** ✓；**真实网关会写成什么样** ✓
  **没有人看过** ✗——**三条硬要求是否达到，仍然归人看** ✓（标尺里那 10 篇样例 ✓）。
- **一天一条是「本地日」** ✓；**跨时区移动** ✓ 会让同一天可能换边 ✓
  （与 her-day 的 `day` 语义一致 ✓，但没有像 life_day 那样做重标注 ✗）。
- **空日不写** ✓：没有 `life_day_events` 就没有日记 ✓——**她今天只聊了天** ✓
  也**不会**有一篇 ✓（聊天回合不是「她的一天」的事实行 ✓）；这是**边界** ✓，
  不是 bug ✓，但**读者应该知道** ✓。
- **自主开关关着就没有日记** ✓（它挂在心跳上 ✓）——**这是选择** ✓：
  后台模型调用不该在用户没同意时发生 ✓。
- **头部的 activity 只有两种词** ✓（「做事」/「按安排」 ✓）：引擎还没有更细的活动面 ✓。
- **没做真机目视** ✗。

## 5. 来源

- 规格：docs/persona/diary-samples.md（**三条硬要求与格式** ✓）、
  docs/persona/system-prompt.md（**一天一篇** ✓）、
  docs/spec/desktop-companion-revival.md（**主窗口包含日记** ✓）
- 审计：docs/compose/spec/persona-gap-review-20261022.md **G-09** ✓
- 存根：core/src/sora/store/db.py（**0055 + ensure_diary_tables** ✓）、
  core/src/sora/application/diary.py（新 ✓）、
  core/src/sora/ipc/handlers/diary.py（新 ✓）、
  core/src/sora/app.py（**心跳里写、ctx.diary** ✓）、
  core/src/sora/protocol/messages.py（**两条命令 + 一个事件** ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-110
