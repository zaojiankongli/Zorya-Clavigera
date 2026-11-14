# P0-3 第二片 · 记忆检索的时间窗（调研 §3.1 P0-3 收尾）

> 上一片：`p0-3-supersede-visibility-20261031.md`（被什么推翻 → 可见）
> 本片：「何时为真」的**参数化**时间窗——`memory.search` 与检索 API 接受 ISO 边界

## 1. 范围决定（先说不做什么）

调研要求「检索能按时间窗过滤」。时间窗有两种来源：

1. **参数化窗口**（本片）：调用方给 ISO `since`/`until`，检索按事实的事件时间裁剪。确定、可测、fail-closed。
2. **自然语言日期解析**（不做）：「上个月」「去年3月」要进 query interpretation 的 NLU，
   是独立一片；在没有真实调用方之前预建它，就是没有消费者的能力（B4 教训）。

## 2. 实现位置

| 层 | 改动 |
|---|---|
| 检索 | `retrieve_assertions(..., time_since=, time_until=)`：新参数，在候选池上按 `event_time_order`（julianday）过滤 |
| 校验 | `_time_window_sql`/`_julian_of`：**在边界上**解析 ISO，畸形值抛 `ValueError` 指名参数——静默忽略的过滤器是会说谎的过滤器（「2024年的事」变成「任何年代的事」） |
| 门店 | `search_active` / `search_active_with_trace` 透传 |
| IPC | `memory.search` 接受可选 `since`/`until`；畸形值答 `bad_request`（请求错误，不是 internal），且**不会**触达检索 |
| 壳 | （尝试后回退，见 §4） |

**窗口锚定的是事件时间**（`occurred_at`/`recorded_at`——事实何时为真/何时说的），
不是断言行被修订的时间。这与上一片 supersede 链的时间语义一致。
无时间的事实（unsourced）留在窗口内——排除它们会让窗口删掉与窗口无关的历史。

## 3. 验证

| 项 | 读数 |
|---|---|
| `tests/test_memory_time_window.py`（新） | **8 passed** |
| 负对照 | 实现前 **6 红** |
| `ruff` | `All checks passed!` |
| `e2e_settings_form.py` | **21 steps, SHELL_E2E_OK** |
| 全量 `uv run pytest -q` | 首跑 **2 failed, 4155 passed**——又是我自己的两个老朋友（见 §4.2），修复后 sweep 4 passed + temp_root 24 passed |

### 3.1 八条测试固定什么

1. 无窗口时行为不变（两个时代都是候选）；2. `since` 排除旧事实；3. `until` 排除新事实（「当年」问法）；
4. 畸形窗口**拒绝而非忽略**；5. 门店 wrapper 透传（handler 的真实调用路径）；
6. 静态门：handler 必须接受窗口；7. 合法窗口转发为具名参数；8. 畸形窗口答请求错误且不触达检索。

**测试种子用 `likes`（多值谓词）**：咖啡(2024)与茶(2026)按设计**并存**、都 active，
窗口是唯一能分开它们的东西。用单值槽会先触发 supersede，测的就不再是窗口——
这是上一片「测推翻用单值槽」的镜像教训：**测窗口用多值槽**。

## 4. 壳的日期输入：尝试、诊断、回退（如实记）

给设置页的搜索块加了 `从/到` 两个 date input，e2e 随之加断言。随后旅程连续五跑五红，
且红点漂移（发送后无回复行 → diag-prefix 超时）， lasted 两小时。逐层排查：

- 行号计数 → 改文本锚定 → 截图诊断 → 发现**对话区整个空了**，连用户回显都不在；
- ui.e2e 的同款发送仍然全绿 → 产品没有坏，是这条旅程的环境差；
- 最终根因：**`SORA_PACING`**。settings 旅程没设它，而本地时间已过她的工作日窗口——
  消息被 reply pacing **收进回信保持队列**（parked），自然没有回复行。ui.e2e 设了
  `SORA_PACING=off`，所以同样的发送它一直没事。

修法：旅程 env 加 `SORA_PACING=off`（与 ui.e2e 对齐），把发送挪到 onboarding 后
（设置往返之前，那时对话安静），**回退壳的日期输入与对应 e2e 步骤**。
21 步全绿。日期输入本身没有错——但它的 e2e 价值（点两个输入框、看空默认值）
配不上它逼出来的旅程复杂度，而真正的窗口行为已被 8 条测试从门店到 IPC 固定住。
壳的输入等真实窗口数据可种时再回来（种 occurred_at 回填的事实需要一个专门的
seeding 路径）。

### 4.1 这次的教训

**两份旅程环境漂移就是两份事实。** `SORA_PACING` 只在一份里关掉，
另一份就在夜里红——而且红的样子（无回复行）和真正原因（消息被 park）隔了一整个产品层。
修完顺手核对了其余 env 差异：settings 旅程另有 `SORA_VOICE_PROFILE=disabled`，
ui 旅程没有——同类风险的反方向存在，记入诚实清单。


### 4.2 首跑全量的两红——同一根因第三次

| 红 | 原因 |
|---|---|
| `test_order_by_tiebreak_sweep` | `search_active` 加 8 行参数，retract 查询行号 829→837——同一门禁第二次因行号漂移红 |
| `test_temp_root` | **我的调试脚本第三次**留下裸 `tempfile.mkdtemp()` 目录 |

第三次不是巧合，是习惯。诊断窗口问题时我又一次手写 `tempfile.mkdtemp()` 的一次性脚本——
P0-2 的文档写了、上一片的文档又写了，都没有让我的手指停下来。
下次手要碰到 `mkdtemp` 时必须先问：**这是不是该进 pytest（用 `tmp_path`）的探针？**
门禁每次都接住了它，但门禁的存在不构成继续犯的理由。

## 5. 诚实清单（未做）

- **壳无入口**：`memory.search` 的 since/until 走 IPC 可用，但设置页没有日期输入
  （§4 回退）。下一个调用方（导出、报表、或 NLU 解析后自动带窗）落地时再上。
- **自然语言日期未解析**：「上个月」不会自动变成窗口；那是 query interpretation 的 NLU 片。
- **窗口是候选池过滤，不是 SQL 层裁剪**：每路由 `_ROUTE_LIMIT=64` 上限内过滤。
  池远大于最终 limit，语义正确；若未来路由池被压到与 limit 同量级，需要下沉到 SQL。
- **`_julian_of` 与 SQLite `julianday()` 的换算各自实现**：数值上对齐（同是 proleptic
  Gregorian + 分数日），但没有交叉验证测试——若未来窗口下沉到 SQL，必须先补这个对照。
- **settings 旅程仍有 `SORA_VOICE_PROFILE=disabled` 而 ui 旅程没有**（§4.1）——
  两份环境的其余差异未逐一核对。