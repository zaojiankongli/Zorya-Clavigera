---
feature: retrieval-opt-20260926
status: delivered
updated: 2026-09-26
branch: master
commits: working tree (uncommitted at time of writing)
---

# 检索/记忆管线优化：SQL 精简 + 查询向量缓存 + 准确性零回归确认

## Report

**What was built** —

沿会话目标（检索性能与准确性；Hermes 风格；每步留档），本轮在 embedding 已
配置（DPAPI 加密本地文件，见 provider-config-ui 切片）的基础上：

### 1. 认知提交批量收束（记忆写入热路径）

`CognitiveCommitter.commit_many`（每轮提交所有 owner 变更）：

- **trace 写入 N 条 → 1 条**：逐变更 INSERT 循环改为 executemany 单语句。
- **同批重复 refs 免重复校验**：典型回合所有 owner 引用同一份 cycle evidence
  （`validate_after` 闭包读 memory 变更 apply 后才存在的 `evidence_id`），
  事务持有 SQLite 单写锁，前面刚校验过的同组 refs 不可能中途失效——
  8 次 `validate_refs` → 3 次。
- **语义红线**：`validate_after` 的解析保持 apply 顺序（曾尝试合并为一次性
  前置校验，被 `test_send_commits_evidence_assertions_and_owners_together`
  当场抓住——闭包依赖同批先行的 apply 产物，已回退为原顺序）。
- **测量**（`stmt_attribution.py`，provider=disabled，10 turns，同一 fixture）：
  全轮 **80.3 → 69.3 条/轮**；`commit_many` 14.0 → 8.0、`validate_refs`
  8.0 → 3.0；本轮累计（含上一片 appraisal 批量）**86.3 → 69.3（-19.7%）**。

### 2. 查询向量 LRU 缓存（检索延迟）

Provider 遥测（32-case 真实评测，3 批 embedding）：**单批 p50 ≈ 706ms、
p95 ≈ 2437ms**——这是向量模式下记忆检索回合的最大延迟项。伴侣场景查询高度
重复（「我叫什么名字」「我喜欢什么」），因此：

- `OpenAICompatibleEmbedding` 增加进程内 **(model, text) 有界 LRU**
  （`EMBED_CACHE_SIZE=512`），`embed`/`embed_many` 统一命中：重复问句
  0 次请求、0 延迟；混合批内命中与未命中不扰动批量边界与顺序。
- **长杆分析（诚实记录）**：曾考虑把查询向量请求与词法检索并行——词法只花
  几十毫秒、embedding 才是长杆，并行仅省几十毫秒且有 abstain 回合浪费请求的
  代价，**不做**；现有的懒加载 factory（无候选不请求）保持不变。
- 缓存是进程内的：Core 重启即清空；跨进程不共享（避免陈旧语义）。

### 3. 准确性确认（本轮改动零回归）

`eval_all.py --include-provider`（环境变量清空、纯 DPAPI 文件解析）：

- **c1-memory-retrieval-contract 101 / c1-memory-retrieval-quality 15/15 /
  c1-runtime-memory-lifecycle 5/5 / c1-vector-rerank-contract 5/5 /
  embedding-chinese-provider 7/7**，总计 **10 PASS / 1 SKIP / 209 cases /
  0 failed**。
- Provider 检索 32 case 分组准确率全部 **1.0**（abstain 20/20、name 19/19、
  likes 6/6、dislikes 2/2、has_pet/likes_season/works_as 各 1/1）——
  当前数据集上没有可修的失败用例；准确性下一步按路线图走数据驱动的
  开放域重要度与更大规模对照（不无据调参）。

## Verification

- `uv run pytest -q`：**783 passed**（新增缓存 2 项：重复文本 0 请求、
  LRU 有界且逐出后重查；commit 定向 19/19、embedding 批量/outbox 全绿）
- `uv run ruff check src ../tests scripts`：PASS
- `uv run python scripts/eval_all.py --include-provider`：EVAL_ALL_OK
  （见上，准确性零回归）
- `uv run python scripts/stmt_attribution.py`：**69.3 条/轮**（86.3 基线）
- `uv run python scripts/doc_claims.py`：DOC_CLAIMS_OK
- 运行实例已加载新代码（看门狗重启），health：embedding=configured、db ok

## [S1] Problem

记忆检索回合的两个成本：认知提交的重复 SQL（每轮 14 条 commit + 8 条 refs
校验）；向量模式下每次查询 ~0.7s 的 embedding 往返在重复问句上纯浪费。

## [S2] Design

- SQL 批量收在既有事务语义内：校验顺序不动（validate_after 依赖 apply 产物），
  只合并可证明等价的部分（同批同 refs 免重复校验、trace 单语句）。
- 缓存挂在 adapter 实例内（单机单用户产品），键含模型名，容量有界，语义为
  同文本同向量；不做跨进程/持久化缓存。
- 测量只引用语句条数与请求次数（机器无关），墙钟遥测仅作量级参考。

## [S3] Out of Scope / 下一步

- `validate_refs` 跨 owner 合并（需要改 OwnerChange 契约，收益 ~3 条/轮）。
- 查询向量与词法并行（长杆分析不支持的伪优化，已记录不做）。
- sqlite-vec 加速器启用（当前规模不需要；X1/性能轨道）。
- 准确性：开放域重要度识别、更大规模 provider 对照（路线图 11.4 剩余）。
