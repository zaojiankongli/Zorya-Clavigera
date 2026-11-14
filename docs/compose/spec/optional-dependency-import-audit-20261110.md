# 可选依赖 import 纪律审计 — 2026-11-10

AGENTS.md 禁止用 try-except 做 import。全仓 \`core/src/sora\` 扫描
\`except ImportError\`（4 处）逐一核对语境，区分「可选依赖的显式分支」
与「掩盖必需依赖缺失」。

## 审计结果

| 位置 | 可选依赖 | 判定 |
|---|---|---|
| \`store/sqlcipher_driver.py:29\` | sqlcipher3 | \`driver_available()\` 显式可用性查询；perf 门据此诚实跳过（\`VAULT_BOOT_MATRIX_SKIPPED\`）。合法。 |
| \`store/backup.py:370\` | 经 sqlcipher_driver 传播 | 驱动不可用 → 转换拒绝（\`encryption driver unavailable\`）——fail-closed，不伪装成功。合法。 |
| \`store/vector.py:58\` | sqlite_vec | \`SORA_SQLITE_VEC=1\` 的可选增强；per-connection best-effort 加载失败即返回，向量功能缺失不拖垮启动。合法。 |
| \`ports/model.py:197\` | pydantic_ai | \`pydantic-ai-test\` profile 是显式 opt-in；未安装回退 \`OfflineModel\`（默认 profile）。合法。 |

判定标准：可选依赖的分支必须 (1) 由用户显式 opt-in（环境变量/profile），
(2) 缺失时行为是诚实的降级或拒绝而非伪装成功。四条全部满足。

## Verification

- \`grep except ImportError core/src/sora\` → 恰好 4 处，全部核对。
- \`uv run ruff check src ../tests scripts ../scripts\` → All checks passed
  （B904 等规则未对这四处报违规）。

## 诚实清单（未做项）

- sqlcipher3 与 sqlite-vec 的"安装后行为"在本机已由既有门覆盖
  （vault boot matrix / C1 评测）；未安装机器上的降级路径由四处分支的
  静态形状保证，未逐机实测。
