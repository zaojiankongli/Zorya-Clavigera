---
feature: initiative-why
status: 已实现并复测（P-114，人格那一列）
updated: 2026-10-23
---

# P-114：她先开口时，说得出来为什么

## 1. 缺的是什么

审计 G-11 的原话是：**「她为什么说这句」是"像人"和"推送"的分界** ✓。引擎一直有
一个**机器 trigger** ✓（`app.launch` / `idle.long` / `clock.late` … ✓），
但它**只活在选择器里** ✗——消息行里没有它 ✓、广播里没有它 ✓、刷新之后连
trigger 都看不到了 ✓。于是用户看到的是一句**凭空出现的话** ✗（**审计 G-11** ✓）。

## 2. 这一片做了什么（G-11 的 "why" 那一半）

- **一张声明的理由表** ✓（`persona/initiatives.py::TRIGGER_REASONS` ✓）：
  **15 个语料 trigger 各一句** ✓（「你回来了。」 ✓、「你安静了一会儿，我想看看你还在不在。」 ✓、
  「我们好久没好好说话了。」 ✓…）。**双向契约** ✓：语料新增 trigger 不写理由 →
  **测试红** ✓，理由表里的孤儿条目也会红 ✓。
- **理由进消息行** ✓（迁移 **0056** ✓：`messages.initiative_reason` ✓）：
  **插入时写** ✓、**历史读回来** ✓、**snapshot 带上** ✓、**IPC 载荷带上** ✓、
  **广播带上** ✓、**返回值带上** ✓——**刷新之后理由仍然在** ✓。
- **壳显示它** ✓（`ChatPane.vue` ✓）：只有带理由的消息（**她主动开口的那些** ✓）
  才会在气泡下面出现一行小字 **「她先开口：你回来了。」** ✓；回复没有这一行 ✓
  （回复的理由是它回的那句话 ✓）。

## 3. 门禁

- `tests/test_initiative_reason.py` **4 项** ✓：**每个语料 trigger 都有理由且无多余条目** ✓、
  **真说一句时 返回/广播/历史行 三处同一句理由** ✓、**回复没有理由** ✓、
  **壳真的显示这一行**（只有带理由的消息 ✓）。
- **结构门禁** ✓：`-k "migration or schema or adr_tables or conversation or initiative"`
  **154 passed** ✓（**迁移两份声明都改了** ✓、位置 pin 跟到 0056 ✓、
  **ADR §5 不需要改**（只加列，不新表） ✓）。
- **壳构建** ✓：22 个 bundle ✓、`SHELL_BUILD_OK` ✓。
- **浏览器 e2e** ✓：`e2e_ui` **17 步** ✓、`e2e_memory` **13 步** ✓——**全过、无页错误** ✓。
- ruff 全范围 **All checks passed** ✓。
- doc_claims **DOC_CLAIMS_OK** ✓（**迁移计数 54 → 55** ✓）。
- 全量 pytest：**3544 passed, 9 skipped, 2 warnings in 937.63s (0:15:37)** ✅
  （exit 0 ✅，在 `core/` 下跑 `uv run pytest -q` ✓，不带路径参数 ✓；总数 **3553** ✓（含 9 skipped ✓）；
  **+4 正好是这一轮新加的那一个文件** ✓，**没有一项倒退** ✓；上一轮 **3540 passed** ✓（P-113 ✓））。
- **一次被负载吹出来的时序假失败** ✓：第一次全量跑时 `test_retrieval_scale` 的**比值**断言
  （300 vs 6000 facts，2.93x > 2.8x）红了一次 ✓——当时我**同时**在跑 `e2e_memory` ✓；
  **单独重跑通过** ✓，安静重跑全量也通过 ✓。如实记下：**它是时序比值，不是这一片的回归** ✓。

## 4. 边界（这一片**没有**证明的）

- **理由是 trigger 级的，不是句子级的** ✓：同一 trigger 的不同变体**共用一句理由** ✓
  （要句子级理由，是 G-11 的**另外三个要素** ✓：`relates_to` / `expires_at` /
  `wanted_outcome` ✓——**这一片没做** ✗）。
- **理由是"我们"写的** ✓：语料里**没有** reason 字段 ✓，这 15 句是新声明的中文 ✓——
  **它像不像她会说的话，归人看** ✗。
- **旧消息没有理由** ✓（列是 NULL ✓）：迁移不回填 ✓（**不编造历史** ✓）。
- **`llm_rewrite` 仍然没有消费者** ✗（G-11 的另一半 ✓，这一片没碰 ✓）。
- **e2e 没断言这一行** ✗：那个数据目录是离线、无 Provider ✓，**主动消息没有触发** ✓
  ——这一行由 Core 单测 + 静态壳检查覆盖 ✓，**真机观感未目视** ✗。
- **没做真机目视** ✗。

## 5. 来源

- 规格：docs/persona/character.md（**主动开口** ✓）、
  docs/persona/initiatives.json（**语料 trigger** ✓）
- 审计：docs/compose/spec/persona-gap-review-20261022.md **G-11** ✓
- 承接：docs/compose/spec/initiative-speaker-20261022.md（P-93 ✓）、
  docs/compose/spec/time-initiatives-20261022.md（P-95 ✓）、
  docs/compose/spec/initiative-stage-cap-20261022.md（P-107 ✓）
- 存根：core/src/sora/persona/initiatives.py（**TRIGGER_REASONS** ✓）、
  core/src/sora/store/db.py（**迁移 0056** ✓）、
  core/src/sora/application/conversation.py（**存/读** ✓）、
  core/src/sora/ipc/handlers/conversation.py（**载荷** ✓）、
  core/src/sora/application/initiative_speaker.py（**写入原因** ✓）、
  shell/src/components/ChatPane.vue（**那一行小字** ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-114
