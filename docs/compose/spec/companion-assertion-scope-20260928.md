# 断言作用域与开放问句（2026-09-28 后端片）

接续 `living-companion-design-review-20260928.md` 收口后仍开放的两条设计问题，并按 12 条离线语义诊断的实测读数决定本片写什么。不新增谓语词表，不启用语义策略。

## 起点读数（本片自己重跑，不沿用上一轮）

`output/living-companion-20260928/semantic_baseline.py` 在 HEAD `3bbbea1` 上的修复前快照：**7 符合 / 5 偏差 / 0 执行异常**，12 个独立临时 SQLite，Provider 请求 0，网络拦截 0 次命中。偏差为 A2、B1、C1、C2、C3，落在三个不同根因上：

- B1 —— 不确定性在整句层面判，标点能决定事实是否存在。
- C1、C2 —— 句尾「了」被吸进对象（`dislikes/摄影了`），于是不再与已存的 `likes/摄影` 撞车，存储端已有的同对象矛盾修订从未被触发。
- C3 —— 否定句不撤回既有事实。

A2 与 C2 的同义部分属于「已识别谓语的对象补不回召回」，本片不动它（见「仍开放」）。

## 做了什么

1. **不确定性/引述改为按小句作用域**（`core/src/sora/cognition/encoding.py`）。原来一份 `_NON_ASSERTION` 词表既当「 hedge」又当「否决」用，整句命中即整句丢弃。现分成两个方向不同的族：`_HEDGE`（不确定性、引述、举例）只剥夺携带它的小句及其后的小句；`_DISAVOWAL`（`开玩笑`/`翻译`/`这句话`…）指向已经说出的内容，仍剥夺整句。`_NON_ASSERTION` 变成两者的并集，只在提醒语句解析里用，词表不再抄第二遍。被剥夺的小句置空而非删除，保持 salience 那条「空小句＝提示词挂在前一事实上」的读法，同时不让 hedge 去抬高它刚刚否定掉的事实的显著度。
2. **引述的交接标点在小句末尾也要认**（同文件 `_REPORTING`）。分句器已经吃掉了 `朋友说，` 里的逗号，所以「句末的引述动词」是一条独立通道；补上它之前，`朋友说，我叫阿策` 会以裸小句 `朋友说` 出现而匹配不到，把转述内容当成用户自己的事实返回。
3. **句尾「了」不进对象**（同文件 `_TRAILING_CHANGE_OF_STATE` 与 `_match_rule`）。剥离发生在所有守卫之后，守卫看到的仍是原串——避免清洗器抹掉守卫要查的证据。只剥 `了`：`着` 可以长在对象里（`我喜欢坐着`），`过` 由自带体貌的帧消费。`routine` 豁免，它的值是动词短语，句尾体貌属于它（`我平时十二点以后都睡不着`）。
4. **裸疑问代词的问句升格为「只要谓语」**（`core/src/sora/cognition/retrieval.py` 的 `_SPECIFIC_FACT` 分支）。该分支解析出谓语后把 `什么` 清空，却仍保留「匹配这个对象」的读法；空调锚点交给对象门后没有任何行能满足，于是这类问句永远答不出。现在只在槽位是裸疑问代词时升格；带类别的（`我喜欢什么运动`）仍按原样拒绝，不变成整表罗列。

## Verification

| 检查 | 结果 |
| --- | --- |
| 12 条离线语义诊断（本片全部修复后） | **10 符合 / 2 偏差 / 0 异常**；剩余 A2、C2（同义对象召回）；B1、C1、C3 端到端转绿（真实 Core 提交路径＋真实检索） |
| 起点读数（HEAD `3bbbea1`，修复前） | 7 符合 / 5 偏差 / 0 异常 |
| `uv run pytest -c pytest.ini ../tests/test_memory_retraction.py ../tests/test_memory_encoding.py ../tests/test_memory_retrieval.py` | 311 通过，0 警告 |
| `uv run pytest -c pytest.ini ../tests/test_memory_retraction.py ../tests/test_cognition.py ../tests/test_world_interest_gate.py ../tests/test_extraction_seam.py ../tests/test_memory_encoding.py` | 272 通过 |
| `uv run ruff check src ../tests scripts ../scripts` | 全部通过 |
| `git diff --check` | 通过 |
| 全量 `uv run pytest -q` | **1393 通过 / 9 跳过 / 3 xfailed**，3 条警告；`scripts/doc_claims.py` 报 `DOC_CLAIMS_OK` |
| `uv run python scripts/perf_all.py --quick` | `PERF_ALL_OK` |

