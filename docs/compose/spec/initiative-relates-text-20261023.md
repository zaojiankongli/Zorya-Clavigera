---
feature: initiative-relates-text
status: 已实现并复测（P-127，人格那一列）
updated: 2026-10-23
---

# P-127：相关事件读得懂（id 换成一句话）

## 1. 缺的是什么

P-125 把四要素放进了消息行 ✓（`initiative_relates_to` 三个字段 ✓），P-126 把它们放进了 tooltip ✓。
可「相关事件」那一行印的是**原始 id** ✗——`相关事件：4f3a1c…` 是行键，不是人能读的话 ✗；
而壳（`shell/`）没有库、也没有按类型查行的通道，自己翻不了 ✗。

## 2. 这一片做了什么

- **在说话的那一刻解析** ✓：`Candidate` 数据类（`initiative_speaker.py`）多带一个
  `relates_to_text` ✓，由**仍然握着源行**的那个 producer 填：
  - 纪念日 → landmark 的 `label`（人自己给那天起的名字）✓；
  - 约定 → `cue`（人自己写下的承诺）✓；
  - 念头 → **通用短语**「她最近在想的一件事」✓。
- **存在消息行上** ✓：新迁移 `0058_initiative_relates_text` 给 `messages` 加一列
  `initiative_relates_to_text` ✓——源行后来被拿走（landmark 被删、约定被关），
  她也仍然说得清当时指的是什么 ✓。**只加列、不改 ADR** ✓。
- **随四要素一起走** ✓：`insert_message` ✓、历史读面 ✓、`snapshot` ✓、IPC
  `conversation.history` ✓、`conversation.message` 广播 ✓、返回值 ✓——
  刷新后仍在 ✓。
- **壳** ✓：`ChatMessage.initiative_relates_to_text` ✓；tooltip 用它 ✓，**id 不作为回退**
  ✓（`相关事件：4f3a…` 只会看起来像个答案 ✓）；**有效期本地化** ✓（`expiryLabel`：
  当天写「今天 23:59」，别的日子写「10月26日 23:59」✓，ISO 串不再进 tooltip ✓）。

## 3. 隐私边界（这一片最要紧的决定）

念头（`life.reflection`）的正文是**她的私密内心** ✓，按项目硬约束「private inner 不默认外传」
**不能**借这次解析把一行私密笔记送进聊天气泡 ✓。现有的念头候选本来也只说「她最近在想一件事」、
不读回正文 ✓；所以这一列对念头只写通用短语 ✓，**不写 `row["text"]`** ✓。

负对照就固定在这里：`tests/test_initiative_relates_text.py` 往库里写一条正文为
「我其实有点怕被丢下」的念头 ✓，断言 `relates_to_text` 是通用短语、**该字符串不出现在**
返回值 / 广播 / 历史行 ✓。把实现改成 `str(row.get("text") or "")` 会让这三条断言全红 ✓。

## 4. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_initiative_relates_text.py -q
4 passed                     # 纪念日原话 / 承诺原文 / 念头不泄露 / 钟点句无相关事件

$ cd core && uv run pytest -c pytest.ini ../tests/test_four_elements_surface.py -q
5 passed                     # +2：tooltip 用可读文本（不再印 id）、有效期本地化

$ cd core && uv run pytest -c pytest.ini ../tests/test_goal_types.py ../tests/test_schema_generation_guard.py \
    ../tests/test_adr_tables.py ../tests/test_ddl_single_source.py ../tests/test_perf_hotpaths.py \
    ../tests/test_assertion_revision.py -q
61 passed                    # 迁移尾部 pin 0057 -> 0058；schema 守卫与 ADR 表组同步

$ cd core && uv run ruff check src ../tests scripts ../scripts
All checks passed!

$ cd shell && pnpm lint
exit=0                       # 类型感知契约仍然全绿

$ cd shell && pnpm build
exit=0                       # 22 个 js bundle

$ cd core && uv run python scripts/e2e_ui.py
PASS  a proactive line is visible with its reason and four elements
SHELL_UI_E2E_OK              (19 步，无页错误)
```

## 5. 边界（这一片**没有**证明的）

- **相关的念头只有通用短语** ✓：工具条说不清「哪一件」，只能说不涉及正文的类别 ✓
  （要说得更细，就得先有一个「她能公开哪些念头」的产品决定 ✓，这一片没做 ✗）。
- **文本是说话那一刻的快照** ✓：源行后来被改名/删除，消息里的文字不变 ✓（有意 ✓）；
  没有做「点进去看原行」的跳转 ✗。
- **旧消息没有相关事件行** ✓：迁移前写下的主动消息没有这一列的值 ✓，
  tooltip 少一行而不是印 id ✓；**没有回填历史** ✗（旧 id 仍在 `initiative_relates_to` 里 ✓，
  但解析它需要当时的源行，可能已被删 ✓）。
- **有效期仍由 Core 给的是 ISO 串** ✓，只是壳显示时本地化 ✓；**跨时区/跨语言只做了 zh-CN** ✗。
- **没有做真机目视** ✗；e2e 断言的是 tooltip 属性 ✓（不是悬停截图 ✗）。

## 6. 来源

- 承接：`docs/compose/spec/initiative-four-elements-20261023.md`（P-125：**三个字段** ✓）、
  `docs/compose/spec/four-elements-surface-20261023.md`（P-126：**tooltip** ✓）
- 规格：`docs/spec/desktop-companion-revival.md:128-129`（四要素 ✓）
- 硬约束：AGENTS.md「Reflection 必须带 evidence；private inner 不默认外传」✓
- 存根：`core/src/sora/application/initiative_speaker.py`（`Candidate.relates_to_text` ✓）、
  `core/src/sora/store/db.py`（`0058_initiative_relates_text` ✓）、
  `shell/src/components/ChatPane.vue`（`whyTitle` / `expiryLabel` ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-127