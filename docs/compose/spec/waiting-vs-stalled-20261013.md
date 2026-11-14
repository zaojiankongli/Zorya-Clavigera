---
feature: waiting-vs-stalled
status: implemented
updated: 2026-10-13
implementation-baseline: 3a35ff3
implementation-state: verified-full-suite
---

# §17 第二条：等用户 ≠ 卡住（waiting 与 stalled 混为一谈的代价）

归属[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §17](../../spec/goals-life-v1.md) 第 2 条验收，
[§10](../../spec/goals-life-v1.md)「需要用户选择时进入 waiting，不替用户决定」。

## 1. 探针读数：一半是对的，一半是错的

跑 14 个真实心跳日（真 `run_life_producers`、真账本、`FakeClock`），
观察一个 `waiting_on='user'` 的下一步：

| | owner=shared | owner=companion |
|---|---|---|
| 14 天后 `next_step.status` | `waiting` ✅ | `waiting` ✅ |
| 14 天后 `waiting_on` | `user` ✅ | `user` ✅ |
| 产生候选数 | 0 | **1（第 4 天）** |

**行本身守住了**——`waiting`/`user` 两周不变，这一半是对的。

**但 companion 项目在第 4 天就产出了候选**：

```
kind = project_next_step_stalled
reason = 项目「companion 共同项目」的下一步已等待约 3 天
```

这句话的主语是**她**：她在等。而真相是**用户**在等（`waiting_on='user'`）。
§10 写的是「需要用户选择时进入 waiting，**不替用户决定**」。

## 2. 缺陷的确切位置与代价

`ActivityStore.stalled_next_steps` 的两处 SQL（activity.py:465 与 :486）：

```sql
AND ns.status IN ('proposed', 'ready', 'waiting')
```

`waiting` 与 `proposed`/`ready` 被并列，但三者语义相反：

- `proposed` / `ready`：**她**可以推进而没推进 → 真 stalled；
- `waiting_on='user'`：**球在用户那边** → 她停下来是**正确行为**。

代价不是措辞问题，而是**这个 kind 是唯一可执行的**：
`activity_autonomy.py:327` 的仲裁只放行
`candidate.kind == NEXT_STEP_STALLED_KIND` 进入自治一步。
所以「用户在等选择」被提升成了「她可以自主行动」的触发器，
恰好是 §10「不替用户决定」禁止的动作。

§17 第 2 条的原文只要求「仍停在正确 waiting 状态」——**按字面它已通过**。
本片做它是因为：读数里那个候选让「正确」不成立，而按字面判过会让
一个会在真实使用中误触发自治的缺陷留在账上。

## 3. 契约

### 3.1 `waiting_on='user'` 不算 stalled

两处 SQL 的 `waiting` 分支加上等待方判定：**只有 `waiting_on IS NULL`
或 `waiting_on` 不是 `user` 时，waiting 步才可能是 stalled**。

- 判据是**等待方**，不是状态：`ns.status = 'waiting' AND ns.waiting_on
  = 'user'` 表示球在用户处，**排除**；`waiting_on` 为别的值（等另一个
  主体、等外部条件）仍可能真的停滞，**保留**。
- 只改**读面**（`stalled_next_steps`），不改状态机、不改 next_step 行。

### 3.2 候选文案跟着改

`run_life_producers` 的 reason 字符串从「下一步已等待约 N 天」改为
**说清是谁在等**。文案由 `stalled_next_steps` 返回的 `waiting_on`
拼出：`waiting_on` 为空时仍是「已等待约 N 天」；否则「已等待约 N 天
（在等 X）」。

**为什么连文案一起改**：候选会进壳的「提议」面板。用户看到
「她的下一步已等待 3 天」而真相是「在等你选视角」，这是把系统的误解
直接说给用户听。**账对了、文案错了，仍然是错的。**

### 3.3 不做

- 不改 `next_step` 状态机、不改 `waiting_on` 的语义。
- 不给 waiting 步加超时自动改状态（那需要产品决定，不是本片）。
- 不动 care-offer 通道（它按 owner 分流，本片只改 stall 读面）。

## 4. 验证计划（预注册数字）

1. `tests/test_waiting_vs_stalled.py`：
   - **`waiting_on='user'` 的步 14 天不进 stall 集合**（核心回归）；
   - `waiting_on` 为空或非 user 的 waiting 步**仍然**进集合（不误伤）；
   - `proposed`/`ready` 步行为不变；
   - companion 项目跑满 14 个心跳日 **零候选**（端到端）；
   - shared 项目仍零候选（既有行为不回归）；
   - **文案**：非 user 等待时文案含「在等 X」；
   - 下一条真 stalled 的步仍能产出候选（正对照，防止把功能改死）。
2. **负对照**：把 SQL 里的 `waiting_on` 判定去掉 → 核心回归用例转红。
3. 既有回归：`test_life_loop`、`test_shared_project_lifecycle`、
   `test_activity_autonomy`、`test_companion_life`、`test_needs_signals`、
   `test_architecture_layers`。
