---
feature: capability-diagnostic-agreement
status: implemented; verification recorded in §Verification
updated: 2026-10-17
baseline: 7d22e07 + 上一片 capability-ledger-bridge 未提交改动
---

# 能力诊断面与模型工具面必须同数

## 1. 症状

`capabilities.list`（设置/诊断面板）报「她能用的工具数」——这个数**不是模型看到的数**。

实跑探针（一个被能力门控隐藏的工具 + 一个自由工具）：

```text
MODEL actually sees     : ['free_tool']
adapter.healthy_count() : 2      <- 声称「模型可见」
adapter.diagnostics()   : [{'tool':'free_tool','visible':True},
                           {'tool':'gated_tool','visible':True}]
```

模型看不见 `gated_tool`，而诊断面说它 **healthy / visible**。
方向是**反的**：面板对「她能不能用」给出的答案，比真实情况更宽松。

## 2. 根因不是算术，是**同步/异步面错配**

`_ToolRegistryAdapter`（`capability/assembly.py`）实现 `DomainRegistry` 协议：

```python
def healthy_count(self) -> int:
    return len(self._registry.visible_names())      # 旧代码
```

而真正的能力门在 **`ToolRuntime._capability_hidden_names()`**，它是 **async**
（要查 `SkillGrowthStore`）。

`catalog.py:39-52` 的 `DomainRegistry` 协议**刻意是同步的**，注释写明
「the catalog never learns what a tool is, it only counts and probes them」。
于是两边**根本无法相遇**：适配器只能读注册表，而注册表不知道能力门。
代码没有报错，它只是**安静地给出了另一个问题的答案**。

适配器自己的 docstring 声称「the counts deliberately reflect what the MODEL can see」
——这句话当时是**假的**，而且没有任何东西会因此变红。这正是
AGENTS.md「不把设计完成说成验收通过」要防的形状。

### 为什么 §6.2 声称「已完成」却没抓到

`hermes-inspired-tool-registry-20261010.md` §6.2 记录门落在 `ToolRuntime`，
这**是对的**；`tests/test_capability_gating.py` 的 6 条用例也**全绿**。
但它们**全部**用自建注册表直接测 `ToolRuntime.visible_*`——
**没有一条测过 catalog 适配器**。门本身是好的，**读数**是坏的。

## 3. 修法：让同步面读异步面**发布的结果**

不把协议改成 async（那会破坏分层与「catalog 不认识工具」的设计）。
反过来：`ToolRuntime` 在每次可见性读取时**发布**自己的门读数，
同步适配器读这个快照。

```python
# ToolRuntime
self._hidden_by_capability: frozenset[str] = frozenset()

def hidden_tool_names(self) -> frozenset[str]:        # 同步读
    return self._hidden_by_capability

async def refresh_visibility(self) -> frozenset[str]: # 异步算 + 发布
    self._hidden_by_capability = frozenset(await self._capability_hidden_names())
    return self._hidden_by_capability
```

`visible_manifest()` / `visible_openai_tool_defs()` 改为走 `refresh_visibility()`，
所以快照**总是描述刚装配完的那一轮**。

适配器：

```python
def _hidden(self) -> frozenset[str]:
    return self._runtime.hidden_tool_names() if self._runtime is not None else frozenset()

def healthy_count(self) -> int:
    return len(set(self._registry.visible_names()) - self._hidden())
```

**配置 `runtime=None` 时不假装有门**：没有 runtime 就没有能力门可查，
此时如实报注册表视图，而不是猜。这条有独立用例。

### startup 必须发布一次

`app.py` 在装配后 `await tool_runtime.refresh_visibility()`。
不发布的话，第一轮之前的读数是「还没算」——而「还没算」看起来和
「没有东西被隐藏」一模一样，面板会先给一个偏高的数再回落。这条也有用例固定
（`test_stale_snapshot_is_why_the_adapter_must_be_read_after_a_turn`）。

## 4. 一个真实的读数

修前/修后，同一个探针，两个方向都测：

