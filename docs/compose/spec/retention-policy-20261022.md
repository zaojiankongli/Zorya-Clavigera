---
feature: retention-policy
status: 已实现并复测（P-93）
updated: 2026-10-22
---

# P-93：保留策略可以自己设，而且预览不许说谎

## 1. 缺的是什么

retention-capacity-v1 §10：「**用户按类别设置**」 ✓（forever ✓ / 30_days ✓ / 90_days ✓ /
365_days ✓ / custom ✓ / keep_until_project_end ✓ / manual_only ✓）；
§11：「**用户界面先预览影响**」 ✓。

这一片之前**策略是代码写死的** ✓（**只有改代码能改** ✓），而 §11 那个「**先看影响**」 ✓
在 P-88 有了读数 ✓——**看完了却改不了** ✓。

**顺带发现预览在说谎** ✓：`observe` 那一条（**原始证据** ✓）**只报告** ✓、
**永远不清** ✓，而预览**照着容量的算法算了一个「会清掉几行」** ✓——**那是假的** ✓
（§11 那个数是**给人做决定用的** ✓，**说错就是骗人** ✓）。

## 2. 这一片做了什么

**预览先改对** ✓：`observe` 那一条的 `would_remove` **现在是 0** ✓
（**压力照报** ✓——**超了、上限到了** ✓——但**它不清** ✓）。

**策略可以自己设** ✓：

- **读得到每条策略** ✓（**现在是什么** ✓ + **它现在会清掉几行** ✓ + **是只看还是真清** ✓）；
- **改得了** ✓（`retention.set` ✓）：**写的正是保留清理下一次要读的那一行** ✓——
  **一个地方** ✓，**没有第二份答案** ✓；
- **上限不能设成 0** ✓（**那等于「什么都不留」** ✓——**没人是那个意思** ✓）；
- **不认识的策略名** ✓ **被拒绝** ✓（**没有表背后的名字** ✓ = **改了也没用** ✓）。

**设置页**：**每条策略一行** ✓（**现有多少行** ✓、**上限** ✓、**会清掉几行** ✓），
一个**下拉** ✓（**30 天 / 90 天 / 365 天 / 只按上限清** ✓——**规格里那几档** ✓），
**只看不清的那一条下拉是灰的** ✓（**它没有可设的** ✓）。

## 3. 门禁

- `tests/test_retention_policy.py`：**6 项** ✓（**读得到** ✓、**改了以后下一次清理照那个做** ✓、
  **只看不清的说 0** ✓、**上限 0 被拒** ✓、**不认识的名字被拒** ✓、**命令答得出来** ✓）。
- ruff 全范围 **All checks passed** ✓（0.16.8 ✓，与 uv.lock 一致 ✓）。
- 协议**零漂移** ✓（重生成逐字节相同 ✓）。
- pnpm build ✓（**vue-tsc 过** ✓，**0 个类型错误** ✓）。
- 全量 pytest：**3432 passed, 9 skipped, 2 warnings in 1046.54s (0:17:26)** ✅（exit 0 ✅，在 core/ 下跑 uv run pytest -q，不带路径参数 ✅；总数 3409 → 3432 ✅，**没有一项倒退** ✅；+23 正好是**那几个新文件** ✅——`tests/test_capacity.py` 的 **12 项** ✅、`tests/test_disk_full.py` 的 **5 项** ✅、`tests/test_retention_policy.py` 的 **6 项** ✅）。

## 4. 边界（这一片**没有**证明的）

- **规格里那八个类别**（消息 ✓、原始工具结果 ✓、屏幕·音频感知 ✓、**保存的媒体** ✓、派生记忆 ✓、
  **日记** ✓、日志·trace ✓、备份 ✓）**没有一一对应到表** ✓——这一片只管**已经有的那几条** ✓
  （**evidence** ✓、**reflections** ✓、**retrieval_trace** ✓、**commit_trace** ✓）。
  **其余类别这一片没做** ✗（**那要新的表或新的策略** ✗）。
- **「消息」与「保存的媒体」没有策略** ✓（**消息是人的历史** ✓，**媒体是被引用的资产** ✓——
  **规格说它们按引用和策略** ✓，**而策略这一片没做** ✗）。
- **改完不会立刻清** ✓——**是下一次保留清理照那个做** ✓（**清理是开机那件事** ✓）。
- **这一片没有设过「一直」那个档** ✓（`keep_days=0` ✓ = **不按年龄清** ✓，
  **上限仍然在** ✓——**预览把两件事都写出来** ✓，**不骗人** ✓）。

## 5. 来源

- 规格：docs/spec/retention-capacity-v1.md §10（用户按类别设置 ✓）、§11（先预览影响 ✓）
- 存根：core/src/sora/cognition/reflection.py（`set_policy` ✓、`policy_names` ✓、
  **`would_remove` 对 observe 说是 0** ✓）、core/src/sora/application/capacity.py
  （`retention_policies` ✓、`set_retention_policy` ✓）、
  core/src/sora/ipc/handlers/system.py（`retention.get` ✓ / `retention.set` ✓）、
  shell/src/components/SettingsPanel.vue（**那一节** ✓）
- 承接：docs/compose/spec/capacity-growth-20261021.md（P-88：读数 ✓）、
  docs/compose/spec/retention-keep-days-enforced-20261017.md（保留清理本身 ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-93
