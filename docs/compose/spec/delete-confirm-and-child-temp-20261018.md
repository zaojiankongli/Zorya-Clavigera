# 删技能不再一键生效，以及 Node 子进程终于拿到可用的 TEMP

日期：2026-10-18（本目标第 44 回合）
本片性质：一个用户可见的安全缺口 + 一个卡住全部 Node e2e 的环境缺陷
状态：都已修、双向实测、各有一个可证伪的用例

## 1. 用户可见的缺口：一键永久删除学到的技能

`SkillsPanel.vue` 里删除是**一个按钮直接调用**：

```html
<button class="skills-button danger" @click="remove(skillId(c))">删除</button>
```

而 `skill.delete` **不是隐藏**。读 Core 的两处实现：

- `ipc/handlers/inner.py::skill_delete`：删 `SKILL.md` **和** ledger 行，
  文档里写明「两半必须一起走」；
- `capability/skills.py::retire_skill_capability`：**trials 和 competence
  profile 一起删掉**。

也就是说一次误点会**永久丢掉**：技能的操作知识、能力登记、全部试运行记录、
把握分。而且**没有撤销**——而这几样正是「她能不能声称会做」的唯一依据。

### 修法：两步确认，而且说清楚丢什么

第一次点击**不发任何请求**，按钮**被替换**成「确认删除？」+「取消」
（替换而不是追加，所以同一个位置的连点不会误删），并在行内显示：

> 删掉之后，她练过的记录和把握也会一起消失，不能撤销。

## 2. 环境缺陷：Node 子进程继承了一个它用不了的 TEMP

改完删除流程后跑门：

```text
skills panel e2e failed with exit 1
SKILLS_PANEL_E2E_FAILED
```

但**直接从 shell 跑同一个文件是 36/36 通过**。把 wrapper 的捕获输出打出来才看到：

```text
browserType.launch: EPERM: operation not permitted,
mkdtemp '...\Temp\playwright-artifacts-XXXXXX'
```

**Playwright 建不了自己的 artifact 目录。** 继续缩小：

```text
python 自己 mkdtemp          -> OK（它回退到 core/，因为那是可写的）
node 从 python 里 mkdtemp    -> EPERM
node 直接从我 shell 里跑      -> OK
```

所以**限制属于进程树**：Python 能写 `core/`，Node 只认 TEMP，而 TEMP 那条路被拒。
把 `TEMP` 指向一个可写目录后，同一个 node 探测**成功**。

### 修法：`run_bounded` 给子进程一个它能用的 TEMP

捕获目录本来就是本次运行私有的，把它同时作为子进程的
`TEMP`/`TMP`/`TMPDIR`：

```python
child_env = {**child_env, "TEMP": raw, "TMP": raw, "TMPDIR": raw}
```

这不只是绕过一个机器问题：**门的子进程本来就该把临时文件放在门自己的目录里**，
而不是一个它无法预测的地方。修完后 `e2e_skills` 36 步全过，
`e2e_ui` / `e2e_memory` 也都正常。

## Verification

| 项 | 结果 |
|---|---|
| `scripts/shell_build.py` | `SHELL_BUILD_OK` |
| `scripts/e2e_skills.py` | **36 步全过**（新增 5 条删除流程断言） |
| `scripts/e2e_ui.py` | `SHELL_UI_E2E_OK` 10 步 |
| `pytest ../tests/test_subproc_bounds.py` | **7 passed**（新增 1 条） |
| lint | `All checks passed!` |
| 全量 pytest | 见下 |

### 删除流程的断言（e2e 新增 5 条）

```text
第一次点击不发请求            -> 断言「没有 skill.delete 事件」
确认步骤说明练习记录也会没    -> 断言警告文案含「把握」「撤销」
取消不发请求                  -> 断言仍然没有事件
取消恢复成「删除」按钮        -> 断言按钮回到原状
确认后才发 skill.delete       -> 断言带的是裸 id
```

**第一条是这条流程的核心**：只断言「最后发出去了」的话，一键删除的旧实现
也能通过。

### 可证伪性（GREEN/RED/GREEN，实测）

**子进程 TEMP**：把 `TEMP/TMP/TMPDIR` 那段删掉 → 用例**转红**；还原 → 转绿。

## 3. 我的第一版用例又是什么也没证明

第一版 `test_the_child_gets_a_temp_dir_it_can_create_in` 只断言
「子进程的 TEMP 有值且能写」。控制实验显示：**把修复删掉它照样绿**，
因为本机**环境** TEMP 解析到 `core/`，而 `core/` 对 Python 子进程是可写的。

改成断言**子进程的 TEMP 就是本次运行的 `sora-run-` 捕获目录**
（不是继承来的环境值）之后，控制才变成 GREEN/RED/GREEN。

**这是本会话第 N 次同一个教训：断言「结果是好的」不等于断言「是修复让它好的」。**

## 未做（写明）

- **删除流程没有真正的撤销**：确认对话框降低了误点概率，但没有 undo。
  Core 侧没有任何「暂存待删」机制，做 undo 需要新的表/状态。
- **警告文案没有 i18n**：和其它面板一样是写死的中文。
- **没有修「Python 进程写受限」这个环境条件本身**，只是让子进程拿到可用目录。
- 其它通过 `run_bounded` 调用的非 Node 子进程（cargo、python）也会拿到新 TEMP，
  只验证了 cargo 与 python 仍正常（`shell_cargo_test` / 全量套件）。
- 两个历史挂起（第 3、32 回合）根因仍未知。
