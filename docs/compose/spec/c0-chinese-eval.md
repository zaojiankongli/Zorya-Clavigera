---
feature: c0-chinese-eval
status: delivered
updated: 2026-09-17
branch: c0-eval
commits: 96b844995cdb7f34c20eda54f13151fd08182fd4..HEAD
---

# C0：中文固定用例评测套件

## Report

**What was built** — `tests/evals/test_c0_chinese_eval.py` + `core/scripts/eval_c0_chinese.py`：CN-01…08 固定中文场景（召回、改写、删除墓碑、abstain、不编造、无向量 FTS、跨会话、共同故事）。

**Verification** —
- `uv run pytest -q`：PASS **80**
- `uv run python scripts/eval_c0_chinese.py`：**8/8 PASS**
- ruff src/tests：PASS（scripts 旧文件小问题已修）

## [S1] Problem

路线图 C0 验收要求「固定中文用例覆盖改写召回、跨日时序、信息更新、不知道时不乱答」以及删除后不用于回答、关向量后 FTS 仍可用。需要可重复评测脚本，而不是口头声称。

## [S2] Design

### 位置

- `tests/evals/test_c0_chinese_eval.py` — pytest 可跑的固定场景
- `core/scripts/eval_c0_chinese.py` — CLI 输出 PASS/FAIL 表

### 用例矩阵

| ID | 场景 | 期望 |
|---|---|---|
| CN-01 | 「我叫阿策」→ 检索「阿策」 | 命中 name 断言 |
| CN-02 | 改写「别叫我阿策，叫我小策」 | active 仅小策；旧名不再召回 |
| CN-03 | 「我喜欢猫」→ forget | 检索猫无结果；late writeback 拒绝 |
| CN-04 | 空查询 / 无证据问喜欢什么颜色 | metacog abstain |
| CN-05 | 从未说过喜欢狗却问「我喜欢狗吗」 | 无 likes=狗 断言（不编造） |
| CN-06 | 禁用向量（不 drain outbox） | FTS 仍命中 CN-01 |
| CN-07 | 跨会话：新 conversation 仍能检索旧断言 | 同一 DB 复用 |
| CN-08 | 共同活动「一起写个故事」 | project version≥1 |

### 评分

脚本打印每项 PASS/FAIL；全 PASS 退出 0。不接真实云模型。

## [S3] Out of Scope

BLEU/人工评分、真实 LLM 回答质量。

## Tasks

- [x] T1: pytest 用例矩阵
- [x] T2: CLI 脚本
- [x] T3: 全绿验证
