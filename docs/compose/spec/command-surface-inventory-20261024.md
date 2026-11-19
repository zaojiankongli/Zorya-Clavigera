---
feature: command-surface-inventory
status: 已实现并复测（P-155 建账；P-156 关掉一条、改判一条；P-159 增「等设计」桶）
updated: 2026-10-24
---

# P-155 / P-156 / P-159：每条命令的归宿

## 1. 缺的是什么

「能力在，入口不在」这条线一连做了九片（P-142 / P-146 / P-147 / P-148 / P-149 / P-150 /
P-152 / P-153 / P-154），每一片都是**先发现、再补**。可是**发现**一直靠人肉扫描：登记命令 182 条，
壳里引用 142 条，剩下 40 条**没人知道**是「故意没界面」还是「忘了做」。

这一片把这张表**固定进测试**（tests/test_command_surface_inventory.py）。

## 2. 四个「故意没有界面」的桶 + 一个「等设计」

| 桶 | 含义 | 条数 |
|---|---|---|
| NO_UI_MAINTENANCE | 运维 / CLI / 索引 / 迁移 / 诊断：本来就不该有界面 | 13 |
| NO_UI_BY_PUSH | 读的东西随 core.snapshot 推给壳，单独一条读命令对界面是多余的 | 13 |
| NO_UI_MODEL_FACING | 模型或运行时自己发起的写：人没有理由直接点 | 13 |
| NO_UI_BY_CONVERSATION | 通过**对话**声明的：Core 从聊天里读，没有按钮也不需要按钮 | 1 |

**总共：登记命令 190 条 · 壳里引用 150 条 · 故意没有界面：40 条 · 没有入口的能力：0 条。**

2026-11-18：记忆 provider 切片新增 `memory.provider_status`、`memory.suppressions` 与
`memory.insights`（诊断读，归 NO_UI_MAINTENANCE）、`memory.import`（运行时迁移写，归 NO_UI_MODEL_FACING）。
这三条诊断读随后在管理端「数据与记忆」分区有了面板（`AdminMemoryPanel.vue`），于是离开
NO_UI_MAINTENANCE：壳引用 144→147、故意没有界面 43→40。

2026-11-19：知识候选审核切片新增 `memory.candidates` 与 `memory.review_candidate`，两条都由
`AdminMemoryCandidates.vue` 与 `useAdminMemorySystem.ts` 引用，不在任何 no-UI 桶里。
登记数 187→**189**、壳引用 147→**149**，无界面与 gap 不变。

2026-11-03：话语台账读数切片新增 `asset.get`（壳里 `readAsset` 引用，气泡上的
播放按钮用它取回对象仓字节）；同一片让 `conversation.history_state` 与实时
`conversation.message` 带上 `modality`/`media_assets`。

2026-11-02：手动在场切片新增 `user_presence.get/set`（壳里生活卡片引用）；
情绪天气切片让壳开始请求 `emotion.get`，该命令从 NO_UI_BY_PUSH 桶移出（已有界面）。
2026-11-03：record-only 切片新增 `initiative.mode.set`（壳里开口模式选择器引用），
模式的读取随 `initiative.list` 的 payload 下发，不单设 get 命令。

`USER_FACING_GAP` 现在是空的 ✓，**`BLOCKED_ON_DESIGN` 也已经折掉** ✓：语音那四条在 P-162 拿到了
界面（未配置时置灰并说明缺什么 ✓），所以「有没有入口」这件事对它们不再成立 ✓。设计文档仍在 ✓
（契约、两条待决、验收判据 ✓）——账本记的是**有没有入口** ✓，不记**通不通** ✗（后者在设计文档 §8 ✓）。

## 3. 账本变过三次，每次都写下来

- **P-156**：`life.interest.add` 离开 gap（生活卡补了入口）；`culture.meme.add` **改判**到
  NO_UI_BY_CONVERSATION（原来记成 gap 是判错了：它的入口是对话）。
- **P-159**：四条 `voice.omni.*` 从 gap 移到 **BLOCKED_ON_DESIGN**，并新增一条门规——
  「等设计的条目必须能在设计文档里被点名，且文档必须自认**不是**验收」。

## 3c. P-170 又多一条：`life.interest.remove`

兴趣能加（P-156）就该能删（P-170）：新命令 `life.interest.remove` 进 `CommandType` 与 `HANDLERS`，
壳里在「整理」模式下调用它。所以登记数 168→**169**、壳引用 126→**127**，`USER_FACING_GAP` 保持空。

## 3d. P-172 让 memory.working 离开 push 桶

「她记得的关于你」的列表要有一次窄读（快照只在连接时读一遍，她中途学到的东西不会出现）。
memory.working 本来就带着 user_facts，于是壳开始读它——它离开 NO_UI_BY_PUSH（15→14），壳引用 127→128，
故意没有界面 41→41。

## 3e. P-191 又一条：`diary.get`

日记本来只能读「今天」与最近几篇；现在可以按天读（`diary.get {day}`），壳的日记卡上有日期选择。所以登记数 169→**170**、壳引用 128→**129**，`USER_FACING_GAP` 保持空。

## 3f. P-192 又一条：`conversation.search`

