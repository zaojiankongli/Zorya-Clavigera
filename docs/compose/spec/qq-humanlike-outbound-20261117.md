---
feature: qq-humanlike-outbound
status: implemented
updated: 2026-11-17
---

# QQ 渠道拟人出站：分条逐条到达 + 分条目标 2~3 条

使用者定调（2026-11-17）：QQ 渠道「尽量拟合人」；本刀范围 =
**分条回复在 QQ 上逐条到达**，分条目标收紧到 **2~3 条**（「不止一件事 →
不再挤进一条」）。这是 human-pacing §3.2 在 QQ 上的最后一公里：此前她说了
三段，QQ 用户只见一段。

## 契约

1. **网关出站带整轮气泡**：`GatewayStore.outcome` 取这一轮全部已完成的
   assistant 行，按说话的顺序组成 JSON 数组 `reply_bubbles`；
   `reply_text` = newline 连接的全轮文本（与从前相比：多件事的回复不再只剩
   第一条——旧桥接方读单字段也不丢字，只丢分隔）。遗忘失效的记忆闸门优先：
   不可读时照旧回 `reply_unavailable`。
2. **回执形状**：200 completed 的载荷新增可选键 `reply_bubbles`
   （有序字符串列表）；契约文档 `desktop-channel-gateway.md` 同步。
3. **OneBot 适配器逐条发出**：逐条动作发出、媒体段挂第一条、分隔 `BUBBLE_GAP_S=1.2` 秒。
   （2026-11-23 起固定间隔改为按每条长度计算，`BUBBLE_GAP_S` 已移除，见
   `onebot-delivery-20261123.md`。）
4. **单条回复与从前逐字节一致**：无气泡列表时走原机械；带列表但只有一条
   时结果相同（多出的只是列表字段）。
5. **风格收紧**：shipped `STYLE_TEXT` 与契约标记、风格评估器上限全部从
   「1~3 条短消息」改为「2~3 条短消息」（`STYLE_TEXT_V1` 回滚档保留旧句）。

## 文件改动

| 文件 | 改动 |
|---|---|
| `core/src/sora/gateway/store.py` | `outcome`：气泡数组列（`json_group_array`，ORDER BY created_at, rowid）+ 解析 + 全轮文本合成 |
| `core/src/sora/gateway/service.py` | `_response`：`reply_bubbles` 出边界 |
| `core/src/sora/gateway/adapters/onebot_bot.py` | `BUBBLE_GAP_S`；`_answer` 三元返回；派发块按气泡逐动作发出、媒体挂首条 |
| `core/src/sora/persona/registry.py` | `STYLE_TEXT` 改「2~3 条短消息」 |
| `core/src/sora/persona/dialogue_eval.py` | 契约标记、评估上限注释同步 |
| `tests/test_gateway.py` | 单条用例补 `reply_bubbles` 期望；新增分条有序用例（§顺序 + newline=reply_text）；桌面专用事件形状断言补键 |
| `tests/test_onebot_channel.py` | 新增一条：三元回复 → 三个动作按序到达 |
| `tests/test_persona_*.py` | 条数表述随风格收紧同步 |
| `docs/compose/spec/desktop-channel-gateway.md` | 成功响应样例与一段说明 `reply_bubbles` |
| `docs/spec/sora-overall-plan.md` | 分条描述改为 2~3 |

## Verification

| 门 | 命令（`core/` 下） | 读数 |
|---|---|---|
| 网关核心 | `uv run python -m pytest -c pyproject.toml -q ../tests/test_gateway.py` | **66 passed** |
| OneBot 通道 | `uv run python -m pytest -c pyproject.toml -q ../tests/test_onebot_channel.py` | 通过（分条有序、逐条到达） |
| 人格评估 | `../tests/test_persona_dialogue_eval.py` 等四文件 | **60 passed** |
| lint | `uv run ruff check <改动文件>` | All checks passed! |
| 通道旅程 | `uv run python scripts/verify_onebot_channel.py` | `ONEBOT_CHANNEL_E2E_OK` |

**未跑（如实记录）**：全量 pytest、`perf_all`、`eval_all`、壳构建与 e2e
（未动壳或协议 schema）、真机/真模型/签名/冻结。`outcome` 的新子查询落在
读路径上，未量其对查询计划的影响——补跑 `doc_claims.py` 与 `perf_all` 时需
复核 SQL 条数断言。
