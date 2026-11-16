# 主动回忆说出真实内容（P0-1）

日期：2026-11-16。来源：`.scratch/humanlike-memory-conversation/report.md` 的 G2/G3 与 P0-1。
上游规格：`desktop-companion-revival.md`:128-133（候选四要素）、`recall-pending-20261023.md`。

## 1. 问题

主动回忆的改写材料只有语料原句、理由、时刻，`Candidate.relates_to_text`（用户真正
提过的那件事）只写进消息元数据供 tooltip 显示，从不进改写材料。于是当天第一次回忆
必说语料里的固定轶事「你上次说想去那家店」，无论用户实际愿望是什么；纪念日同理必说
「bug 改到凌晨三点」。改写模型拿不到真实内容，无法把占位举例换成用户说过的事。
同时，问出口的愿望不留跟进标记，`_recall_candidate` 永远取 agenda 投影的第一条，
已问过的愿望被 episode 去重拦下后整条回忆通道沉默，后面的愿望轮不到。

## 2. 改动

- `application/initiative_speaker.py`：`_compose` 增加 `relates_to_text` 入参，非空时
  在改写材料追加「这件事的真实内容：…」；`_write` 把已有的 `relates_to_text` 传入。
  `_recall_candidate` 跳过 `followed_up_at` 已写的意图；候选真正写入后，跟进标记从
  仅 `memory.pending_commitment` 扩到也含 `memory.recall_pending`。
- `persona/initiatives.py`：`REWRITE_SYSTEM_PROMPT` 要求「给了真实内容就说那件事，
  把占位举例换成真实内容」；`memory.recall` / `memory.nudge` / `anniversary.shared`
  三组变体去掉固定轶事，改为不含具体事例的通用骨架（离线回退也不编造具体事例）。
- `presence/agenda.py`：意图投影增选 `followed_up_at` 并随条目返回（只增字段，
  计划卡与既有读取方不受影响）。无新表，`followed_up_at` 列已在迁移 0064。

分层：application L3 读 cognition L2 / presence L2，向下，无新例外；无新 IPC 命令、
无新 CoreContext 属性。零 Provider 行为不变：离线仍说通用骨架原句，不假装知道具体内容。

## 3. Verification

- 新增 `tests/test_initiative_real_content.py` 4 项：改写材料含真实愿望、语料无固定
  轶事（grep 门禁）、问出口写跟进标记、下一件愿望获得机会。
- 负对照两条，均先红后绿：去掉真实内容注入 → 材料断言红；去掉跟进跳过 → 下一件断言红。
- 相关面回归：initiative / agenda / persona / recall 共 35 个测试文件 **320 passed**；
  改动文件 ruff 0.16.8 全绿。
- 真实模型读数（chat=agnes-3.0-flash，经 `build_model()` 解析本机 DPAPI 配置）：
  种下无日期愿望「想去西藏看布达拉宫」并老化 48 小时，触发回忆，实际说出
  「你之前说想去西藏看布达拉宫，我一直记着呢，后来成了吗？」，`initiative_rewritten=True`，
  内容为用户真实愿望，不再是固定轶事。探针 `.scratch/humanlike-memory-conversation/probe_recall.py`。

## 4. 诚实清单

- 改写材料携带的是意图行的 cue/action 文本（`relates_to_text`），尚未额外并入来源证据
  的整句原话引文；更深的证据引文富化另立切片。
- 未跟进愿望之间仍按 agenda 的确定性顺序（intention_id）取第一条，未做相关性/新鲜度
  排序；本片以跟进标记让后续愿望轮到开口。
- 真实模型读数只单独跑了 recall；nudge 与 anniversary 走同一条材料契约（离线已覆盖），
  未各自单独跑真实模型读数。
- 未做干净机、签名；自然度的人工盲评与多轮场景套件属 P0-3，尚未入库。
