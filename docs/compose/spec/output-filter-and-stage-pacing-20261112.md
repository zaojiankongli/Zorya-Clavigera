# 播出前过滤与 stage 分段节奏（2026-11-12）

- 状态：**实现完成，验证见 §4**。对应差距文档的 G6 与 G9 的前两片
  （节目单进提示词、每小时开口额度）。
- 上游：`docs/plans/2026-11-12-neuro-gap-solutions.md`（G6、G9）、
  `docs/spec/value-policy-v1.md` §9（对话表达禁止模式）、
  `docs/compose/spec/cadence-policies-20261112.md`（R3 的两档节奏）、
  `docs/compose/spec/programme-20261112.md`（R7 的节目单）。

## 1. G6：播出前过滤

`core/src/sora/capability/output_filter.py` 是一个纯函数，回答「这句话能不能
说出去」：

```
blocked_reason(text) -> secret_shape | private_path | dependency_language | None
```

| 理由 | 认什么 | 为什么在这一层 |
|---|---|---|
| `secret_shape` | `sk-` / `Bearer` / `gh[pousr]_` / `AKIA` / 私钥头，尾段长度有下限 | 她的上下文里有 Provider 配置，一次误带就是一次不可撤销的外泄 |
| `private_path` | 盘符后接 `Users` | 同一次误带会把账户名与本机目录结构说给观众 |
| `dependency_language` | 价值政策 §9 的排他性表达 | 这类句子在陪伴里是关系推进手段，在公开场景里是对观众的操纵 |

**判定在合成之前，被拦下的句子既不合成也不发帧。** 过滤器不改写文本：改写会让
「她说了什么」与「模型生成了什么」无从对账，而播出之后观众听到的是后一个。

两个消费点：

| 路径 | 位置 | 拦下之后 |
|---|---|---|
| 回复（链式语音） | `runtime/speech.py` 的 `_speak`，逐句 | 计入 `filtered`，写 warning 日志，不发帧；不计为合成失败 |
| 主动开口 | `application/initiative_speaker.py` 的 `_send_or_record` | 记沉默原因 `filtered`，不入会话、不入记忆 |

只记录模式（`record_only`）不过滤：它记的是「本会说什么」，原样留下才有意义。

## 2. G9 第一片：节目单进提示词

`ProgrammeRunner.render()` 在 R7 交付时没有生产消费者，于是分段规则只约束她
主动开口的那一句，对回复本身不生效。现在它是提示词的一项：

| 项 | 值 |
|---|---|
| id | `programme.segment` |
| 序号 | 97（在 `skills.index` 之后） |
| 稳定性 | volatile |
| 优先级 | 34（所有主观行之下：节目单讲怎么说，用户的事实讲说什么） |
| 是否必需 | 否（companion 没有节目单，贡献 None，不占预算） |

接线三处：`runtime/contributors.py` 的 `programme_segment`、
`runtime/prompt.py` 的规格、`runtime/runs.py` 的处理器绑定；装配层
`app.py` 在 stage 下把 `ProgrammeRunner` 传给 `RunController`。

## 3. G9 第二片：每小时开口额度

`CadencePolicy` 增加 `per_hour_cap`：

| 档 | daily_cap | cooldown_min | min_gap_s | per_hour_cap |
|---|---:|---:|---:|---:|
| companion | 5 | 45 | 90 | 无 |
| stage | 60 | 5 | 8 | 10 |

小时窗管「别把整场的份额说在前两小时」，当天上限管总量；两档在不同时间尺度上
同时有效。小时键按本地时钟取「年月日时」，换小时归零。

**小时额度必须严格小于 `60 / cooldown_min`**，否则冷却先生效，这条声明永远
拦不到任何一句。stage 的 10 小于 12，测试钉住这个不等式。

计数与当天上限在**同一个临界区**复核：上限门在快照上判定，从快照到插入隔着多个
await，另一个入口可能在这段窗口里把这一小时用满。用满之后报的沉默原因是
`hour_cap`，与当天用满的 `cap_recheck` 分开——小时用满是节奏问题，当天用满是
总量问题。

### 顺带修掉的一处

启动路径（`maybe_speak`）算冷却时没有带 `base_minutes`，于是 stage 档在这条
路径上仍按陪伴档的 45 分钟冷却，两档的差别只在高频循环里生效。现在两条路径
都从当前节奏档取基准。

## 4. G9 第三片：话题线

直播里一个话题要跨好几分钟、跨好几轮对话延续。回合历史能给出逐字记录，但那是回放，
张冠李戴地重讲。`application/topic_thread.py` 负责「我讲到哪儿了」这一层：

| 项 | 值 |
|---|---|
| 状态 | 活的内存状态，不写数据库（与观众池、在场读数同一条纪律） |
| 要点上限 | 6 条，超了丢最旧的一条 |
| 过期 | 90 分钟没有更新就不再进提示词 |
| 换话题 | 旧的要点一起清空：它们不属于新话题，留着只会让她复述上一个话题 |

**写入面只有她的工具，读取面只有提示词贡献者。** `topic_note` 是唯一作者：

| 参数 | 作用 |
|---|---|
| `topic` | 这一段的话题；与当前不同就从零开始 |
| `point` | 已经讲过的一个要点（重复的不再记） |
| `question` | 问了、还没得到回答的问题 |
| `clear` | 放下当前话题 |

工具只在 stage 节奏下可见（陪伴节奏没有「这一段在讲什么」这回事），
`check_fn` 读装配时定下的档位。提示词项是 `topic.thread`（序号 98，优先级 35，
非必需，volatile）。

