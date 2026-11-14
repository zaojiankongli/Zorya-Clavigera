# 剩下 7 处裸 `int()` 清完；顺带发现 `conversation.history` 从没被测过

日期：2026-10-18（本目标第 48 回合）
本片性质：把上一片写明「没验证过就不算完成」的欠账清掉
状态：4 个站点转换 + 1 条行为修正被固定；控制实测通过

## 1. 欠账清零

上一片改了 `memory.py` 三处、留了 7 处没动，理由写在「未做」里：
「助手已就位，但没验证过就不算完成」。这一片把剩下的逐个过完：

| 站点 | 处理 | 理由 |
|---|---|---|
| `project.py:192/194`（`limit` + `latest`） | **转换为 bounded_int** | 两个都进查询；`{"latest": 10**12}` 原来直达 |
| `self_model.py:87`（`history` 的 limit） | **转换** | 直达 `LIMIT :lim`；原来的 try/except 把 `{"limit": "abc"}` 报成 `identity_error: invalid literal...` —— 异常文本当答案 |
| `conversation.py:71`（`history` 的 limit） | **转换** | 直达 `LIMIT :lim`，且**有一个行为变化**（见下） |
| `autonomy.py:582`（`pending_tools`） | **保留裸 int()，包了一层** | 消费方只问 `> 0`（initiative.py:63），任何值答案相同，没有扫描面可界；垃圾值映射为「有工具待审」而非 internal_error |
| `self_model.py:91/92/96`（3 个版本号） | **保留裸 int()** | 都是按主键的点查（`WHERE version IN (...)`），无扫描面；ValueError 已被 handler 捕获并映射为领域错误 `identity_error` |

**「转换」与「保留」的判据是同一个问题：这个数会不会变成扫描/分配的规模？**
会就界，不会就映射错误即可。

## 2. 顺带发现：`conversation.history` 从来没有被测过

接上回的清单（78 条无壳调用者、2 条无测试），把 `conversation.history` 也查了：

```text
tests/ 里既没有 conversation_history 也没有 "conversation.history"
```

**壳的聊天回放靠它，却没有任何测试。** 这一轮它同时被转换，所以两条一起固定。

## 3. `limit=0` 的行为变化（这是转换里唯一的非加固改动）

旧的 `int(payload.get("limit", 100) or 100)`：

| 输入 | 旧 | 新 |
|---|---|---|
| `{"limit": 0}` | **静默变 100** | `invalid_request` |
| `{"limit": "abc"}` | ValueError → internal_error | `invalid_request` |
| `{"limit": 10**9}` | 接受 | `invalid_request` |
| `{"limit": 5}` | 5 | 5 |
| `{}` | 100 | 100 |

**0 从「100 的别名」变成「被拒绝」**。要 0 行没有意义（返回空列表的请求
用别的方式表达更清楚），但这是个**可争论**的选择，所以单独立了一条用例。

## Verification

| 项 | 结果 |
|---|---|
| `test_ipc_payload_bounds.py` | **15 passed**（新增 2 条，一条从 helper-only 改成 **走线上**） |
| + ipc_dispatch + 分层门 | **21 passed** |
| lint | `All checks passed!` |
| 全量 pytest | 见下 |

新用例 1：`identity.history` —— **线上**（真 dispatch、真 TestClient），
三种坏输入都得到 `invalid_request`，空 payload 拿默认值。
新用例 2：`conversation.history` —— **线上**，用一个记录 limit 的假 service，
断言 `limits == [5]` 且 **100 从未到达 service**（0 没有被静默放大）。

### 可证伪性（GREEN/RED/GREEN，实测）

把 `conversation.py` 恢复成旧的 `or 100` 形状 → **转红**；还原 → 转绿。

**这里有个值得记的失败**：我第一版控制写的是对 helper 断言的用例，
恢复 handler 后照样绿 —— **helper 根本不在被测路径上**。改成线上断言
（直接看 service 收到的 limit）才真的能红。**「测 helper」和「测 handler」
是两件事，前者的绿不约束后者。**

## 未做（写明）

- **`agreement.add` 仍然无测试**（连续第三片写明）。
- **三个版本号站点保留裸 int()**：无扫描面、错误已映射，但若将来 `revert`
  内部开始按版本范围查询，这里需要重新评估。
- **`MAX_LIMIT=500` 仍是选的不是测出来的**；一个 500 行的 envelope 可能仍然过大。
- 上一片遗留：dispatcher 的 ValueError 兜底有意不加。
