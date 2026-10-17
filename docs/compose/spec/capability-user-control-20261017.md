# 技能的「禁用 / 删除」：把 §15 的验收从只读补成可操作

日期：2026-10-17（本目标第 5 回合）
上一片：`capability-ledger-bridge-20261017.md`、`capability-diagnostic-agreement-20261017.md`

## 1. 这一片修的是什么

`docs/spec/capability-skill-growth-v1.md` §15 的最后一条验收是：

> - 用户可以查看、**禁用**和**删除**每个技能。

实际只有「查看」。全仓核对：

| 能力 | 规格要求 | 实现前 |
|---|---|---|
| 查看 | `list_capabilities`（§12） | ✅ `skill.list` |
| 禁用 | `suspend_skill`（§12） | ❌ **无命令**；`set_status_by_name` 存在但零调用方 |
| 删除 | `retire_skill`（§12） | ❌ **无命令，且 store 根本没有删除方法** |

`SkillFileStore` 只有 `index` / `read` / `write`。**一个技能一旦被学会就是永久的**：
用户看得见它，但既不能停用它，也不能删掉它。这是「用户能否控制她的能力」，
不是一个可以推后的小功能——§11 明确把「自己批准更高权限」列为禁止项，
而「用户可以撤销」正是这件事的对侧保证。

## 2. 设计

### 2.1 禁用 ≠ 删除

两者刻意做成不同的动作：

- **禁用**（`skill.disable`）：capability 行置 `disabled`，**文件保留**。
  她仍然读得到步骤（`skill_view` 照样能拿到正文），只是 `claim_can_do` 关掉、
  任何挂在能力上的工具从模型 schema 里消失。语义就是 §12 的 `suspend_skill`。
- **删除**（`skill.delete`）：文件与账本行**一起**消失。语义是 §12 的 `retire_skill`。

之所以不合成一个动作：§15 把「禁用」和「删除」并列列出，说明产品要的就是两档。
把它们合一，要么禁用会毁掉数据（用户只想让它别乱用），要么删除会留下垃圾。

### 2.2 删除必须同时删两半

只删文件，`list_capabilities` 会继续报一个**正文已经不存在的技能**——
一行声称她有某个能力、背后却没有可执行的知识。只删行，`index()` 会继续列出
一个目录，而 `capability_for_skill` 找不到对应能力。两个数据源必须一起动。

因此 `skill.delete` 的返回把两半**分开报**：

```json
{"file_removed": true, "capability_removed": 1, "deleted": true}
```

**合并成一个 `ok` 就会把「只删掉了文件」这种半成品结果藏起来。**

### 2.3 删除要连证据一起删

`retire_skill_capability` 连 `skill_trials` 与 `competence_profiles` 一并删除。

理由不是「清理干净」，而是**防止能力继承**：如果留下证据，
她**重新学会同一个 id** 时会立刻继承旧的 confidence——等于凭空拿回一个
她并没有重新展示过的判定。重学必须从零证据开始，否则「退休」没有任何意义。

### 2.4 路径栅栏在删除路径上再查一次

`delete()` 重新跑 `valid_skill_id(skill_id)`。这是**唯一会递归删除目录**的方法，
所以 `..`、分隔符这类能逃出 root 的 id 必须在碰文件系统**之前**被拒。
另外只删真实目录、不碰符号链接。

### 2.5 没有东西可删时要说出来

- `skill.disable` 对一个没注册过的名字返回 `updated: 0, applied: false`；
- `skill.delete` 第二次调用返回 `deleted: false`。

**一个看起来成功的空操作，是让坏控件永远隐形的方式。**

## 3. 改动

| 文件 | 改动 |
|---|---|
| `core/src/sora/capability/skill_files.py` | 新增 `SkillFileStore.delete()`（+1 import `shutil`） |
| `core/src/sora/capability/skills.py` | 新增 `SkillGrowthStore.retire_skill_capability()` |
| `core/src/sora/protocol/messages.py` | 新增 `SKILL_DISABLE` / `SKILL_DELETE` |
| `core/src/sora/ipc/handlers/inner.py` | 新增 `skill_disable` / `skill_delete` + `HANDLERS` 两行 |
| `core/src/sora/ipc/server.py` | `CoreContext` 声明并赋值 `skill_store` |
| `core/src/sora/app.py` | `CoreContext(...)` 传 `skill_store=skill_store` |
| `packages/protocol/src/envelope.ts` | 重新生成（`CommandType` 两处新增） |
| `tests/test_skill_files.py` | +5 条用例（29 → 34） |

> **一处必须写明的坑（我自己踩的）**：`app.py:605` 的 `skill_store=` 一开始我读成
> 属于 `CoreContext(...)`，于是算出「传了未声明参数 → 启动必炸」的结论，
> 并准备去修一个**并不存在**的缺陷。用 `ast` 按 `node.lineno..end_lineno` 回查后发现
> 它属于 **`RunController(...)`（580–616 行）**，而 `CoreContext(...)` 在 464 行、
> 只有 57 个 kwargs、不含 `skill_store`。
> 教训：**多行调用不能用「附近看到的 `)`」判断归属**，要按 AST 的行范围查。

## 4. 不做