全量那 3 条警告未逐条定位：本片的定向三文件为 0 警告，说明来源在本片之外；此前记录里同类运行报的是 2 条上游弃用警告（starlette/httpx 测试客户端、anyio BlockingPortal）。首次全量取数时我用 `tail -6` 截断了警告明细，因此不声称已看清。

变异反打（每组变异后立刻还原，并断言还原后与副本逐字节相同）：

| 变异 | 红在哪 |
| --- | --- |
| A 不剥句尾 `了` | 3 条参数化用例（`我不喜欢咖啡了。`/`我喜欢咖啡了`/`我养猫了`） |
| B 不确定性回到整句判 | 作用域驱动用例 1 条 |
| C 撤掉整句级否决族 | 4 条（含守卫用例与 `请翻译：`/`这句话是：`/`只是开玩笑` 三条负例） |
| D 裸问句不再升格 | 8 条（驱动 1 ＋类栅栏全部参数），带类别的 2 条守卫不受影响 |
| E 撤回时不清 FTS 行 | 「每条答题通道都撤掉」用例 1 条 |
| I 抽撤回时绕过共用守卫 | 10 条（疑问/假设/引述/玩笑/引号负例全部漏进来） |
| F 只修统一路径、漏掉 legacy | 只有 `[legacy]` 参数红，`[committer]` 仍绿 —— 配对测试正是要抓这种半边修复 |

类栅栏按生产表铺开而非只固定报错的那一条：谓语线索 × 裸疑问代词（`喜欢/很喜欢/不喜欢/讨厌` × `什么/哪些`）全部走 `facts_for_query` 公开入口断言实际返回对象。

## 仍开放

- **A2、C2 的同义对象召回**：`likes` 一旦识别就不触发原型改写，对象又要求规范化后相等，运行时向量路径只重排已进词法候选集的事实。要么允许受限的语义候选补召回后再验主体/极性/时间/证据，要么就不是加 reranker 能解决的事——单加 reranker 无法排序根本没进候选集的事实。
- 疑问代词族沿用既有 `_INTERROGATIVE`，`啥`、`哪种` 之类仍未收录；本片拒绝用扩词表的方式掩盖作用域问题。
- 语义策略仍未启用：`cognition/extractors.py:54` 注明两个校准阈值为 `None` 时策略不构建。上面关于残串契约的加固都属于「启用前」，不构成线上有效性。

## 追加：撤回通道（C3，按用户选定的甲方案）

「否定既有事实」过去既不产生事实也不产生撤回，所以 `我已经没有养猫了。` 之后 `has_pet/猫` 仍 active 并继续回答「我养什么宠物？」。甲方案的约束是**不新增谓语**：撤回是一种操作，不是一种谓语。

- `cognition/encoding.py` 新增 `extract_user_retractions`，返回它要撤回的三元组（`subject/predicate/object` 指向**已存在的**谓语）。它经 `_claimable_sentences` 走，因此疑问、假设、引述、玩笑、引号内的内容一律不撤回 —— 与事实路共用同一批守卫，而不是复制第二套判断（兴趣旁路当初正是败在自己另有一套）。句尾 `了` 由框架自身消费，对象用懒式捕获。
- `cognition/store.py` 新增 `retract_assertion`：置 `superseded` 且 `superseded_by` 留空（没有替代行）。不选 `forget_assertion`，因为它是为隐私删除打墓碑、会挡住重学；而「以前真的养过」应当仍能回答「我以前养什么」。终结的四处副作用（状态、FTS 行、向量缓存、待处理索引）从原 supersede 循环抽成共用 `_retire_assertion`，两条路共用一份实现 —— 只翻状态、留着 FTS 行，就是「撤回后仍在答题」的成因。
- 撤回证据不写进 `assertion_sources`：那张表的 `relation` 默认值且各处都按 `supports` 读，把否定消息挂成 support 会污染显著度与事件时间取值。撤回的证据经调用方的提交痕迹进入记录，被撤回的行保留自己原始的支撑证据。
- `runtime/runs.py` 两条写入路径都接上。统一提交在 memory owner 的同一事务内**先撤回再写新事实**（同一句话里既撤回又重述时后说的赢，沿用最后出现规则），撤回清单进 `change_json`；legacy 的 `_ingest_user_memory` 同样执行。配对测试按 `committer`/`legacy` 两种模式参数化，让「两条写入路一致」成为结构而不是靠人记。

