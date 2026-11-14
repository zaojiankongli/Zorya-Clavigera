# 技能系统（H5）：渐进式披露 + 单一学习入口

状态：已实现（2026-10-12）——SkillFileStore、skills.index 贡献者（volatile
/persona/priority 36）、skill_view/skill_write 工具（skills 工具集，写走批准
门）、RunController/ToolRuntime/app 装配接线。验证见 §Verification。
前置：capability-skill-growth-v1（能力注册表/试验/置信度——本片复用其
visibility 语义但不动其表）；R4 贡献者模块化（本片加一个贡献者）。

## 0. 问题

「技能」在 Sora 已有两层碎片：SkillGrowthStore 管**能力置信度**
（她能不能做），ToolRegistry 管**工具可见性**（模型看不看得见）。
缺的是第三层：**操作知识**——晨间简报怎么做、睡前总结要覆盖哪些
问题。这类知识 Hermes 用 SP 内嵌全文（撑爆前缀）的教训是反面教材；
Sora 应只在前缀放**索引**，正文按需读。

## 1. 设计

### 1.1 技能 = 她的日常流程（用户可教的）

文件即事实源：`<数据根>/skills/<id>/SKILL.md`。数据不是代码（ADR
「内容包与代码插件分开」），用户删除目录即失活——不需要数据库行来
镜像文件状态（文件在 = 技能在；文件删 = 技能没了）。`id` 约束
`[a-z0-9_-]{1,64}`（目录名安全）。

SKILL.md 头部 front-matter 约定（YAML 子集，只取两个字段）：

```markdown
---
name: 晨间简报
description: 每天早上整理待办、天气和一句问候
---
正文（她执行这个流程时读的操作知识）……
```

### 1.2 渐进式披露的三个面

1. **prompt 贡献者 `skills.index`**（stability=volatile）：只渲染
   `id + name + 一行 description` 的索引行（≤8 条，每行截断 80 字符），
   吃独立 section 预算；明确告知模型「要看正文用 skill_view 工具」。
   无技能 → 无贡献（空技能库不产生「你没有任何技能」这种噪声行）。
2. **`skill_view` 工具**（toolset=skills, risk=low,
   requires_approval=False）：读单个技能正文（含 front-matter 后的
   正文，最多 4000 字符，超出截断并注明）。自动执行——读她自己的
   操作手册不是副作用。
3. **`skill_write` 工具**（toolset=skills, risk=medium,
   requires_approval=True）：学习入口。用户说「记住这个流程」→
   她调用 skill_write(id, name, description, content) →
   **工具批准门**（既有 PendingApproval 流程）→ 批准后写入。
   写盘前 sanitise：内容过 `sanitize_injected_fences`（防围栏注入
   污染技能正文）；id 过白名单正则。

### 1.3 与 SkillGrowthStore 的关系（不合并）

SkillGrowthStore 的 capabilities/skill_trials 表回答「她声称会做的
事有没有试验证据」——是**能力成长账本**。本片的技能文件是**操作
知识库**。两者可交叉引用（未来一个技能可以绑定 capability），但
本片不做绑定：技能文件自身不带置信度，做了几次晨间简报是 activity
 ledger 的事。

### 1.4 新模块 `capability/skill_files.py`

```python
class SkillFileStore:
    def __init__(self, skills_root: Path) -> None: ...
    async def index(self) -> list[SkillIndexEntry]   # id/name/description
    async def read(self, skill_id: str) -> SkillBody | None  # 正文
    async def write(self, *, skill_id, name, description, content) -> Path
    # 纯文件操作；损坏的 front-matter 行 → 条目跳过（fail-soft）
```

front-matter 解析是手写的两行匹配（`name:`/`description:` 前缀），
不引 YAML 依赖。并发写由「批准门串行化工具执行」保证（ToolRuntime
的 _operation_lock）。

## 2. 验收

1. 技能索引在场且预算有界：`skills.index` 贡献者渲染 ≤8 行索引，
   不含正文。
2. 正文不自动注入：prompt 渲染结果不含任何 SKILL.md 正文。
3. `skill_view` 出现在可见工具面（低风险、自动执行）。
4. `skill_write` 走批准门：propose 后状态 PROPOSED，批准后文件写出。
5. 用户删除技能文件即失活：删目录后 index() 不再返回该条目，
   prompt 索引行消失。
6. 机制测试 + 装配 pin 各至少一条。

## 3. 测试

`tests/test_skill_files.py`：SkillFileStore 纯文件单测（读写/损坏
front-matter/非法 id 拒绝）+ 工具面单测（skill_view 自动执行、
skill_write 批准门）+ 装配 pin（真实 prompt registry 里 skills.index
spec 在场、真实工具注册表里两个工具 spec 在场、贡献者渲染的索引行
有界）。

## 4. 不做

- 技能→capability 绑定（§1.3）。
- 定时执行技能（晨间简报的**调度**是 M4 生产者的事，本片只给
  「她知道怎么做」的知识层）。
- /learn 命令面（学习入口走自然语言 + skill_write 工具，不加 IPC 命令）。

## Verification

- `tests/test_skill_files.py` 12 passed：id 白名单正则、读写往返、
  删目录即失活、损坏 front-matter 条目跳过（fail-soft）、索引渲染
  ≤8 行且不含正文（12 技能 → 8 行 + 「另有 4 个未列出」）、正文读取
  4000 字符截断、写入过 sanitize_injected_fences（注入标签被移除）、
  装配 pin（真实 prompt registry 携带 skills.index spec；真实工具
  注册表携带两个工具 spec）、skill_view 自动执行返回正文 / 未知 id
  软失败、skill_write propose 后 PROPOSED 且盘上无文件、批准后写入、
  真实 RunController 绑定 skills.index handler（索引行在场、正文
  不进 prompt）。
- `tests/test_tool_registry.py`、`tests/test_realmodel_tools.py`、
  `tests/test_prompt_registry.py` 断言同步工具面/贡献者面增长：全工具
  清单含 skill_view/skill_write，需批准集为 {open_link, save_note,
  skill_write}，默认装配序含 skills.index。
- 全量 `uv run pytest -q`：2038 passed, 10 skipped, 3 xfailed（本片
  零回归；顺带清掉 test_validate_refs_scope.py 模块级 asyncio 标记
  对同步测试 VR-07 的陈旧警告——pytestmark 分为逐测试显式标记）。
- `uv run ruff check src ../tests scripts ../scripts`：All checks passed。
- 无新迁移：技能是数据（文件即事实源），不建表（§1.3 与
  SkillGrowthStore 不合并）。
