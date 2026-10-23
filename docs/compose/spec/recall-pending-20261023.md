---
feature: recall-pending
status: 已实现并复测（P-128，人格那一列）
updated: 2026-10-23
---

# P-128：她记得你提过、还没定日子的事

## 1. 缺的是什么

标尺里有**两条**「回忆」，引擎只接了其中一条 ✓：

- `memory.pending_commitment` —— **定过日子的承诺**（P-116 ✓）：due 到了、在宽限期内，
  她问「你答应过我要整理那个东西的。整理了没？」✓；
- `memory.recall_pending` —— **你随口说过、没有日期的愿望**：「你上次说想去那家店，
  后来去了吗？」✗ **没有任何路径会说出来** ✗。

原因很具体：两条都用同一份 agenda 投影，而 `_commitment_candidate` `continue` 掉
`due_at is None` 的行（nudge 只问定过日子的）——于是**没日期的行谁都不读** ✗。

## 2. 这一片做了什么

- **同一份投影，多一个读法** ✓：`_recall_candidate` 读 `kind == "intention"` 且
  **`due_at` 为空**的行 ✓；有日期的仍然归 commitment nudge ✓（两条回忆不互相抢 ✓）。
- **「后来」得真的过去** ✓：只有 `created_at` 早于 `RECALL_MIN_AGE_HOURS = 24` 的行才算
  ✓。一小时前刚说的愿望被问「后来去了吗」不是回忆，是回执 ✗——这条是负对照。
- **投影补一列** ✓：`AgendaStore.view()` 的 intention 项带上 `created_at` ✓
  （年龄只能从这里读，不新增表、不新增迁移 ✓）。
- **四要素照旧** ✓：`relates_to = intention_id` ✓、`relates_to_text = cue`（P-127 的
  可读文本 ✓，tooltip 直接显示那句愿望 ✓）、`expires_at = 当天结束` ✓；
  `episode = recall:<id>` ✓（同一条愿望只问一次 ✓，和 nudge 的 `nudge:<id>` 同一纪律 ✓）。
- **同样的门** ✓：阶段门 ✓、日额度 ✓、冷却 ✓、一次一句 ✓——没有第二本规则书 ✓。
  `episode = recall:<id>` 让**同一条愿望只问一次** ✓；第二个测试先推进 60 分钟越过冷却，
  才验到「不是又问了，而是换了另一条（`idle.poke`）」✓——不推进时钟的话第二次会因**冷却**变
  None，断言就变成空过 ✓。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_recall_candidate.py -q
6 passed          # 投影带年龄 / 两天前的愿望被问 / 一小时前的不算 / 有日期的仍归 nudge / 只问一次 / 常量 24h

$ cd core && uv run pytest -c pytest.ini ../tests/test_recall_candidate.py \
    ../tests/test_initiative_relates_text.py ../tests/test_initiative_four_elements.py \
    ../tests/test_agenda_view.py ../tests/test_agenda_view_truncation.py \
    ../tests/test_initiative_speaker.py ../tests/test_four_elements_surface.py -q
52 passed

$ cd core && uv run ruff check src ../tests scripts ../scripts
All checks passed!
```

**顺带修的编号**：`tests/test_order_by_tiebreak_sweep.py` 的 `KNOWN_SAFE` 里，agenda 那个
站点是按行号登记的（131）✓；这一片给它前面的 SELECT 加了一行（`created_at`）✓，行号变成 132 ✓，
全量 pytest 当场报 `new site(s) ... agenda.py:132` ✓。**先核对站点没变**（仍是「有界列表、
按迭代消费、不按下标取一条」✓）再改编号 ✓，没有把「新危险」直接加进白名单 ✓。

**负对照**：把 24 小时门槛删掉（只留 `created is None`），
`test_a_plan_from_an_hour_ago_is_not_a_recollection` 当场红（实际说出 `memory.recall`，
期望是 `idle.poke`），1 failed / 4 passed；改回后 5 passed。

## 4. 边界（这一片**没有**证明的）

- **只有一句、没有追问** ✓：同一条愿望 `episode` 去重后**永远只问一次** ✓，
  被忽略也不会再提 ✗（要「过一阵再问」得先有「她可以问几次」的产品决定 ✗）。
- **只认 agenda 投影里的行** ✓：没有进入 `prospective_intentions` 的说法不会触发 ✗；
  **不读聊天原文** ✓（不在这一片重新解析用户说过什么 ✗）。
- **24 小时是声明的常数、不是学出来的** ✓：没有做「隔多久问最像人」的测量 ✗。
- **没有 e2e** ✗：全新安装造不出「两天前、无日期」的愿望 ✓，这一片靠 Core 测试 ✓；
  **没做真机目视** ✗。
- **`expires_at` 仍是当天结束** ✓（一句话的有效期 ✓），**不改变愿望本身的状态** ✓
  （问一句不等于把它标记成做过了 ✓）。

## 5. 来源

- 标尺：`docs/persona/initiatives.json` 的 `memory.recall`（trigger `memory.recall_pending`）✓
- 规格：`docs/spec/desktop-companion-revival.md:128-129`（四要素 ✓）
- 承接：`docs/compose/spec/initiative-candidates-20261023.md`（P-116：**候选源** ✓）、
  `docs/compose/spec/initiative-relates-text-20261023.md`（P-127：**可读的相关事件** ✓）
- 存根：`core/src/sora/application/initiative_speaker.py`（`_recall_candidate` ✓）、
  `core/src/sora/presence/agenda.py`（投影带 `created_at` ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-128