## 环境注记（会伪造绿灯，值得记住）

从 `core/` 带 `../tests/...` 显式路径调用 pytest 时，rootdir 落到仓库根且 `inifile: None`，`core/pytest.ini` 的 `asyncio_mode = auto` 不生效，后果是 async 用例报 `async def functions are not natively supported` —— **显示为 failed，实际一行都没跑**。本片改用 `-c pytest.ini` 后同一批用例真实通过（`tests/test_cognition.py` 4 条即属此例）。要么在 `core/` 下无参跑 `uv run pytest`，要么显式 `-c pytest.ini`。

## 调研（未实现）：决策模型能不能顶替④的「复核」那一步

用户提出可尝试引入决策模型（硅基流动 `/v1/systemone`）。以下为实测事实，不含任何实现：

- 接口形态：`POST /v1/systemone`，请求体 `{model, state, questions}`。`state` 是所有问题共同参照的内容（字符串/对象/数组）；`questions` 的**键不会发给模型**，只用于回填答案；每个值是对象，`type` 必选（`noul` 是否判断、`choice` 单选、`score` 打分），可选 `instructions` 与 `criteria`（选项映射）。响应 `answers` 与请求键一一对应，**返回的是概率**：`{"type":"noul","noul":0.92}`、`{"type":"choice","choice":"dislike","probabilities":{...},"confidence":...}`。计费按输入 token，输出 token 当前不计费。
- 可用性与成本（`/v1/models` 98 项里确有 `Kev-4B`、`SemIf`、`diffusiongemma`）。四个 id 写法（含 `Kev-4b`/`Kev-4B` 大小写）都能调通。第一次尝试里 `SemIf`、`diffusiongemma` 返回 503「Model service overloaded」，改用带 `type` 的正确形状后全部 200；`questions` 少了 `type` 会返回 400「参数无效」。单次用量：输入 88–361 token，输出 3–103 token。
- 关键实验（C2 那句合成内容：「我喜欢摄影。/ 更正一下，我不喜欢拍照了。」）：三个模型都判定「拍照」与「摄影」同指一件事（`noul` 1.0 / 0.933 / 0.893），极性都选 `dislike`（置信 1.0 / 0.995 / 0.968）。但「是不是用户本人在陈述」这一问出现分歧：`diffusiongemma` 0.995、`SemIf` 0.881，而 `Kev-4b` 只有 **0.398**。
- 结论边界：这条接口确实能做规则表做不了的「同指」与「极性」判定，正好是④需要的候选补召回＋复核形状（相似度找候选，判定核主体/极性）。但它**不是免费或然的 oracle**：同一问题三个模型能给相差 0.5 的分，且今天是 Alpha、限免只到 **2026-10-08**、期间实测出现过过载。所以任何启用都必须先有影子评测（校准集定阈值、留出集验证），默认关闭，失败/超时/低置信一律回到规则路并记为弃权 —— 这正是本项目里两个语义阈值至今保持 `None` 的原因。
- 落地代价（若决定做）：这是第三种 Provider 形态，既不是聊天也不是 embedding，需要新端口；密钥变量名要能被壳的 `PROVIDER_ENV_ALLOWLIST` 放行（改 `shell/src-tauri/src/core_process.rs` 即触发 `pnpm build` 与 e2e 义务）；外传内容含用户消息片段，需要独立的显式开关与面板可见的外传计数，不能搭「已配置聊天」的便车。