- **不删 `capabilities` 表里非本技能的行。** `retire_skill_capability` 只按
  `name = skill:<id>` 删，内建能力和别的域不受影响。
- **不做 UI。** 壳侧面板没动；这一片只保证命令可达（§15 要求的是「用户**能**」，
  壳的接线另开一片）。
- **不做 soft delete / 回收站。** 规格没要求；加一层「已删除但还在」的状态
  会让 `index()` / `list_capabilities` / 门禁三处都要再多一个分支。
- **不动 `set_status_by_name` 的签名。** 它仍然返回 `rowcount`，
  handler 只负责把它翻成 `applied`。

## Verification

**新增/改写用例（5 条，`tests/test_skill_files.py` 29 → 34）**：

- `test_delete_removes_the_whole_skill_directory` —— 连 sibling 文件一起删；
  只删 `SKILL.md` 会让目录留下、`index()` 跳过它，属于「既不在也不走」。
- `test_delete_is_idempotent_and_refuses_escaping_ids` —— 5 个非法 id 全部
  `ValueError`，且**没有任何东西被删掉**；第二次删除返回 `False`。
- `test_retire_skill_capability_takes_the_evidence_with_it` —— 退休后
  `list_capabilities() == []`、`competence(cid) is None`；重学 id 的
  `created is True` 且 `claim_can_do is False`（**没有继承旧证据**）。
- `test_skill_disable_keeps_the_file_but_closes_the_claim` —— 禁用后文件仍在、
  正文仍可读、`claim_can_do` 关掉；未注册的名字返回 `applied: False`。
- `test_skill_delete_removes_both_halves_and_reports_what_it_did` —— 两半都删、
  三个字段如实、二次删除 `deleted: False`、三个非法 id 全部 `type == "error"`。

**可证伪性（负对照，实跑，两次独立）**：

| 负对照 | 结果 |
|---|---|
| 删掉 `delete()` 里的 `valid_skill_id` 栅栏 | `test_delete_is_idempotent_and_refuses_escaping_ids` **FAILED**（`DID NOT RAISE`），其余 33 passed |
| 退休时保留 `competence_profiles`（改成 `pass`） | `test_retire_skill_capability_takes_the_evidence_with_it` **FAILED**，其余 33 passed |

两次都精确命中对应用例、且**只**命中它——说明这两条断言真的在守这两件事。
还原后 34 passed，`ruff` 干净，无残留 `.bak`。

**端到端（实跑，真 IPC handler + 真 store + 真迁移库）**：

```text
after learn  : ['skill:tea']            file on disk: True
disable ->updated: 1 applied: True
  file still there (disable is not delete): True
  claim allowed: False
delete -> file_removed: True capability_removed: 1 deleted: True
  file gone: True   dir gone: True   ledger: []
delete again -> deleted: False
traversal id '../evil' -> type=error
```

**可达性（不是只存在于测试）**：

- `CommandType.SKILL_DISABLE` / `SKILL_DELETE` 已进 `HANDLERS` 表
  （`test_ipc_dispatch.py` 拦 if 分支，已过）；
- 协议重新生成后 `packages/protocol/src/envelope.ts` 的 `CommandType` 联合
  含 `'skill.disable' | 'skill.delete'`（`git diff` 确认**只**改了这 1 行）；
- `app.py` 的 `CoreContext(...)` 用 AST 确认含 `skill_store`（58 个 kwargs，
  无重复）；同一变量同时喂给 `CoreContext` / `ToolRuntime` / `RunController`。

**门**：

- `ruff check src ../tests scripts ../scripts` → `All checks passed!`
  （`uv run ruff --version` = 0.16.8 == `uv.lock`）
- `pytest ../tests/test_skill_files.py` → **34 passed**
- `test_capability_gating` + `test_ipc_dispatch` + `test_core_context_contract`
  + `test_skill_files` → **51 passed**
- `test_protocol_surface` + `test_adr_tables` + `test_ddl_single_source` → **5 passed**
- `doc_claims.py` → `DOC_CLAIMS_OK`；`acceptance_smoke.py` → `ACCEPT_SMOKE_OK`
- **全量 `uv run pytest -q` → 2766 passed / 9 skipped / 3 xfailed / 0 failed**，
  退出码 0（529.71s）。上一回合全量为 2752 passed，本片 +5 用例，
  其余 +9 来自同一工作树里其它切片的在制品（工作树**同时**被多方写入，
  见 `capability-ledger-bridge-20261017.md` 补片二的记录）。

**§15 五条验收的当前覆盖（本回合核对）**：

| §15 验收 | 覆盖 |
|---|---|
| 未配置 TTS 时明确表示没有语音能力 | `-k capabilit` **36 passed** |
| Skill 在 schema 变化后自动 suspended | `-k "drift or suspend or revalidate"` **5 passed** |
| 失败降低 competence，但不形成全局自我贬低 | `-k competence` **3 passed** |
| 未经授权不能把重复操作保存为后台自动执行技能 | `skill_write` 需审批（本片未动） |
| 用户可以查看、禁用和删除每个技能 | **本片补齐**（命令 + store 方法 + 5 用例） |

前四条不是本片做的，这里只是核对它们**仍然绿**——避免「补了第五条、
以为整个 §15 都完成了」的误读。第五条中「查看」原已存在，「禁用/删除」是本片新增。

