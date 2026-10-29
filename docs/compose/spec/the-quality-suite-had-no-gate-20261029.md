---
feature: 835 个质量用例，一个门都没有
status: done（补上：eval_all 进整棵树）+ 结构档显式排除
updated: 2026-10-29
---

# P-353 我把结构、打包、抖动都门禁化了，却从没跑过质量评测

## 1. 一个我自己没注意到的空白

这一整个会话我验的都是**结构**（树、门、档位）和**交付物**（打包产物、旅程）。**质量轴一次都没跑过。**
于是这一轮先取读数：

```
$ uv run python scripts/eval_all.py
PASS c0-chinese-offline: 8 passed
PASS c1-memory-retrieval-contract: 617 passed, 9 skipped
PASS c1-memory-retrieval-quality: 15 passed
PASS c1-open-memory-retrieval-quality: 36 passed
PASS c1-runtime-memory-lifecycle: 5 passed
PASS c1-vector-rerank-contract: 5 passed
PASS c2-offline-contracts: 28 passed
PASS c3-offline-contracts: 30 passed
PASS c3-shared-project-lifecycle: 13 passed
PASS c4-offline-contracts: 9 passed
PASS c5-offline-contracts: 14 passed
PASS c0-extractor-generality: 45 passed
PASS m1-persona-dialogue-contract: 10 passed
SKIP ×4（provider 评测，需显式 opt-in）
SUMMARY {"total": 17, "passed": 13, "failed": 0, "cases_passed": 835, "cases_failed": 0}
EVAL_ALL_OK
```

**835 个用例全过，0 失败。** 质量轴本身是好的。

## 2. 但它不在任何门里

```
grep eval_all core/scripts/verify_tree.py   -> (not a gate)
grep eval_all core/src/sora/performance.py  -> (not registered)
```

**这 835 个用例只在「有人记得」的时候跑。** 而这个仓库自己的话是：

> 脚本**不入常规门禁**……**按需运行，没人跑就等于没人验**。

我在前十轮里给 3 条旅程、4 个启动门、1 条「旅程必须上产物」的规则都加了门，**却漏掉了唯一一个直接
衡量「她记不记得住、检索准不准、人格契约有没有破」的套件**。

## 3. 接进整棵树

计时：**152.3 s**（17 个评测、835 用例）。整棵树约 22 分钟 → 约 25 分钟（+11%）。

```python
("eval_all", [sys.executable, "scripts/eval_all.py"]),
```

**provider 评测仍然跳过，这是有意的**：它们需要真密钥，而**一道悄悄需要秘密的门，会让每台没有密钥的
机器变红**。让「全部跳过」不能读成通过的是 `EVAL_ALL_NOTHING_RAN`（exit 1，P-321 那一族）。

## 4. 结构档的 97 秒承诺不能被悄悄破坏

`--structure` 的判词写着「它跑了 lint/文档/壳构建/boot/gateway/vault」——**如果 `eval_all` 也进这一档，
那句话和 97 秒同时变成假的**。所以排除是**具名决定**：

```python
STRUCTURE_EXCLUDED = frozenset({"pytest", "eval_all"})

def structure_gates():
    return [gate for gate in GATES if gate[0] not in STRUCTURE_EXCLUDED]
```

实测：

```
$ verify_tree.py --structure
VERIFY_TREE_STRUCTURE_OK 8 gate(s)
NOT a full green: pytest, eval_all, and the browser journeys were NOT run.
structure elapsed=82s          # 仍是「便宜的那一档」
```

## 5. 测试与负对照

`test_the_quality_suite_is_a_gate_and_the_fast_tier_skips_it`：`GATES` 必须含 `eval_all`；
`structure_gates()` 必须不含它；**且两者之差必须恰好等于 `STRUCTURE_EXCLUDED`**——
这样「新加一道门」不会悄悄改变便宜档的语义。

**负对照（实跑）**：把 `eval_all` 改名移出 `GATES` →

```
AssertionError: the quality suite must be a gate
FAILED ::test_the_quality_suite_is_a_gate_and_the_fast_tier_skips_it
```

恢复后 21 passed；`GATES` 10 项、`structure_gates()` 8 项。

## 6. 边界

- **provider 评测永远不在门里**：4 个 SKIP 覆盖 embedding / M1 对话 / MiMo TTS / open retrieval 的
  **真实模型**表现。**本片没有、也不能在没有密钥的机器上验证那一半。**
- **`perf_all` 仍然没有 eval 成员**：我只接了 `verify_tree`。**完整档 `perf_all` 跑的 47 步里依然没有
  质量评测**——两条门列表现在不一致，这是本片留下的新不对称。
- **152 s 进的是「每次全量树」的代价**：树从 ~22 分钟变 ~25 分钟。**没有做过任何加速**（例如只跑 C1）。
- **`--fast` 现在也含 eval_all**（它等于 `GATES`），所以 `--fast` 也慢了 152 s。
- **依然没有安装包、签名、干净机、真模型。**