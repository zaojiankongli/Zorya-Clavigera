---
feature: core-error-code-vocabulary-closed
status: 已实现并经定向测试（10 passed；全量 pytest 另跑）；code 词表 209/209 字面量、30 个 code 全有中文
updated: 2026-10-19
baseline: HEAD a62916c + 本片改动
---

# Core 的错误 code 本来就是闭集——错的是「34 个动态 code」这个记录

## 1. 先说结论（推翻了上一轮的记录）

上一轮汇总与 2026-10-18 的切片都写着：

> 只覆盖字面量 code；**动态构造的 code（34 处 `expression`）不在核对范围内**。

本轮用 AST 重扫 `core/src/sora`（全部 `.py`，209 个 `make_error` 调用）：

```text
calls 209  distinct codes 30
codes 全部为字面量：209 literal / 0 dynamic
message 第二参数：164 literal / 11 f-string / 34 expression
```

**那 34 个 `expression` 是 message（诊断），不是 code。** message 允许动态，
与 code 词表无关；把它们算成「动态 code」是统计口径的错，不是产品缺口。

## 2. 真正的缺口：扫描范围，而不是动态 code

覆盖测试 `_core_codes()` 原来只扫 `core/src/sora/ipc/handlers/*.py`。
但传输层也会发 code：`ipc/server.py` 有 3 个——

| code | 位置 | 修前用户看到 |
| --- | --- | --- |
| `bad_request` | `ipc/server.py:460` | 兜底「操作失败（技术原因：invalid envelope）」 |
| `unauthorized` | `ipc/server.py:468` | 兜底「操作失败（技术原因：invalid or missing token）」 |
| `unsupported_protocol` | `ipc/server.py:349` | 兜底「操作失败（技术原因：unsupported protocol version …）」 |

shell 不论错误从哪一层来，都按 code 渲染同一个面，所以词表必须从**整个 package** 收集。

## 3. 改动

1. **扫描范围**：`_core_codes()` 从 `ipc/handlers` 扩到 `core/src/sora`（`rglob`），
   文件数下限断言相应收紧（≥25 codes，且全包 `.py` >100 个模块）。
2. **补 3 条中文**（`shell/src/lib/coreErrorText.ts`）：
   `bad_request` = 请求格式不合法；`unauthorized` = 本机连接的凭据不合法；
   `unsupported_protocol` = 协议版本不受支持。保持字母序、互不相同、不等于 fallback
   （既有断言会核对）。
3. **闭集栅栏** `tests/test_core_error_codes_are_closed.py`：
   - 断言 `core/src/sora` 里每个 `make_error` 的第一个参数都是字符串字面量；
   - 调用数 >150 的防呆阈值（扫描失效时不会静默通过）；
   - **正对照**：把合成片段里的 `code_var` 与 `prefix + "_error"` 判为动态，
     证明栅栏真的会命中。

## 4. 验证

```text
uv run pytest -q -c pytest.ini ../tests/test_core_error_codes_are_closed.py \
  ../tests/test_core_error_text_covers_codes.py ../tests/test_shell_technical_error_text.py
  10 passed in 3.06s
uv run ruff check src ../tests scripts ../scripts
  All checks passed
cd shell; pnpm build
  exit 0
```

全量 pytest 另跑（本片只改了一个测试与 TS 词表；Python 产品代码零改动）。

## 5. 诚实边界

- **message 仍是英文诊断**（164 字面量 + 11 f-string + 34 expression）：这是刻意的，
  用户读到的是 code 选出的中文句 + 「技术原因：<原文>」；**原文不丢**。
- 闭集保证的是 **code 字面量**，不是「每个 code 的 message 都通顺」。
- 若将来确实需要动态 code，正确做法是**先建常量表**再同时更新栅栏与 shell 映射；
  栅栏会拦住绕过的那一次提交。
- 本轮没有真渲染这 3 个 code（auth 失败路径在浏览器旅程里不可达），只有覆盖测试。