| 时刻 | 模型实际可见 | `healthy_count()` | 一致 |
|---|---|---|---|
| 能力未注册（修前） | `['free_tool']` | **2** | ✗ |
| 能力未注册（修后） | `['free_tool']` | 1 | ✓ |
| 注册并 `enabled` | `['free_tool','gated_tool']` | 2 | ✓ |

## 5. 不做

- **不把 `DomainRegistry` 改成 async**：会破坏分层，并让 catalog 认识「工具」。
- **不给 catalog 注入 `ToolRuntime` 类型**：适配器只调 `hidden_tool_names()`，
  保持 catalog 领域无关。
- **不顺手给内置工具绑 `capability=`**：5 个内置工具（`notify`/`open_link`/
  `save_note`/`skill_view`/`skill_write`）**都不该**被门控——门控 `skill_write`
  会让她永远学不会东西，门控其余三个会直接砍掉产品能力。门的服务对象是
  **将来**的能力型工具（如 §6.2 用例里的 `web_fetch`）。本片只修**读数**。

## Verification

改动：`core/src/sora/capability/assembly.py`、`capability/tools.py`、
`app.py`、`tests/test_capability_gating.py`。

**定向读数**

- `uv run pytest -c pyproject.toml ../tests/test_capability_gating.py
  ../tests/test_skill_files.py -q` → **34 passed**（gating 由 **6 → 11**，
  与 HEAD 的 6 条对照；本片 +5）。
- 新增 5 条：
  - `test_catalog_diagnostics_agree_with_the_model_schema`
    —— `healthy_count()` 必须等于 `len(visible_openai_tool_defs())`，
    且 `diagnostics()` 逐行给出 `{free_tool: True, web_fetch: False}`；
    同时固定 `entries() == 2`（**存在**是另一个问题，不受门影响）。
  - `test_catalog_diagnostics_follow_the_capability_turning_on`
    —— `enabled` 后 schema 与计数**同时**动。
  - `test_adapter_without_runtime_does_not_invent_a_gate`
    —— 无 runtime 时不假装有门。
  - `test_stale_snapshot_is_why_the_adapter_must_be_read_after_a_turn`
    —— 固定「先读计数还是先读 schema」的次序契约。
  - `test_hidden_names_are_empty_before_the_first_visibility_read`
    —— 「还没算」不等于「没东西被藏」。

- **可证伪性（负对照，实跑）**：把 `assembly.py` 两处改回旧写法
  （读裸注册表、忽略 `_hidden()`）后重跑 gating 文件：
  **3 failed, 8 passed**（共 11 条）。失败的 3 条全是本片新加；
  通过者含**全部 6 条既有用例 + 2 条新用例**（那 2 条测的是
  「次序契约」与「无 runtime 不假装有门」，本就不受这个改动影响）。
  这同时证明了两件事：新用例真的在测这个缺陷，而**旧的 6 条用例从来没有覆盖
  适配器**（否则它们当时就该红）。还原后 34 passed。

**结构门**

- `uv run ruff check src ../tests scripts ../scripts` → `All checks passed!`
- `../tests/test_architecture_layers.py`、`test_core_context_contract.py`、
  `test_capability_catalog.py`、`test_model_face_routing.py` → **42 passed**
  （我把 `ToolRuntime` 的 import 加进 `assembly.py`：与 `ToolRegistry` 同层，
  未触发分层门）。
- `uv run python scripts/acceptance_smoke.py` → `ACCEPT_SMOKE_OK`
  （`app.py` 新增的 `await` 在 `run_forever()` 里，真实启动路径验证过）。

**全量**

- `uv run pytest -q` → **2733 passed / 9 skipped / 3 xfailed / 0 failed**
  （632.01s，退出码 0）。对照上一片同条件读数 **2728**：**+5**，
  正好等于 gating 文件 6 → 11 的新增数，逐条对得上。
- `uv run python scripts/doc_claims.py` → `DOC_CLAIMS_OK`。

**边界**

- 未跑 `perf_all.py` 全量、`eval_all.py`、`cargo test`、e2e、冻结烟测。
- 未给任何内置工具绑 `capability=`（§5，这是刻意的）。
- 未提交。
