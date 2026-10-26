---
feature: zero-model-switch-removed
status: 已删除（P-266：没跑过的开关不该留在代码里）
updated: 2026-10-27
---

# P-266：没跑过的开关不该留在代码里

## 1. 为什么删

P-265 加了 `SORA_E2E_ZERO_MODEL` 开关与一条「此时必须是记录页」的断言，但**没有任何一次通过的运行走过它**
——零模型下这条旅程先在前面的 Provider 下拉处超时。
按我自己在那一片写下的规矩：**下一片不做成独立旅程，就删掉**。这一片执行删除。

## 2. 删了什么

- env 块里的 `SORA_E2E_ZERO_MODEL` 分支（换 profile、删 fixture 网关变量）；
- 末尾那条只在零模型下才生效的断言；
- 恢复成一句**打印**（`diag page: isRecord=... kind=...`），它仍然是 P-263 的读数来源。

## 3. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_inner_space.py
    PASS diag page: isRecord=false kind=written
    INNER_SPACE_E2E_OK 50 step(s)

语法检查 `node --check` 通过；文件里已无 `SORA_E2E_ZERO_MODEL` 残留。

## 4. 边界

**记录页标签仍无浏览器证据**：现在连脚手架也没有了——要做就得从零写一条零模型旅程；
**回包慢（>20 秒）仍未查**；移动端与视觉没做。