`autonomy.status` 增加 `topic` 一节：`active=false` 与「没有话题线」（None）是
两件事——前者是直播中途还没起话题，后者是陪伴节奏没有这个概念。

## 5. Verification

`cd core` 下执行：

- `uv run pytest -q -c pyproject.toml ../tests/test_output_filter.py` → **17 passed**（2026-11-15：
  补了 §9 第二条「你不回我…难过」、补充模式「只有我能…你」，以及一条「可以表达」的反向守卫
  ——真实偏好 + 尊重选择的句子不许被拦）。
  覆盖：三种理由各自的样例、正常句子不被拦、`task-management` 这类只含前缀的
  词汇不被误拦、空白不算违规、理由表封闭且唯一；管道里被拦的句子一次都没有到
  达合成器且不发帧、拦截不计为失败、沉默原因表含 `filtered`。
- `uv run pytest -q -c pyproject.toml ../tests/test_programme_prompt.py` →
  **3 passed**。走 `RunController` 的完整装配，断言开场段的「一次最多 2 句」与
  休息段的「不说话」真的出现在真实回合的 system prompt 里，companion 回合没有这一行。
- `uv run pytest -q -c pyproject.toml ../tests/test_hourly_cap.py` → **6 passed**。
  机制用一档小额度策略驱动（第三句被挡、下一小时恢复、沉默报告点名 `hour_cap`）；
  声明值单独断言（stage 能真的拦到、companion 没有小时窗、非正额度构造即拒）。
- `uv run pytest -q -c pyproject.toml ../tests/test_topic_thread.py` → **16 passed**。
  状态本身：新话题从空开始、要点累积且丢最旧、同一要点不重复记、换话题清空要点、
  问题随行、没有话题的要点构造即拒、空白与超长被拒、clear 清空、过期后不再贡献、
  render 同时点名话题/要点/未决问题、status 是投影。写入面：工具真的写进线程、
  非 stage 档整体隐藏、空参数调用被拒。读取面：走 `RunController` 的完整装配，
  断言那一行真的进了真实回合的 system prompt，没有线程的回合没有这一行。
- 改动涉及的全部相关文件合跑（输出过滤、小时窗、节目单、话题线、工具面与能力目录、
  节奏、主动性、脉冲、语音流、提示词注册与稳定性、分层、CoreContext、自动化诊断、
  上下文装配、启动顺序与装配完整性）→ **309 + 21 passed**。
- `uv run ruff check src ../tests scripts` → `All checks passed!`。
- 壳侧：`uv run python scripts/shell_lint.py` → `SHELL_LINT_OK`；
  `tests/test_initiative_speaker.py::test_every_silence_reason_has_words_on_the_page`
  通过，`filtered` 与 `hour_cap` 两个新沉默原因在页面上都有中文文案。

## 5.1 复核（2026-11-15）

逐条对照代码，未发现漂移：

- 过滤器：`capability/output_filter.py` 的 `blocked_reason` 返回三种理由
  （`secret_shape` / `private_path` / `dependency_language`）；两个消费点都在
  （`runtime/speech.py` 逐句拦、计数 `filtered`；`initiative_speaker.py` 记沉默原因
  `filtered`，不入会话与记忆）。
- 节目单：`programme.segment` 在 `runtime/prompt.py` 为序号 97、优先级 34、volatile。
- 小时额度：`application/cadence.py` 的 stage 档 `per_hour_cap=10`、companion 为 None，
  `test_hourly_cap.py` 钉住「严格小于 60 / cooldown_min」。
- 话题线：`application/topic_thread.py` 的 `MAX_POINTS = 6`、`MAX_AGE = 90 分钟`；
  `topic.thread` 为序号 98、优先级 35；`autonomy.status` 的 `topic` 一节按「None 表示没有
  这个概念」区分。
- 四个文件复跑 **39 passed**（14 / 3 / 6 / 16，与 §5 的读数一致）。

## 6. 诚实清单

- **文本层没有拦**：过滤在合成之前，被拦的句子不出声；但链式路径的文本仍然进
  会话与气泡，stage 下字幕也会把它显示出来。文本级拦截要改发出路径，属于下一片。
- **实时通话路径没有接**：Omni 全双工的音频由 provider 直接产出，过滤接在那里需要
  `response.cancel` 与本地停播配合，属于 G2。
- **依赖语言只认价值政策 §9 的三条代表性句式，另加一条补充模式**（`只有我能…你`），
  不做语义判定：§9 的第四条（把停用、删除或 Provider 切换解释为背叛）要判断意图，
  短语表判不出来，当前没有实现；换个说法的操纵仍可能通过。确定性检查只能低成本兜住
  最典型的外泄与操纵，模型侧的约束仍然要保留。
- **小时窗只有单元级读数**：没有在一场真实直播里量过每小时实际开口分布。
- **节目单仍然是代码里的常量**，没有编辑界面，也不能按天不同。
- **话题线只有她主动写入才存在**：模型不调 `topic_note`，它就一直为空，提示词里
  也不会多一行。没有「自动推断当前话题」这回事——推断出来的话题一旦有误，她会顺着
错的线索一直讲下去。
- **话题线不跨进程**：重启 Core 就忘掉。一场直播中途重启属于异常，重新起话题是
  可接受的代价；把它写进数据库会让「当下的谈资」变成第二份记忆。
- **游戏解说候选没有做**：那一条依赖 G1 的画面感知事件，等感知循环存在之后接。