对话可以按原话找回（有界 LIKE、转义通配符），壳在「记忆」视图里给了一块入口。登记数 170→**171**、壳引用 129→**130**。

## 3g. P-197 又一条：`conversation.new`

可以开一段新对话（壳的面板有入口）。登记数 171→**172**、壳引用 130→**131**。

## 3h. P-198 又一条：`conversation.list`

旧对话可以回去（面板下拉）。登记数 172→**173**、壳引用 131→**132**。

## 3i. P-203 又三条：`curiosity.list` / `.add` / `.decide`

她想知道的事落了表与读面：`curiosity.list` 与 `curiosity.decide` 由面板引用，`curiosity.add` 暂时只对生产者的步进路径开放（无 UI）。登记数 173→**176**、壳引用 132→**134**、无界面 41→**42**。

## 3j. P-204 又一条：`curiosity.sweep`

生产者补上（暂停很久的目标、错过的仪式 → 问题），归 `NO_UI_MAINTENANCE`（运行时自己扫）。
登记数 176→**177**、无界面 42→**43**。

## 3k. P-208：`curiosity.sweep` 有了界面

自主性面板上多了「现在整理一次」，于是它不再是 no-UI：无界面 43→**42**、壳引用 134→**135**。

## 3l. P-238：`curiosity.add` 有了界面

「她想知道的事」下面多了一个输入框，于是 `curiosity.add` 不再是 no-UI：
壳引用 135→**136**、没有界面 42→**41**。

## 3m. P-244：`diary.write`（现在写今天这一页）

日记卡片多了一个「写今天这一页」按钮，于是 `diary.write` 有界面：壳引用 136→**137**。
离线时它写的是**记录页**（P-209），按钮旁边就写着「离线时这一页只是记录，不是她写的」。

## 3n. 2026-11-15：`tool.approvals`

管理端设置半块接入时新增 `tool.approvals`：读「还在等人回答的工具提案」，回包沿用
`tool.result`（与 `tool.manifest` 同形）。壳里由 `shell/src/admin/useAdminSettings.ts`
引用，所以它不在任何 no-UI 桶里。登记数 182→**183**、壳引用 143→**144**，无界面与 gap 不变。

## 4. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_command_surface_inventory.py -q
    3 passed          # 每条命令有归宿 / 等设计的被设计文档点名 / 文档数字与代码一致

门**核实**：

- 每条登记命令**要么在壳里出现**、**要么恰好在一个桶里**（悬空 → 红）；
- 归了类的**仍然确实没接线**（补上界面却没挪条目 → 红，声明过期）；
- 每个 **BLOCKED_ON_DESIGN** 的条目都在 `voice-omni-design-20261024.md` 里被点名（文档删/漏 → 红）；
- 那份设计**必须自称不是验收**（缺那句话 → 红）；
- **文档里的数字与代码一致**（登记数 / 各桶数 / gap 数）。

门**不核实**：桶里每一项的**理由文字**（人的判断）；也不核实「桶选得对不对」。

## 5. 边界（这一片**没有**证明的）

- **账本不是实现**：P-155 一条 gap 都没动；P-156 只关掉 life.interest.add；P-159 只写设计；
- **「push 桶」的正确性靠人读了一遍 core.snapshot**（里头确实有 mood / emotions / relationship /
  identity / reflections / working_memory / presentation），但**没有逐项自动化核对**；
- **壳的「引用」是子串匹配**：注释里提到也算——真正的调用由 test_shell_command_names 的**字面量**扫描管；
- **没有真机目视**。

## 6. 来源

- 生成方式：sora.ipc.server._REGISTERED_HANDLERS（168）对照 shell/src 的文本
- 存根：tests/test_command_surface_inventory.py；设计：docs/compose/spec/voice-omni-design-20261024.md
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-155 / P-156 / P-159

## P-293：`backup.inspect` 从「运维」桶里搬了出来

这条命令一直登记在 `NO_UI_MAINTENANCE`（运维/CLI/诊断，本来不该有界面）。**那个分类是错的。**
界面上用户能创建备份、能**校验哈希**（「校验：ok=true」）、能恢复，却没有任何地方回答
「**里面有什么**」。`校验` 回答「它完整吗」；恢复前用户真正问的是「我会拿回什么」。

Core 侧早就实现好了（`ipc/handlers/continuity.py:273` → `store/backup.py:905` 的
`open_backup_read_only`，只读 URI，回报 counts / migrations / lineage / hash_ok），
docstring 自己写着「for **review UIs**」——那个 review UI 从来没被写出来。

现在 `SettingsPanel.vue` 每行备份有「看看里面有什么」，渲染成人话：

    20261027T125059Z 里现在有：消息 3 条、事件 0 条、片段 0 个、记忆 1 条；迁移版本 61 步。
    哈希与清单一致；读的是只读副本，没有改动任何数据。

所以：壳引用 137→**138**、没有界面 41→**40**、`USER_FACING_GAP` 保持空。

**教训是关于桶本身，不是那一条**：「运维」被当成「没人需要点这个」的同义词，但
`backup.inspect` 是**读用户自己的数据**——和一直有按钮的 `backup.verify` 同一个形状。
