---
feature: 「写」那半边——一个 no-op 必须看起来像 no-op
status: done；含灵敏度对照；成功路径仍未覆盖
updated: 2026-10-29
---

# P-359 我去读了契约，而不是继续猜

## 1. 上一轮的边界

> **`skill.enable` / `skill.disable` 仍然没有契约测试**：我不知道它们对未知 id 的期望形状，**没有猜**。

这一轮去读 `capability/skills.py:709` 的 `set_skill_enabled`。**它把契约写在自己的 docstring 里**：

```
"A no-op must stay visible: enabling something never registered is not a success,
 and saying \"ok\" would make a dead control invisible."
```

返回体：`skill_id / name / enabled / updated / **applied** (= updated > 0) / confidence /
can_claim / needs_practice`。

**所以形状是已知的，不需要猜。** 而且这条性质值得断言：**一个死掉的开关不能看起来是活的。**

## 2. 加了三条（8 步）

```
PASS  skill.enable on an unknown skill is a visible no-op (applied=false, cannot claim)
PASS  skill.disable on an unknown skill is a visible no-op too
PASS  the no-op writes created no capability (the list did not grow)
```

第三条是前两条在**数据库层面**的对应：回复说「没做事」，**库里也必须真的没多出一行**——否则同一条谎只是
从回执搬到了表里。

## 3. 灵敏度对照

把 `applied === false` 改成 `applied === true`：

```
EXIT=1
Error: skill.enable on an unknown skill is a visible no-op (applied=false, cannot claim)
  : {"type":"skill.state",…,"payload":{"skill_id":"tea","enabled":true,"updated":0,
     "applied":false,"confidence":null,"can_claim":false,"needs_practice":true,"capabilities":[]}}
```

**它因为「no-op 说自己 applied」而红**，并且失败信息把真实 payload 打了出来（`updated:0, applied:false`）——
这正是 P-349 装的那套「失败要留下现场」在起作用。

恢复后：`core skills e2e passed 8 step(s)` / `CORE_SKILLS_E2E_OK`。

## 4. 边界

- **成功路径仍然没有覆盖**：让一个**真实登记过**的技能 enable→disable，需要先让它被「学会」
  （`upsert_skill_capability`，由学习流程写入），**协议里没有能触发它的命令**。所以这一片覆盖的是
  **no-op 分支**，`applied: true` 那条分支**只能靠单测**。
- **`confidence` / `can_claim` 在真实技能上的组合没有测**：断言里只验了 `null` 与 `false` 的组合。
- **`skill.competence` 的成功路径**（有 trial 的技能）同样没覆盖，理由相同。
- **这条旅程仍然只测协议**：面板与真实 Core 之间的桥（真 Tauri 才有）**依然没有端到端证明**。
- 没有安装包/签名/干净机/真模型。