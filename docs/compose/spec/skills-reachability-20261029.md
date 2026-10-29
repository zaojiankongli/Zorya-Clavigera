---
feature: 「学会一个技能」这条路只能由模型工具触发——所以线上的技能开关只可能 no-op
status: done；一处歧义被钉住而非被改
updated: 2026-10-29
---

# P-360 上一轮说「协议里没有命令」，这一轮查清它到底卡在哪

## 1. 上一轮的停顿

P-359 的边界：

> **成功路径仍然没有覆盖**：让一个**真实登记过**的技能 enable→disable 需要先让它被「学会」
> （`upsert_skill_capability`，由学习流程写入），**协议里没有能触发它的命令**。

## 2. 查清：写入者存在，但它是**模型工具**，不是命令

```
upsert_skill_capability  的唯一调用者  -> capability/skill_files.py:280
该调用点所在的函数                     -> _skill_write_tool()
它暴露为                               -> ToolSpec(name="skill_write")   capability/tools.py:438
IPC 里有没有对应命令                    -> 没有（ipc/handlers/* 不引用 skill_files 的写入）
list_capabilities 读什么                -> capabilities 表（账本），不是文件库
```

**所以往 `data/skills/` 里丢一个 `SKILL.md` 不会造出 capability**——只有模型调用 `skill_write` 才会。

而在**零 Provider**（这个安装、以及所有自动化跑）下，没有模型，也就没有人调用它。结论：

> **在线上，唯一可达的答案就是 no-op。** 我上一轮那条旅程测的不是「简化版」，**是全部**。

（这与 `capability-gate-unreachable-in-production-20261018.md` 是**相邻但不同**的两件事：那份讲工具可见性门
与 schema 漂移检查没有生产调用者；这份讲「一个技能怎么才能存在」。两份都成立。）

## 3. 那成功分支就没人测了？——有，在下一层

```
test_skill_files.py  skill_write registers the skill so competence can ever be earned
test_skill_files.py  enable 一个已登记技能 -> applied True / can_claim False / needs_practice True
test_skill_files.py  给两次真实成功 -> claim_can_do True；再 disable -> 证据不丢
```

**链路（工具写入 → 账本 → 启用 → 可声称）在单测层面是覆盖的**；缺的只是「通过 IPC 走一遍」，而那一步在
零 Provider 下**不存在可走的路**。**要在这里补，只能伪造一个不存在的命令——那不是覆盖，那是编。**

## 4. 顺手发现的一个歧义（钉住，没有改）

no-op 的返回体里同时出现：

```
"applied": false,        // 什么都没登记
"needs_practice": true   // 「她需要练」
```

**第二个字段在没有 capability 行的时候读起来像一句假话**：她不是「需要练」，她是「没有这个技能」。

**但我没有改它。** 理由：

1. **壳根本不读这个字段**（`grep needs_practice shell/src` → 0 命中），**没有任何消费者**；
2. 现有单测只对**已登记**的情况断言 `needs_practice: true`（那里是对的）；**从未登记的情况没人断言过**；
3. **改它等于替一个还不存在的界面猜意图**。

所以这一轮做的是**把当前行为钉住**，并在测试里写明「pin 而非 endorse」：

```python
# P-360: `needs_practice` is TRUE here, and that is ambiguous rather than wrong …
# this assertion PINS the current behaviour instead of endorsing it
assert out["needs_practice"] is True
```

## 5. 实测

```
$ pytest test_skill_files.py test_skill_explain.py test_skill_competence.py -q
59 passed

$ uv run python scripts/e2e_core_skills.py
CORE_SKILLS_E2E_OK / core skills e2e passed 8 step(s)
```

（旅程头部现在写着 §2 那段可达性说明，**下一个人不必重新调查一遍**。）

## 6. 边界

- **with a real model 也未必可达**：`skill_write` 是 approval-gated 工具（`test_skill_files.py:9`：「skill_write
  requires approval」），所以即使有模型，**它还得真的决定写、且被批准**。这条链**没有真模型就无法验证**。
- **`needs_practice` 的语义仍然悬着**：我钉住的是**现状**，不是**正确**。谁做那个界面，谁决定。
- **面板与真实 Core 之间的桥仍无端到端证明**（真 Tauri 才有）。
- **`ui.e2e` 仍然是那条「什么都验一点」的旅程**——连续两片提到，**一直没动它**。
- 没有安装包/签名/干净机/真模型。