4. 门：定向 pytest → 全量 pytest → ruff 全范围 → `doc_claims.py`
   （迁移仍 42）→ `perf_all.py --quick`。

## 5. 风险

- **可能漏掉真 stalled 的 waiting 步**：若 `waiting_on` 记的是「等用户」
  但其实球已回到她那边，那是数据写错，本片不猜。
- **既有测试可能依赖「waiting 也会 stalled」**：若真有用例这样断言，
  它锁住的是缺陷；届时按本片结论改写，不放宽判据。
- **`waiting_on` 的取值没有闭集**：`set_next_step` 接受任意字符串。
  本片只排除 `'user'` 精确值，不新增枚举（那是另一片）。

## 6. 实现记录

### 6.1 落地清单

| 件 | 位置 |
|---|---|
| 共享判据片段 | `activity.py::_NOT_WAITING_ON_USER` + `WAITING_ON_USER` |
| 两处 SQL 接入 | `activity.py::stalled_next_steps`（两个分支各组合一次） |
| 候选文案 | `life_loop.py::_stall_reason` + 调用点 |

### 6.2 三处实现时的判断

1. **两条 SQL 合并到一个片段**：两条查询原本只差 `p.owner` 一个条件。
   我第一版各写一遍判据，随即改掉——**规则被复制两次，就会有一次被漏改**，
   而漏改的后果是「这一步算不算 stalled」取决于**哪个调用方在问**。
   现在两条都 `+ _NOT_WAITING_ON_USER`，规则只有一份，并且有一条用例数
   组合次数为 2、规则文本出现 1 次，把这件事固定住。
2. **只排除 `'user'`，不排除整个 waiting**：§10 说的是「不替用户决定」。
   等小林、等外部条件同样是停着不动，但那不是她被禁止代替的对象。
   因此判据是**等待方**而不是状态——把 waiting 一刀切掉会顺手关掉
   「等第三方」这条真实的停滞信号。
3. **文案必须一起改**：候选会进壳的「提议」面板。「她的下一步已等待 3 天」
   而真相是「在等你选视角」，是把系统的误解直接说给用户听。
   **账对了、文案错了，对用户仍然是错的。**

### 6.3 一次操作事故（记下来以免重犯）

为做负对照，我用 PowerShell 字节替换把判据改成 `1 = 0`，测完用
`git checkout -- core/src/sora/application/activity.py` 恢复——
**这一步把本片对 activity.py 的全部改动一起丢掉了**（改动尚未提交）。
`git status` 立刻暴露（该文件从 M 变成无），重做即可，无残留。

教训：`git checkout -- <file>` 恢复的是**文件**不是**某次替换**。
在工作区有未提交改动时用它做局部回滚，等于回滚全部。
本片因此没有丢失任何已完成的工作，但下一次要更小心。

### 6.4 Verification

- `tests/test_waiting_vs_stalled.py` **9 passed**：
  **核心回归**——`waiting_on='user'` 的步两周后仍在 stall 集合外，
  且**状态仍是 `waiting`/`user`**（§17 字面要求与本片要求同时固定住）；
  **14 个心跳日端到端零候选**（自主触发器从未上膛）；
  等第三方仍算 stalled；`ready` 步仍算 stalled；新步不算 stalled；
  **两条查询分支对同一场景结论一致**；
  **共享片段组合次数为 2、规则文本仅 1 处**；
  文案含「在等 X」，无人可等时不出现「在等」；
  端到端文案确实带出等待方（不只测 helper）。
- 定向 **100 passed**：上表 + `test_life_loop`、
  `test_shared_project_lifecycle`、`test_activity_autonomy`、
  `test_companion_life`、`test_needs_signals`、`test_agenda_view`、
  `test_architecture_layers`。
- **负对照**：把 `ns.waiting_on = 'user'` 换成 `1 = 0` →
  **4 条转红**（含 14 天端到端那一条）。恢复后 9 passed。
- 全量 pytest **2189 passed / 10 skipped / 3 xfailed**（611s），零失败。
- ruff 0.16.8 全范围 `All checks passed!`。
- `doc_claims.py` **DOC_CLAIMS_OK**，迁移计数仍 **42**（不建表）。

### 6.5 未做（明确不冒充）

- **不给 waiting 步加超时自动改状态**：那需要产品决定。
- **`waiting_on` 仍无闭集**：`set_next_step` 接受任意字符串；本片只精确
  排除 `'user'`，不新增枚举。
- **只读面改动**：next_step 状态机、`waiting_on` 语义、care-offer 通道均未动。
- §17 第 2 条按**字面**原本就通过（行没漂移）；本片修的是读数旁边的
  那个候选，这一点写明，不冒充「原来不满足验收」。

### 6.6 末道门

- `doc_claims.py` **DOC_CLAIMS_OK**（迁移仍 42）。
- `perf_all.py --quick` **PERF_ALL_OK**（8 步 26.2s）。
- 协议未改动，故无需重生成。